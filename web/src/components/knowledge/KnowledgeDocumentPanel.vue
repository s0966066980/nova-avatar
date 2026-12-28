<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="kw-card-head">
    <div>
      <h3><i class="bi bi-folder2-open" aria-hidden="true"></i> {{ dataset.name }}</h3>
      <p class="kw-subtitle">
        <span class="num">{{ t('{0} 份文件', dataset.document_count ?? 0) }}</span> ·
        <span class="num">{{ t('{0} 個片段', dataset.chunk_count ?? 0) }}</span> {{ t('· 嵌入模型：') }}<code class="mono">{{ dataset.embedding_model || t('未指定') }}</code>
        <template v-if="dataset.embedding_dim">{{ t('（{0} 維）', dataset.embedding_dim) }}</template>
          </p>
        </div>
        <div class="kw-btn-row">
          <button
            v-if="dataset.needs_reindex"
            type="button"
            class="kw-btn primary small"
            :disabled="!status.ready || isReindexingDataset(dataset.id) || reindexingAll"
            :aria-busy="isReindexingDataset(dataset.id)"
            @click="reindexDataset(dataset)"
          >
            <i class="bi bi-arrow-repeat" :class="{ 'kw-spin': isReindexingDataset(dataset.id) }" aria-hidden="true"></i>
            {{ isReindexingDataset(dataset.id) ? t('重建索引中…') : t('重建此知識庫索引') }}
          </button>
          <button
            type="button"
            class="kw-btn small"
            :disabled="!status.ready"
            @click="noteEditorRef?.openCreate()"
          >
            <i class="bi bi-file-earmark-plus" aria-hidden="true"></i>
            {{ t('新增純文字／Markdown 筆記') }}
          </button>
        </div>
      </div>

      <!-- Upload zone with drag-and-drop and keyboard-accessible button -->
      <div
        class="kw-upload-zone"
        :class="{ 'is-dragging': draggingOver }"
        :aria-busy="uploadingFile"
        @dragover.prevent="draggingOver = true"
        @dragleave.prevent="draggingOver = false"
        @drop.prevent="handleFileDrop"
      >
        <input
          id="kw-upload-input"
          ref="uploadInputRef"
          type="file"
          accept=".txt,.md,.pdf,.docx"
          class="kw-sr-only"
          :disabled="uploadingFile || !status.ready"
          @change="handleFileInputChange"
        >
        <div class="kw-upload-copy">
          <i class="bi bi-cloud-arrow-up" aria-hidden="true"></i>
          <div>
            <strong>{{ t('上傳文件至「{0}」', dataset.name) }}</strong>
            <p>{{ t('支援') }} <code>.txt</code>, <code>.md</code>, <code>.pdf</code>, <code>.docx</code>{{ t('（單檔上限 20 MB；PDF 僅抽取文字層，不做掃描 OCR）。可直接拖曳檔案或點擊右側按鈕選取。') }}</p>
          </div>
        </div>
        <button
          type="button"
          class="kw-btn primary"
          :disabled="uploadingFile || !status.ready"
          :aria-busy="uploadingFile"
          @click="triggerUploadInput"
        >
          <i class="bi bi-upload" aria-hidden="true"></i>
          {{ uploadingFile ? t('上傳與解析中…') : t('選擇檔案上傳') }}
        </button>
      </div>

  <KnowledgeNoteEditor ref="noteEditorRef" @saved="forgetChunks" />

      <!-- Document list -->
      <section class="kw-section" :aria-label="t('文件清單')">
        <div class="kw-section-head">
          <h4><i class="bi bi-files" aria-hidden="true"></i> {{ t('文件清單') }}</h4>
          <span class="kw-hint num">{{ t('共 {0} 份', currentDocumentsEntry.total || currentDocumentsEntry.documents.length) }}</span>
        </div>

        <p v-if="currentDocumentsEntry.loading && !currentDocumentsEntry.documents.length" class="kw-hint" role="status">{{ t('正在讀取文件清單…') }}</p>
        <div v-else-if="currentDocumentsEntry.error" class="status-banner is-danger" role="alert">
          <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
          <span>{{ t(currentDocumentsEntry.error) }}</span>
          <button type="button" class="kw-btn small" @click="loadDocuments(dataset.id)">{{ t('重試') }}</button>
        </div>
        <p v-else-if="!currentDocumentsEntry.documents.length" class="kw-hint">
          {{ t('這個知識庫尚無文件，請於上方上傳檔案或新增純文字／Markdown 筆記。') }}
        </p>

        <ul v-else class="kw-doc-list">
          <li v-for="doc in currentDocumentsEntry.documents" :key="doc.id" class="kw-doc-item">
            <div class="kw-doc-main">
              <div class="kw-doc-title-row">
                <i :class="docIcon(doc.name)" aria-hidden="true"></i>
                <strong class="kw-doc-name">{{ doc.name }}</strong>
                <span class="status-chip" :class="docStatusClass(doc.status)">
                  <span class="status-dot" aria-hidden="true"></span>
                  {{ docStatusLabel(doc.status) }}
                </span>
              </div>
              <div class="kw-doc-meta">
                <span class="num">{{ t('{0} 個片段', doc.chunk_count ?? 0) }}</span>
                <span class="num">{{ formatBytes(doc.size_bytes) }}</span>
                <span v-if="doc.error" class="kw-doc-err">{{ t(doc.error) }}</span>
              </div>
            </div>

            <div class="kw-doc-actions">
              <button
                v-if="isTextDocument(doc.name)"
                type="button"
                class="kw-btn small"
                :aria-label="t('編輯內容 {0}', doc.name)"
                :disabled="loadingDocId === doc.id || deletingDocId === doc.id"
                :aria-busy="loadingDocId === doc.id"
                @click="openEditDocument(doc)"
              >
                <i class="bi bi-pencil-square" aria-hidden="true"></i>
                {{ t('編輯內容') }}
              </button>
              <button
                type="button"
                class="kw-btn small"
                :aria-label="t('重新命名或覆蓋上傳 {0}', doc.name)"
                :disabled="deletingDocId === doc.id"
                @click="openReplaceDocument(doc)"
              >
                <i class="bi bi-arrow-repeat" aria-hidden="true"></i>
                {{ t('重新命名 / 覆蓋上傳') }}
              </button>
              <button
                type="button"
                class="kw-btn small"
                :aria-label="t('預覽片段 {0}', doc.name)"
                :aria-expanded="expandedChunksDocId === doc.id"
                :disabled="loadingChunksDocId === doc.id"
                :aria-busy="loadingChunksDocId === doc.id"
                @click="toggleDocumentChunks(doc)"
              >
                <i class="bi bi-list-columns-reverse" aria-hidden="true"></i>
                {{ expandedChunksDocId === doc.id ? t('收合片段') : t('預覽片段') }}
              </button>
              <button
                type="button"
                class="kw-btn danger small"
                :aria-label="t('刪除文件 {0}', doc.name)"
                :disabled="deletingDocId === doc.id"
                :aria-busy="deletingDocId === doc.id"
                @click="deleteDocument(doc)"
              >
                <i class="bi bi-trash3" aria-hidden="true"></i>
                {{ deletingDocId === doc.id ? t('刪除中…') : t('刪除') }}
              </button>
            </div>

            <!-- Inline rename and file replacement -->
            <div v-if="replacingDocId === doc.id" class="kw-doc-subpanel">
              <div class="kw-field">
                <label for="kw-replace-name" class="kw-field-label">{{ t('文件名稱') }}</label>
                <input
                  id="kw-replace-name"
                  v-model="replaceDraft.name"
                  type="text"
                  class="kw-input"
                  maxlength="255"
                  :disabled="savingReplace"
                >
              </div>
              <div class="kw-field">
                <label for="kw-replace-file" class="kw-field-label">{{ t('覆蓋檔案（選填，留空則只更新名稱）') }}</label>
                <FilePicker
                  id="kw-replace-file"
                  accept=".txt,.md,.pdf,.docx"
                  :disabled="savingReplace"
                  @change="handleReplaceFileChange"
                />
              </div>
              <div class="kw-btn-row">
                <button
                  type="button"
                  class="kw-btn primary small"
                  :disabled="savingReplace"
                  :aria-busy="savingReplace"
                  @click="submitReplaceDocument(doc)"
                >
                  {{ savingReplace ? t('更新中…') : t('確認更新') }}
                </button>
                <button type="button" class="kw-btn small" :disabled="savingReplace" @click="cancelReplaceDocument">
                  {{ t('取消') }}
                </button>
              </div>
            </div>

            <!-- Read-only chunk preview -->
            <div v-if="expandedChunksDocId === doc.id" class="kw-doc-subpanel kw-chunks-panel">
              <div class="kw-section-head">
                <strong>{{ t('唯讀切分片段預覽（{0} 段）', chunksCache[doc.id]?.length ?? 0) }}</strong>
                <span class="kw-hint">{{ t('切分片段為唯讀預覽；如需修改內容請編輯原檔或覆蓋上傳。') }}</span>
              </div>
              <p v-if="loadingChunksDocId === doc.id" class="kw-hint" role="status">{{ t('正在載入片段…') }}</p>
              <p v-else-if="!(chunksCache[doc.id] || []).length" class="kw-hint">{{ t('此文件目前沒有切分片段。') }}</p>
              <ol v-else class="kw-chunks-list">
                <li v-for="chunk in chunksCache[doc.id]" :key="chunk.index" class="kw-chunk-card">
                  <div class="kw-chunk-head">
                    <span class="mono">#{{ chunk.index + 1 }}</span>
                    <span class="kw-hint num">{{ t('{0} 字元', chunk.char_count) }}</span>
                  </div>
                  <p>{{ chunk.content }}</p>
                </li>
              </ol>
            </div>
          </li>
        </ul>

        <button
          v-if="currentDocumentsEntry.has_more"
          type="button"
          class="kw-btn small"
          :disabled="currentDocumentsEntry.loading"
          @click="loadDocuments(dataset.id, currentDocumentsEntry.page + 1)"
        >
          {{ t('載入更多文件') }}
        </button>
      </section>

  <KnowledgeRetrievalTest :key="dataset.id" :dataset="dataset" />
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import FilePicker from '../FilePicker.vue'
import { inject, reactive, ref } from 'vue'
import KnowledgeNoteEditor from './KnowledgeNoteEditor.vue'
import KnowledgeRetrievalTest from './KnowledgeRetrievalTest.vue'
import { knowledgeApi } from '../../knowledge/api.js'
import { emptyDocumentsEntry } from '../../knowledge/useKnowledgeData.js'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'
import { docIcon, docStatusClass, docStatusLabel, formatBytes, isTextDocument } from '../../knowledge/format.js'

