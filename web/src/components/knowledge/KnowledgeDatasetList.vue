<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <aside class="kw-card kw-side-card" aria-label="知識庫清單">
    <div class="kw-card-head">
      <h3><i class="bi bi-collection" aria-hidden="true"></i> 知識庫清單</h3>
      <span class="kw-count-pill num">{{ datasets.length }}</span>
    </div>

    <form id="kw-create-dataset-form" class="kw-create-form" novalidate @submit.prevent="createDataset">
      <label for="kw-new-dataset-name" class="kw-field-label">新增知識庫</label>
      <div class="kw-inline-row">
        <input
          id="kw-new-dataset-name"
          v-model="newDatasetName"
          type="text"
          class="kw-input"
          maxlength="128"
          placeholder="輸入知識庫名稱"
          :aria-invalid="Boolean(newDatasetError)"
          :aria-describedby="newDatasetError ? 'kw-new-dataset-error' : undefined"
          :disabled="creatingDataset"
        >
        <button
          type="submit"
          class="kw-btn primary"
          :disabled="creatingDataset"
          :aria-busy="creatingDataset"
        >
          <i class="bi bi-plus-lg" aria-hidden="true"></i>
          {{ creatingDataset ? '建立中…' : '建立' }}
        </button>
      </div>
      <p v-if="newDatasetError" id="kw-new-dataset-error" class="kw-field-error">
        <i class="bi bi-exclamation-circle-fill" aria-hidden="true"></i>
        {{ newDatasetError }}
      </p>
    </form>

    <p v-if="loadingDatasets && !datasets.length" class="kw-hint" role="status">正在載入知識庫清單…</p>
    <div v-else-if="!datasets.length" class="kw-empty">
      <i class="bi bi-folder-plus" aria-hidden="true"></i>
      <strong>尚無知識庫</strong>
      <p>請先於上方輸入名稱建立第一個知識庫，再上傳文件或撰寫筆記。</p>
    </div>

    <ul v-else class="kw-dataset-list">
      <li
        v-for="ds in datasets"
        :key="ds.id"
        class="kw-dataset-item"
        :class="{ selected: selectedDatasetId === ds.id }"
      >
        <!-- Inline dataset rename form -->
        <div v-if="renamingDatasetId === ds.id" class="kw-rename-box">
          <label class="kw-field-label" for="kw-rename-dataset-input">修改知識庫名稱</label>
          <input
            id="kw-rename-dataset-input"
            v-model="renameDatasetDraft"
            type="text"
            class="kw-input"
            maxlength="128"
            :aria-invalid="Boolean(renameDatasetError)"
            :aria-describedby="renameDatasetError ? 'kw-rename-dataset-error' : undefined"
            :disabled="savingRename"
          >
          <p v-if="renameDatasetError" id="kw-rename-dataset-error" class="kw-field-error">
            {{ renameDatasetError }}
          </p>
          <div class="kw-btn-row">
            <button
              type="button"
              class="kw-btn primary small"
              :disabled="savingRename"
              :aria-busy="savingRename"
              @click="saveRenameDataset(ds)"
            >
              {{ savingRename ? '儲存中…' : '儲存名稱' }}
            </button>
            <button type="button" class="kw-btn small" :disabled="savingRename" @click="cancelRenameDataset">
              取消
            </button>
          </div>
        </div>

        <!-- Dataset item view -->
        <template v-else>
          <button
            type="button"
            class="kw-dataset-select"
            :aria-pressed="selectedDatasetId === ds.id"
            @click="emit('select', ds.id)"
          >
            <span class="kw-dataset-name">
              <strong>{{ ds.name }}</strong>
              <span v-if="ds.needs_reindex" class="status-chip is-warn">需重建</span>
            </span>
            <span class="kw-dataset-meta">
              <span class="num">{{ ds.document_count ?? 0 }} 份文件</span>
              <span class="num">{{ ds.chunk_count ?? 0 }} 片段</span>
              <span class="mono">{{ ds.embedding_model || '未指定模型' }}</span>
            </span>
          </button>

          <div class="kw-dataset-actions">
            <button
              type="button"
              class="kw-btn small"
              :aria-label="`重新命名知識庫 ${ds.name}`"
              :disabled="deletingDatasetId === ds.id || reindexingDatasetId === ds.id"
              @click="startRenameDataset(ds)"
            >
              <i class="bi bi-pencil" aria-hidden="true"></i>
              重新命名
            </button>
            <button
              type="button"
              class="kw-btn danger small"
              :aria-label="`刪除知識庫 ${ds.name}`"
              :disabled="deletingDatasetId === ds.id || reindexingDatasetId === ds.id"
              :aria-busy="deletingDatasetId === ds.id"
              @click="deleteDataset(ds)"
            >
              <i class="bi bi-trash3" aria-hidden="true"></i>
              {{ deletingDatasetId === ds.id ? '刪除中…' : '刪除' }}
            </button>
          </div>

          <div v-if="ds.needs_reindex" class="kw-reindex-strip" role="status">
            <span>嵌入模型不符，需重建索引後才能檢索。</span>
            <button
              type="button"
              class="kw-btn small primary"
              :aria-label="`重建索引 ${ds.name}`"
              :disabled="!status.ready || reindexingDatasetId === ds.id || reindexingAll"
              :aria-busy="reindexingDatasetId === ds.id"
              @click="reindexDataset(ds)"
            >
              <i class="bi bi-arrow-repeat" :class="{ 'kw-spin': reindexingDatasetId === ds.id }" aria-hidden="true"></i>
              {{ reindexingDatasetId === ds.id ? '重建中…' : '重建索引' }}
            </button>
          </div>
        </template>
      </li>
    </ul>
  </aside>
