<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="kw-root">
    <KnowledgeHero
      v-model:active-tab="activeTab"
      :engine-label="engineLabel"
      @refresh="refreshAll"
    />

    <!-- Focusable top error summary -->
    <div
      v-if="errorSummary"
      ref="errorSummaryRef"
      class="kw-error-summary status-banner is-danger"
      role="alert"
      tabindex="-1"
      aria-labelledby="kw-error-title"
    >
      <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
      <div class="kw-error-body">
        <strong id="kw-error-title">{{ errorSummary.title }}</strong>
        <p>{{ errorSummary.message }}</p>
        <a
          v-if="errorSummary.fieldId"
          :href="`#${errorSummary.fieldId}`"
          class="kw-error-link"
          @click.prevent="focusField(errorSummary.fieldId)"
        >
          前往修正欄位
        </a>
      </div>
      <div class="kw-error-actions">
        <button v-if="errorSummary.canRetry" type="button" class="kw-btn small" @click="refreshAll">
          重新載入
        </button>
        <button type="button" class="kw-btn small" @click="clearErrorSummary">
          關閉提示
        </button>
      </div>
    </div>

    <!-- Tab 1: Datasets and documents (two-column master-detail layout) -->
    <div
      v-show="activeTab === 'datasets'"
      id="kw-panel-datasets"
      class="kw-tabpanel"
      role="tabpanel"
      aria-labelledby="kw-tab-datasets"
    >
      <div class="kw-master-detail">
        <!-- Left column: dataset list and actions -->
        <KnowledgeDatasetList @select="selectDataset" />

        <!-- Right column: document manager, editor, chunk preview, and retrieval test -->
        <section class="kw-card kw-detail-card" aria-label="知識庫文件與試測">
          <div v-if="!selectedDataset" class="kw-empty kw-empty-large">
            <i class="bi bi-journal-richtext" aria-hidden="true"></i>
            <strong>請先選擇或建立知識庫</strong>
            <p>從左側選擇一個知識庫即可上傳文件、新增 Markdown 筆記、預覽唯讀片段與測試檢索效果。</p>
          </div>

          <template v-else>
            <div class="kw-card-head">
              <div>
                <h3><i class="bi bi-folder2-open" aria-hidden="true"></i> {{ selectedDataset.name }}</h3>
                <p class="kw-subtitle">
                  <span class="num">{{ selectedDataset.document_count ?? 0 }} 份文件</span> ·
                  <span class="num">{{ selectedDataset.chunk_count ?? 0 }} 個片段</span> ·
                  嵌入模型：<code class="mono">{{ selectedDataset.embedding_model || '未指定' }}</code>
                  <template v-if="selectedDataset.embedding_dim">（{{ selectedDataset.embedding_dim }} 維）</template>
                </p>
              </div>
              <div class="kw-btn-row">
                <button
                  v-if="selectedDataset.needs_reindex"
                  type="button"
                  class="kw-btn primary small"
                  :disabled="!status.ready || reindexingDatasetId === selectedDataset.id || reindexingAll"
                  :aria-busy="reindexingDatasetId === selectedDataset.id"
                  @click="reindexDataset(selectedDataset)"
                >
                  <i class="bi bi-arrow-repeat" :class="{ 'kw-spin': reindexingDatasetId === selectedDataset.id }" aria-hidden="true"></i>
                  {{ reindexingDatasetId === selectedDataset.id ? '重建索引中…' : '重建此知識庫索引' }}
                </button>
                <button
                  type="button"
                  class="kw-btn small"
                  :disabled="!status.ready"
                  @click="openCreateNote"
                >
                  <i class="bi bi-file-earmark-plus" aria-hidden="true"></i>
                  新增純文字／Markdown 筆記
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
                  <strong>上傳文件至「{{ selectedDataset.name }}」</strong>
                  <p>支援 <code>.txt</code>、<code>.md</code>、<code>.pdf</code>、<code>.docx</code>（單檔上限 20 MB；PDF 僅抽取文字層，不做掃描 OCR）。可直接拖曳檔案或點擊右側按鈕選取。</p>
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
                {{ uploadingFile ? '上傳與解析中…' : '選擇檔案上傳' }}
              </button>
            </div>

            <!-- Create note / inline .txt and .md editor panel -->
            <section v-if="editorMode" class="kw-editor-box" aria-label="純文字與 Markdown 編輯器">
              <div class="kw-section-head">
                <h4>
                  <i class="bi bi-pencil-square" aria-hidden="true"></i>
                  {{ editorMode === 'create' ? '新增純文字／Markdown 筆記' : `編輯文件：${noteDraft.originalName}` }}
                </h4>
                <button type="button" class="kw-btn small" :disabled="savingNote" @click="closeNoteEditor">取消</button>
              </div>
              <div class="kw-field">
                <label for="kw-note-name" class="kw-field-label">文件名稱</label>
                <input
                  id="kw-note-name"
                  v-model="noteDraft.name"
                  type="text"
                  class="kw-input"
                  maxlength="255"
                  placeholder="例如：展場開放時間.md"
                  :aria-invalid="Boolean(noteErrors.name)"
                  :aria-describedby="noteErrors.name ? 'kw-note-name-error' : undefined"
                  :disabled="savingNote"
                >
                <p v-if="noteErrors.name" id="kw-note-name-error" class="kw-field-error">{{ noteErrors.name }}</p>
              </div>
              <div class="kw-field">
                <label for="kw-note-content" class="kw-field-label">文件內容</label>
                <textarea
                  id="kw-note-content"
                  v-model="noteDraft.content"
                  class="kw-textarea"
                  rows="7"
                  placeholder="輸入純文字或 Markdown 內容，儲存後將自動重新切分並建立向量索引…"
                  :aria-invalid="Boolean(noteErrors.content)"
                  :aria-describedby="noteErrors.content ? 'kw-note-content-error' : undefined"
                  :disabled="savingNote"
                ></textarea>
                <p v-if="noteErrors.content" id="kw-note-content-error" class="kw-field-error">{{ noteErrors.content }}</p>
              </div>
              <div class="kw-btn-row">
                <button
                  type="button"
                  class="kw-btn primary"
                  :disabled="savingNote"
                  :aria-busy="savingNote"
                  @click="saveNote"
                >
                  <i class="bi bi-check2" aria-hidden="true"></i>
                  {{ savingNote ? '儲存與索引中…' : (editorMode === 'create' ? '儲存筆記' : '儲存變更') }}
                </button>
                <button type="button" class="kw-btn" :disabled="savingNote" @click="closeNoteEditor">取消</button>
              </div>
            </section>

            <!-- Document list -->
            <section class="kw-section" aria-label="文件清單">
              <div class="kw-section-head">
                <h4><i class="bi bi-files" aria-hidden="true"></i> 文件清單</h4>
                <span class="kw-hint num">共 {{ currentDocumentsEntry.total || currentDocumentsEntry.documents.length }} 份</span>
              </div>

              <p v-if="currentDocumentsEntry.loading && !currentDocumentsEntry.documents.length" class="kw-hint" role="status">正在讀取文件清單…</p>
              <div v-else-if="currentDocumentsEntry.error" class="status-banner is-danger" role="alert">
                <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
                <span>{{ currentDocumentsEntry.error }}</span>
                <button type="button" class="kw-btn small" @click="loadDocuments(selectedDataset.id)">重試</button>
              </div>
              <p v-else-if="!currentDocumentsEntry.documents.length" class="kw-hint">
                這個知識庫尚無文件，請於上方上傳檔案或新增純文字／Markdown 筆記。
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
                      <span class="num">{{ doc.chunk_count ?? 0 }} 個片段</span>
                      <span class="num">{{ formatBytes(doc.size_bytes) }}</span>
                      <span v-if="doc.error" class="kw-doc-err">{{ doc.error }}</span>
                    </div>
                  </div>

                  <div class="kw-doc-actions">
                    <button
                      v-if="isTextDocument(doc.name)"
                      type="button"
                      class="kw-btn small"
                      :aria-label="`編輯內容 ${doc.name}`"
                      :disabled="loadingDocId === doc.id || deletingDocId === doc.id"
                      :aria-busy="loadingDocId === doc.id"
                      @click="openEditDocument(doc)"
                    >
                      <i class="bi bi-pencil-square" aria-hidden="true"></i>
                      編輯內容
                    </button>
                    <button
                      type="button"
                      class="kw-btn small"
                      :aria-label="`重新命名或覆蓋上傳 ${doc.name}`"
                      :disabled="deletingDocId === doc.id"
                      @click="openReplaceDocument(doc)"
                    >
                      <i class="bi bi-arrow-repeat" aria-hidden="true"></i>
                      重新命名 / 覆蓋上傳
                    </button>
                    <button
                      type="button"
                      class="kw-btn small"
                      :aria-label="`預覽片段 ${doc.name}`"
                      :aria-expanded="expandedChunksDocId === doc.id"
                      :disabled="loadingChunksDocId === doc.id"
                      :aria-busy="loadingChunksDocId === doc.id"
                      @click="toggleDocumentChunks(doc)"
                    >
                      <i class="bi bi-list-columns-reverse" aria-hidden="true"></i>
                      {{ expandedChunksDocId === doc.id ? '收合片段' : '預覽片段' }}
                    </button>
                    <button
                      type="button"
                      class="kw-btn danger small"
                      :aria-label="`刪除文件 ${doc.name}`"
                      :disabled="deletingDocId === doc.id"
                      :aria-busy="deletingDocId === doc.id"
                      @click="deleteDocument(doc)"
                    >
                      <i class="bi bi-trash3" aria-hidden="true"></i>
                      {{ deletingDocId === doc.id ? '刪除中…' : '刪除' }}
                    </button>
                  </div>

                  <!-- Inline rename and file replacement -->
                  <div v-if="replacingDocId === doc.id" class="kw-doc-subpanel">
                    <div class="kw-field">
                      <label for="kw-replace-name" class="kw-field-label">文件名稱</label>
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
                      <label for="kw-replace-file" class="kw-field-label">覆蓋檔案（選填，留空則只更新名稱）</label>
                      <input
                        id="kw-replace-file"
                        type="file"
                        accept=".txt,.md,.pdf,.docx"
                        class="kw-file-input"
                        :disabled="savingReplace"
                        @change="handleReplaceFileChange"
                      >
                    </div>
                    <div class="kw-btn-row">
                      <button
                        type="button"
                        class="kw-btn primary small"
                        :disabled="savingReplace"
                        :aria-busy="savingReplace"
                        @click="submitReplaceDocument(doc)"
                      >
                        {{ savingReplace ? '更新中…' : '確認更新' }}
                      </button>
                      <button type="button" class="kw-btn small" :disabled="savingReplace" @click="cancelReplaceDocument">
                        取消
                      </button>
                    </div>
                  </div>

                  <!-- Read-only chunk preview -->
                  <div v-if="expandedChunksDocId === doc.id" class="kw-doc-subpanel kw-chunks-panel">
                    <div class="kw-section-head">
                      <strong>唯讀切分片段預覽（{{ chunksCache[doc.id]?.length ?? 0 }} 段）</strong>
                      <span class="kw-hint">切分片段為唯讀預覽；如需修改內容請編輯原檔或覆蓋上傳。</span>
                    </div>
                    <p v-if="loadingChunksDocId === doc.id" class="kw-hint" role="status">正在載入片段…</p>
                    <p v-else-if="!(chunksCache[doc.id] || []).length" class="kw-hint">此文件目前沒有切分片段。</p>
                    <ol v-else class="kw-chunks-list">
                      <li v-for="chunk in chunksCache[doc.id]" :key="chunk.index" class="kw-chunk-card">
                        <div class="kw-chunk-head">
                          <span class="mono">#{{ chunk.index + 1 }}</span>
                          <span class="kw-hint num">{{ chunk.char_count }} 字元</span>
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
                @click="loadDocuments(selectedDataset.id, currentDocumentsEntry.page + 1)"
              >
                載入更多文件
              </button>
            </section>

            <!-- Built-in live retrieval test -->
            <section class="kw-section kw-test-section" aria-label="即時檢索試測">
              <h4><i class="bi bi-search" aria-hidden="true"></i> 即時檢索試測</h4>
              <p class="kw-hint">針對「{{ selectedDataset.name }}」執行向量檢索，確認文件切分與相似度排序是否符合預期。</p>
              <div class="kw-field">
                <label for="kw-test-question" class="kw-field-label">測試問題</label>
                <textarea
                  id="kw-test-question"
                  v-model="testQuestion"
                  class="kw-textarea"
                  rows="2"
                  maxlength="2000"
                  placeholder="輸入訪客可能會問的問題，例如：請問開放時間與票價？"
                ></textarea>
              </div>
              <div class="kw-btn-row">
                <button
                  type="button"
                  class="kw-btn primary"
                  :disabled="testingRetrieval || !status.ready || !testQuestion.trim() || selectedDataset.needs_reindex"
                  :aria-busy="testingRetrieval"
                  @click="runRetrievalTest"
                >
                  <i class="bi bi-play-fill" aria-hidden="true"></i>
                  {{ testingRetrieval ? '檢索中…' : '執行檢索試測' }}
                </button>
                <span v-if="selectedDataset.needs_reindex" class="kw-hint">請先重建此知識庫索引後再執行試測。</span>
              </div>
              <div v-if="testResult" class="kw-test-results" role="status">
                <p class="kw-result-summary">
                  {{ testResult.sources.length ? `找到 ${testResult.sources.length} 段檢索參考` : '此知識庫內沒有找到相關片段' }}
                </p>
                <ol v-if="testResult.sources.length" class="kw-hit-list">
                  <li v-for="(hit, idx) in testResult.sources" :key="idx" class="kw-hit-card">
                    <div class="kw-hit-head">
                      <strong>{{ hit.document_name || '未命名文件' }}</strong>
                      <span v-if="formatScore(hit.score)" class="kw-score-pill">{{ formatScore(hit.score) }}</span>
                    </div>
                    <p>{{ hit.content }}</p>
                  </li>
                </ol>
              </div>
            </section>
          </template>
        </section>
      </div>
    </div>

    <!-- Tab 2: Embedding models and weights -->
    <KnowledgeModelsTab v-show="activeTab === 'models'" />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, provide, reactive, ref, watch } from 'vue'