defineProps({
  dataset: { type: Object, required: true }
})

const { feedback, data } = inject(KNOWLEDGE_WORKBENCH)
const { setErrorSummary, clearErrorSummary, setNotice } = feedback
const {
  status, selectedDatasetId, documentMap, isReindexingDataset, reindexingAll,
  currentDocumentsEntry,
  loadStatus, loadDatasets, loadDocuments, reindexDataset
} = data

// Local state; the parent keys this component by dataset id, so everything
// below resets whenever the selection changes.
const noteEditorRef = ref(null)
const uploadInputRef = ref(null)
const uploadingFile = ref(false)
const draggingOver = ref(false)
const loadingDocId = ref('')
const replacingDocId = ref('')
const replaceDraft = reactive({ name: '', file: null })
const savingReplace = ref(false)
const deletingDocId = ref('')
const expandedChunksDocId = ref('')
const loadingChunksDocId = ref('')
const chunksCache = ref({})

function forgetChunks(documentId) {
  const nextCache = { ...chunksCache.value }
  delete nextCache[documentId]
  chunksCache.value = nextCache
}

function triggerUploadInput() {
  uploadInputRef.value?.click?.()
}

async function uploadSingleFile(file) {
  if (!file || !selectedDatasetId.value) return
  uploadingFile.value = true
  clearErrorSummary()
  const datasetId = selectedDatasetId.value
  try {
    const formData = new FormData()
    formData.append('file', file)
    const uploaded = await knowledgeApi.uploadDocument(datasetId, formData)
    const entry = documentMap.value[datasetId] || emptyDocumentsEntry()
    const rest = entry.documents.filter(d => d.id !== uploaded.id)
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { ...entry, documents: [uploaded, ...rest], total: rest.length + 1 }
    }
    setNotice(t('已上傳「{0}」。', uploaded.name))
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary(t('上傳文件失敗'), error.message)
  } finally {
    uploadingFile.value = false
  }
}

