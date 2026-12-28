// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from '../composables/useI18n.js'
import { reactive, ref } from 'vue'
import { knowledgeApi } from './api.js'

// Embedding-model catalog, its actions and the single download-progress poll
// timer. ``onActivated`` refreshes the data the active model affects.
export function useEmbeddingModels({ feedback, onActivated = async () => {}, api = knowledgeApi }) {
  const { setErrorSummary, clearErrorSummary, setNotice, isUnmounted } = feedback

  const loadingModels = ref(false)
  const modelsCatalog = ref({
    active_model_id: '',
    embedding_url: '',
    embedding_owned: false,
    embedding_pid: null,
    ready: false,
    error: '',
    models: []
  })
  const localOverrides = reactive({})
  const downloadingModelId = ref('')
  const activatingModelId = ref('')
  const deletingModelId = ref('')

  let pollTimer = null
  let pollingInFlight = false

  function syncLocalOverrides(models) {
    for (const m of models || []) {
      if (m.source === 'local' && !localOverrides[m.id]) {
        localOverrides[m.id] = { dim: Number(m.dim) || 768, pooling: m.pooling || 'mean' }
      }
    }
  }

  function stopModelPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  function ensureModelPolling() {
    const hasDownloading = (modelsCatalog.value.models || []).some(m => m.download_status === 'downloading')
    if (!hasDownloading || isUnmounted()) {
      stopModelPolling()
      return
    }
    if (pollTimer !== null) return
    pollTimer = setInterval(async () => {
      if (pollingInFlight || isUnmounted()) return
      pollingInFlight = true
      try {
        const data = await api.listModels()
        if (isUnmounted()) return
        modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
        syncLocalOverrides(modelsCatalog.value.models)
        ensureModelPolling()
      } catch {
        // Keep polling state resilient on transient errors; stop if unmounted.
      } finally {
        pollingInFlight = false
      }
    }, 1200)
  }

  async function loadModels() {
    loadingModels.value = true
    try {
      const data = await api.listModels()
      if (isUnmounted()) return
      modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
      syncLocalOverrides(modelsCatalog.value.models)
      ensureModelPolling()
    } catch (error) {
      if (!isUnmounted()) {
        setErrorSummary(t('無法讀取嵌入模型目錄'), error.message, { canRetry: true })
      }
    } finally {
      if (!isUnmounted()) loadingModels.value = false
    }
  }

  async function downloadModel(model) {
    downloadingModelId.value = model.id
    clearErrorSummary()
    try {
      const updated = await api.downloadModel(model.id)
      modelsCatalog.value = {
        ...modelsCatalog.value,
        models: modelsCatalog.value.models.map(m => m.id === model.id ? updated : m)
      }
      ensureModelPolling()
      setNotice(t('已開始下載「{0}」權重。', model.name))
    } catch (error) {
      setErrorSummary(t('啟動權重下載失敗'), error.message)
    } finally {
      downloadingModelId.value = ''
    }
  }

  async function activateModel(model) {
    const body = { model_id: model.id }
    if (model.source === 'local') {
      const cfg = localOverrides[model.id] || { dim: model.dim, pooling: model.pooling }
      const dim = Number(cfg.dim)
      if (!Number.isInteger(dim) || dim < 64 || dim > 8192) {
        setErrorSummary(t('本機模型維度不正確'), t('向量維度必須為 64 至 8192 的整數。'), { fieldId: `kw-local-dim-${model.id}` })
        return
      }
      body.dim = dim
      body.pooling = cfg.pooling || 'mean'
    }
    activatingModelId.value = model.id
    clearErrorSummary()
    try {
      const data = await api.activateModel(body)
      modelsCatalog.value = { ...modelsCatalog.value, ...data, models: data.models || [] }
      syncLocalOverrides(modelsCatalog.value.models)
      setNotice(t('已啟用嵌入模型「{0}」。', model.name))
      await onActivated()
    } catch (error) {
      setErrorSummary(t('啟用嵌入模型失敗'), error.message)
    } finally {
      activatingModelId.value = ''
    }
  }

  async function deleteModelWeight(model) {
    deletingModelId.value = model.id
    clearErrorSummary()
    try {
      await api.deleteModel(model.id)
      await loadModels()
      setNotice(t('已刪除權重「{0}」。', model.filename))
    } catch (error) {
      setErrorSummary(t('刪除權重失敗'), error.message)
    } finally {
      deletingModelId.value = ''
    }
  }

  return {
    modelsCatalog,
    localOverrides,
    loadingModels,
    downloadingModelId,
    activatingModelId,
    deletingModelId,
    loadModels,
    downloadModel,
    activateModel,
    deleteModelWeight,
    ensureModelPolling,
    stopModelPolling
  }
}