import KnowledgeDatasetList from './knowledge/KnowledgeDatasetList.vue'
import KnowledgeHero from './knowledge/KnowledgeHero.vue'
import KnowledgeModelsTab from './knowledge/KnowledgeModelsTab.vue'
import { knowledgeApi } from '../knowledge/api.js'
import { emptyDocumentsEntry } from '../knowledge/useKnowledgeData.js'
import { KNOWLEDGE_WORKBENCH, createKnowledgeWorkbench } from '../knowledge/workbench.js'
import { docIcon, docStatusClass, docStatusLabel, formatBytes, formatScore, isTextDocument } from '../knowledge/format.js'

const props = defineProps({
  active: { type: Boolean, default: true }
})
const emit = defineEmits(['status-updated', 'notification'])

const activeTab = ref('datasets')

const workbench = createKnowledgeWorkbench(emit)
provide(KNOWLEDGE_WORKBENCH, workbench)
const {
  notice, errorSummary, errorSummaryRef, setErrorSummary, clearErrorSummary, focusField, setNotice
} = workbench.feedback
const {
  status, datasets, selectedDatasetId, documentMap, reindexingDatasetId, reindexingAll,
  selectedDataset, currentDocumentsEntry,
  loadStatus, loadDatasets, loadDocuments, reindexDataset
} = workbench.data
const { loadModels, ensureModelPolling, stopModelPolling } = workbench.models