async function handleFileInputChange(event) {
  const file = event?.target?.files?.[0]
  await uploadSingleFile(file)
  if (event?.target) event.target.value = ''
}

async function handleFileDrop(event) {
  draggingOver.value = false
  const file = event?.dataTransfer?.files?.[0]
  await uploadSingleFile(file)
}

async function openEditDocument(doc) {
  if (!selectedDatasetId.value) return
  loadingDocId.value = doc.id
  clearErrorSummary()
  try {
    const content = await knowledgeApi.getDocumentContent(selectedDatasetId.value, doc.id)
    if (content.editable === false) {
      setErrorSummary(t('此文件不支援線上文字編輯'), t('請使用「重新命名 / 覆蓋上傳」更新此檔案。'))
      return
    }
    noteEditorRef.value?.openEdit(doc, content)
  } catch (error) {
    setErrorSummary(t('無法讀取文件內容'), error.message)
  } finally {
    loadingDocId.value = ''
  }
}

function openReplaceDocument(doc) {
  replacingDocId.value = doc.id
  replaceDraft.name = doc.name
  replaceDraft.file = null
}

function cancelReplaceDocument() {
  replacingDocId.value = ''
  replaceDraft.name = ''
  replaceDraft.file = null
}

function handleReplaceFileChange(event) {
  replaceDraft.file = event?.target?.files?.[0] || null
}

