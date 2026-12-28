// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from '../composables/useI18n.js'
import { computed, reactive, ref } from 'vue'
import { knowledgeApi } from './api.js'

export const emptyDocumentsEntry = () => ({ documents: [], total: 0, page: 1, has_more: false, loading: false, error: '' })

// Engine status, datasets, selection, per-dataset documents and the reindex
// actions. ``onStatusUpdated`` receives a copy of each loaded status.
export function useKnowledgeData({ feedback, onStatusUpdated = () => {}, api = knowledgeApi }) {
  const { setErrorSummary, clearErrorSummary, setNotice, isUnmounted } = feedback

  const status = ref({
    configured: false,
    ready: false,
    engine: 'Haystack + Qdrant',
    dataset_count: 0,
    document_count: 0,
    chunk_count: 0,
    embedding_model: '',
    embedding_dim: 0,
    embedding_pooling: '',
    embedding_url: '',
    embedding_owned: false,
    embedding_pid: null,
    storage_path: '',
    error: ''
  })
  const loadingStatus = ref(false)
  const loadingDatasets = ref(false)
  const datasets = ref([])
  const selectedDatasetId = ref('')
  const documentMap = ref({})
  // Sets, not single ids: operations on different datasets can overlap, and the
  // first to finish must not clear another dataset's busy state.
  const deletingDatasetIds = reactive(new Set())
  const reindexingDatasetIds = reactive(new Set())
  const reindexingAll = ref(false)

  const selectedDataset = computed(() => datasets.value.find(d => d.id === selectedDatasetId.value) || null)
  const needsReindexDatasets = computed(() => datasets.value.filter(d => d.needs_reindex))
  const currentDocumentsEntry = computed(() => documentMap.value[selectedDatasetId.value] || emptyDocumentsEntry())
  const isDeletingDataset = id => deletingDatasetIds.has(id)
  const isReindexingDataset = id => reindexingDatasetIds.has(id)

  async function loadStatus() {
    loadingStatus.value = true
    try {
      const data = await api.getStatus()
      if (isUnmounted()) return
      status.value = { ...status.value, ...data }
      onStatusUpdated({ ...status.value })
      if (!status.value.ready && status.value.error) {
        setErrorSummary(t('知識庫嵌入服務未就緒'), t(status.value.error), { canRetry: true })
      }
    } catch (error) {
      if (!isUnmounted()) {
        setErrorSummary(t('無法讀取知識庫引擎狀態'), error.message, { canRetry: true })
      }
    } finally {
      if (!isUnmounted()) loadingStatus.value = false
    }
  }

  async function loadDatasets() {
    loadingDatasets.value = true
    try {
      const data = await api.listDatasets()
      if (isUnmounted()) return
      datasets.value = data.datasets || []
      if (!datasets.value.some(d => d.id === selectedDatasetId.value)) {
        selectedDatasetId.value = datasets.value[0]?.id || ''
      }
      if (selectedDatasetId.value) {
        await loadDocuments(selectedDatasetId.value)
      }
    } catch (error) {
      if (!isUnmounted()) {
        setErrorSummary(t('無法載入知識庫清單'), error.message, { canRetry: true })
      }
    } finally {
      if (!isUnmounted()) loadingDatasets.value = false
    }
  }

  async function loadDocuments(datasetId, page = 1) {
    if (!datasetId) return
    const prev = page > 1 ? (documentMap.value[datasetId]?.documents || []) : []
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { documents: prev, total: documentMap.value[datasetId]?.total || 0, page, has_more: false, loading: true, error: '' }
    }
    try {
      const data = await api.listDocuments(datasetId, page)
      if (isUnmounted()) return
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: {
          documents: page > 1 ? [...prev, ...(data.documents || [])] : (data.documents || []),
          total: data.total ?? (data.documents || []).length,
          page: data.page ?? page,
          has_more: Boolean(data.has_more),
          loading: false,
          error: ''
        }
      }
    } catch (error) {
      if (!isUnmounted()) {
        documentMap.value = {
          ...documentMap.value,
          [datasetId]: { documents: prev, total: prev.length, page, has_more: false, loading: false, error: error.message }
        }
      }
    }
  }

  async function deleteDataset(ds) {
    deletingDatasetIds.add(ds.id)
    clearErrorSummary()
    try {
      await api.deleteDataset(ds.id)
      datasets.value = datasets.value.filter(item => item.id !== ds.id)
      const nextMap = { ...documentMap.value }
      delete nextMap[ds.id]
      documentMap.value = nextMap
      if (selectedDatasetId.value === ds.id) {
        selectedDatasetId.value = datasets.value[0]?.id || ''
        if (selectedDatasetId.value) await loadDocuments(selectedDatasetId.value)
      }
      setNotice(t('已刪除知識庫「{0}」。', ds.name))
      await loadStatus()
    } catch (error) {
      setErrorSummary(t('無法刪除知識庫'), error.message)
    } finally {
      deletingDatasetIds.delete(ds.id)
    }
  }

  function reportReindex(result, success) {
    if (result.failed_documents > 0) {
      feedback.clearNotice()
      setErrorSummary(t('索引重建未完成'),
        t('成功 {0} 份，失敗 {1} 份。請檢查失敗文件並重新建立索引。', result.indexed_documents ?? 0, result.failed_documents))
    } else {
      setNotice(success)
    }
  }

  async function reindexDataset(ds) {
    reindexingDatasetIds.add(ds.id)
    clearErrorSummary()
    try {
      const result = await api.reindexDataset(ds.id)
      if (result?.dataset) {
        datasets.value = datasets.value.map(item => item.id === ds.id ? result.dataset : item)
      }
      if (selectedDatasetId.value === ds.id) {
        await loadDocuments(ds.id)
      }
      reportReindex(result, t('已完成「{0}」索引重建（{1} 份文件、{2} 片段）。', ds.name, result.indexed_documents ?? 0, result.chunk_count ?? 0))
      await loadStatus()
    } catch (error) {
      setErrorSummary(t('重建索引失敗'), error.message)
    } finally {
      reindexingDatasetIds.delete(ds.id)
    }
  }

  async function reindexAllDatasets() {
    reindexingAll.value = true
    clearErrorSummary()
    try {
      const result = await api.reindexAll()
      if (Array.isArray(result?.datasets) && result.datasets.length) {
        const byId = Object.fromEntries(result.datasets.map(d => [d.id, d]))
        datasets.value = datasets.value.map(d => byId[d.id] || d)
      } else {
        await loadDatasets()
      }
      if (selectedDatasetId.value) {
        await loadDocuments(selectedDatasetId.value)
      }
      reportReindex(result, t('已完成 {0} 個知識庫批次重建索引。', result.reindexed_datasets ?? 0))
      await loadStatus()
    } catch (error) {
      setErrorSummary(t('批次重建索引失敗'), error.message)
    } finally {
      reindexingAll.value = false
    }
  }

  return {
    status,
    loadingStatus,
    loadingDatasets,
    datasets,
    selectedDatasetId,
    documentMap,
    reindexingAll,
    selectedDataset,
    needsReindexDatasets,
    currentDocumentsEntry,
    isDeletingDataset,
    isReindexingDataset,
    loadStatus,
    loadDatasets,
    loadDocuments,
    deleteDataset,
    reindexDataset,
    reindexAllDatasets
  }
}