// Document upload / note editor / replace / chunks / test state
const uploadInputRef = ref(null)
const uploadingFile = ref(false)
const draggingOver = ref(false)
const editorMode = ref('') // '' | 'create' | 'edit'
const noteDraft = reactive({ documentId: '', originalName: '', name: '', content: '' })
const noteErrors = reactive({ name: '', content: '' })
const savingNote = ref(false)
const loadingDocId = ref('')
const replacingDocId = ref('')
const replaceDraft = reactive({ name: '', file: null })
const savingReplace = ref(false)
const deletingDocId = ref('')
const expandedChunksDocId = ref('')
const loadingChunksDocId = ref('')
const chunksCache = ref({})

const testQuestion = ref('')
const testingRetrieval = ref(false)
const testResult = ref(null)

// Display-only fallback; the hero renders it.
const engineLabel = computed(() => status.value.engine || 'Haystack + Qdrant')

async function refreshAll() {
  clearErrorSummary()
  notice.value = ''
  await loadStatus()
  await Promise.all([loadDatasets(), loadModels()])
}

function selectDataset(datasetId) {
  selectedDatasetId.value = datasetId
  editorMode.value = ''
  replacingDocId.value = ''
  expandedChunksDocId.value = ''
  testResult.value = null
  loadDocuments(datasetId)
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
    setNotice(`已上傳「${uploaded.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary('上傳文件失敗', error.message)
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

function openCreateNote() {
  editorMode.value = 'create'
  noteDraft.documentId = ''
  noteDraft.originalName = ''
  noteDraft.name = ''
  noteDraft.content = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

function closeNoteEditor() {
  editorMode.value = ''
  noteErrors.name = ''
  noteErrors.content = ''
}

async function openEditDocument(doc) {
  if (!selectedDatasetId.value) return
  loadingDocId.value = doc.id
  clearErrorSummary()
  try {
    const data = await knowledgeApi.getDocumentContent(selectedDatasetId.value, doc.id)
    if (data.editable === false) {
      setErrorSummary('此文件不支援線上文字編輯', '請使用「重新命名 / 覆蓋上傳」更新此檔案。')
      return
    }
    editorMode.value = 'edit'
    noteDraft.documentId = doc.id
    noteDraft.originalName = data.name || doc.name
    noteDraft.name = data.name || doc.name
    noteDraft.content = data.content ?? ''
    noteErrors.name = ''
    noteErrors.content = ''
  } catch (error) {
    setErrorSummary('無法讀取文件內容', error.message)
  } finally {
    loadingDocId.value = ''
  }
}

async function saveNote() {
  noteErrors.name = ''
  noteErrors.content = ''
  const name = noteDraft.name.trim()
  if (!name) {
    noteErrors.name = '請輸入文件名稱。'
    setErrorSummary('文件驗證未通過', noteErrors.name, { fieldId: 'kw-note-name' })
    return
  }
  if (!noteDraft.content.trim()) {
    noteErrors.content = '請輸入文件內容。'
    setErrorSummary('文件驗證未通過', noteErrors.content, { fieldId: 'kw-note-content' })
    return
  }
  const datasetId = selectedDatasetId.value
  savingNote.value = true
  clearErrorSummary()
  try {
    let savedDoc
    if (editorMode.value === 'create') {
      savedDoc = await knowledgeApi.createNote(datasetId, { name, content: noteDraft.content })
    } else {
      savedDoc = await knowledgeApi.saveNote(datasetId, noteDraft.documentId, { name, content: noteDraft.content })
      const nextCache = { ...chunksCache.value }
      delete nextCache[noteDraft.documentId]
      chunksCache.value = nextCache
    }
    const entry = documentMap.value[datasetId] || emptyDocumentsEntry()
    const filtered = entry.documents.filter(d => d.id !== savedDoc.id)
    documentMap.value = {
      ...documentMap.value,
      [datasetId]: { ...entry, documents: [savedDoc, ...filtered], total: filtered.length + 1 }
    }
    closeNoteEditor()
    setNotice(`已儲存並更新索引「${savedDoc.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary('儲存文件失敗', error.message)
  } finally {
    savingNote.value = false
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
    setErrorSummary('更新文件驗證未通過', '請輸入新名稱或選擇要覆蓋上傳的檔案。', { fieldId: 'kw-replace-name' })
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
    setNotice(`已更新文件「${updated.name}」。`)
    await loadStatus()
  } catch (error) {
    setErrorSummary('更新文件失敗', error.message)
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
    const data = await knowledgeApi.getChunks(selectedDatasetId.value, doc.id)
    chunksCache.value = { ...chunksCache.value, [doc.id]: data.chunks || [] }
  } catch (error) {
    expandedChunksDocId.value = ''
    setErrorSummary('無法讀取文件片段', error.message)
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
    setNotice(`已刪除文件「${doc.name}」。`)
    await Promise.all([loadDatasets(), loadStatus()])
  } catch (error) {
    setErrorSummary('無法刪除文件', error.message)
  } finally {
    deletingDocId.value = ''
  }
}

async function runRetrievalTest() {
  const question = testQuestion.value.trim()
  if (!question || !selectedDatasetId.value) return
  testingRetrieval.value = true
  testResult.value = null
  clearErrorSummary()
  try {
    const data = await knowledgeApi.testRetrieval(question, [selectedDatasetId.value])
    testResult.value = data
  } catch (error) {
    setErrorSummary('檢索試測失敗', error.message)
  } finally {
    testingRetrieval.value = false
  }
}

watch(() => props.active, isActive => {
  if (isActive) ensureModelPolling()
  else stopModelPolling()
})

onMounted(() => {
  refreshAll()
})

onUnmounted(() => {
  workbench.feedback.markUnmounted()
  stopModelPolling()
})
</script>

<style src="./knowledge/workbench.css"></style>