async function submitReplaceDocument(doc) {
  const datasetId = selectedDatasetId.value
  const name = replaceDraft.name.trim()
  if (!name && !replaceDraft.file) {
    setErrorSummary(t('更新文件驗證未通過'), t('請輸入新名稱或選擇要覆蓋上傳的檔案。'), { fieldId: 'kw-replace-name' })
    return
  }
  savingReplace.value = true
  clearErrorSummary()
  try {
    const updated = await knowledgeApi.updateDocument(datasetId, doc.id, { name, file: replaceDraft.file })
    const entry = documentMap.value[datasetId]
    if (entry) {
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: { ...entry, documents: entry.documents.map(d => d.id === doc.id ? updated : d) }
      }
    }
    const nextCache = { ...chunksCache.value }
    delete nextCache[doc.id]
    chunksCache.value = nextCache
    cancelReplaceDocument()
    setNotice(t('已更新文件「{0}」。', updated.name))
    await loadStatus()
  } catch (error) {
    setErrorSummary(t('更新文件失敗'), error.message)
  } finally {
    savingReplace.value = false
  }
}

async function toggleDocumentChunks(doc) {
  if (expandedChunksDocId.value === doc.id) {
    expandedChunksDocId.value = ''
    return
  }
  expandedChunksDocId.value = doc.id
  loadingChunksDocId.value = doc.id
  clearErrorSummary()
  try {
    const result = await knowledgeApi.getChunks(selectedDatasetId.value, doc.id)
    chunksCache.value = { ...chunksCache.value, [doc.id]: result.chunks || [] }
  } catch (error) {
    expandedChunksDocId.value = ''
    setErrorSummary(t('無法讀取文件片段'), error.message)
  } finally {
    loadingChunksDocId.value = ''
  }
}

async function deleteDocument(doc) {
  const datasetId = selectedDatasetId.value
  deletingDocId.value = doc.id
  clearErrorSummary()
  try {
    await knowledgeApi.deleteDocument(datasetId, doc.id)
    const entry = documentMap.value[datasetId]
    if (entry) {
      const nextDocs = entry.documents.filter(d => d.id !== doc.id)
      documentMap.value = {
        ...documentMap.value,
        [datasetId]: { ...entry, documents: nextDocs, total: Math.max(0, (entry.total || 1) - 1) }
      }
    }
    if (expandedChunksDocId.value === doc.id) expandedChunksDocId.value = ''
    if (replacingDocId.value === doc.id) cancelReplaceDocument()
    setNotice(t('已刪除文件「{0}」。', doc.name))
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary(t('無法刪除文件'), error.message)
  } finally {
    deletingDocId.value = ''
  }
}
</script>