</template>

<script setup>
import { inject, ref } from 'vue'
import { knowledgeApi } from '../../knowledge/api.js'
import { emptyDocumentsEntry } from '../../knowledge/useKnowledgeData.js'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'

const emit = defineEmits(['select'])

const { feedback, data } = inject(KNOWLEDGE_WORKBENCH)
const { setErrorSummary, clearErrorSummary, setNotice } = feedback
const {
  status, loadingDatasets, datasets, selectedDatasetId, documentMap,
  deletingDatasetId, reindexingDatasetId, reindexingAll,
  loadStatus, deleteDataset, reindexDataset
} = data

const newDatasetName = ref('')
const newDatasetError = ref('')
const creatingDataset = ref(false)
const renamingDatasetId = ref('')
const renameDatasetDraft = ref('')
const renameDatasetError = ref('')
const savingRename = ref(false)

async function createDataset() {
  newDatasetError.value = ''
  const name = newDatasetName.value.trim()
  if (!name) {
    newDatasetError.value = '請輸入知識庫名稱（1 至 128 字）。'
    setErrorSummary('建立知識庫驗證未通過', newDatasetError.value, { fieldId: 'kw-new-dataset-name' })
    return
  }
  creatingDataset.value = true
  clearErrorSummary()
  try {
    const created = await knowledgeApi.createDataset(name)
    datasets.value = [...datasets.value, created]
    newDatasetName.value = ''
    selectedDatasetId.value = created.id
    documentMap.value = {
      ...documentMap.value,
      [created.id]: emptyDocumentsEntry()
    }
    setNotice(`已建立知識庫「${created.name}」。`)
    await loadStatus()
  } catch (error) {
    newDatasetError.value = error.message
    setErrorSummary('建立知識庫失敗', error.message, { fieldId: 'kw-new-dataset-name' })
  } finally {
    creatingDataset.value = false
  }
}

function startRenameDataset(ds) {
  renamingDatasetId.value = ds.id
  renameDatasetDraft.value = ds.name
  renameDatasetError.value = ''
}

function cancelRenameDataset() {
  renamingDatasetId.value = ''
  renameDatasetDraft.value = ''
  renameDatasetError.value = ''
}

async function saveRenameDataset(ds) {
  renameDatasetError.value = ''
  const name = renameDatasetDraft.value.trim()
  if (!name) {
    renameDatasetError.value = '知識庫名稱不可為空。'
    setErrorSummary('重新命名驗證未通過', renameDatasetError.value, { fieldId: 'kw-rename-dataset-input' })
    return
  }
  savingRename.value = true
  clearErrorSummary()
  try {
    const updated = await knowledgeApi.renameDataset(ds.id, name)
    datasets.value = datasets.value.map(item => item.id === ds.id ? updated : item)
    cancelRenameDataset()
    setNotice(`知識庫已重新命名為「${updated.name}」。`)
  } catch (error) {
    renameDatasetError.value = error.message
    setErrorSummary('重新命名知識庫失敗', error.message, { fieldId: 'kw-rename-dataset-input' })
  } finally {
    savingRename.value = false
  }
}
</script>
