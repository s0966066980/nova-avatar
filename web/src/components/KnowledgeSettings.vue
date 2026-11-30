<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="rag-editor">
    <div class="rag-heading">
      <div><h3>知識庫與文本</h3><p>設定「{{ profileName }}」可以參考的資料。{{ ragScopeLabel(selection) }}</p></div>
      <button type="button" :disabled="loading || disabled" @click="refresh">{{ loading ? '狀態檢查中…' : '重新整理知識庫' }}</button>
    </div>
    <p class="rag-hint">選擇會隨這份數位人設定檔儲存；即使共用人物素材，也各自使用自己的文本。</p>
    <p v-if="loadError" class="rag-alert" role="alert">{{ loadError }}</p>
    <p v-else-if="!loading && !ready" class="rag-alert" role="alert">{{ statusError || '知識庫嵌入服務目前無法使用，請確認本機嵌入服務狀態。' }}</p>
    <p v-else-if="ready" class="rag-connected status-chip is-ok" role="status">
      <span class="status-dot" aria-hidden="true"></span>知識庫已就緒<template v-if="embeddingModel"> · 嵌入模型：{{ embeddingModel }}</template>
    </p>
    <label class="rag-check"><input type="checkbox" :checked="selection.enabled" :disabled="disabled" @change="update({ enabled: $event.target.checked })">為「{{ profileName }}」啟用知識庫檢索</label>
    <div class="rag-columns">
      <section aria-label="選擇知識庫">
        <h4>1. 選擇與管理知識庫 <small>{{ selection.dataset_ids.length }} / 8</small></h4>
        <div class="rag-create-row">
          <input type="text" v-model="newDatasetName" maxlength="80" placeholder="輸入新知識庫名稱" aria-label="新知識庫名稱" :disabled="disabled || creatingDataset || !ready">
          <button type="button" :disabled="disabled || creatingDataset || !ready || !newDatasetName.trim()" @click="createDataset">{{ creatingDataset ? '建立中…' : '建立知識庫' }}</button>
        </div>
        <p v-if="datasetActionError" class="rag-alert" role="alert">{{ datasetActionError }}</p>
        <div class="rag-list">
          <div v-for="dataset in datasets" :key="dataset.id" class="rag-item-wrap">
            <div class="rag-item-row">
              <label class="rag-item">
                <input type="checkbox" :checked="selection.dataset_ids.includes(dataset.id)" :disabled="disabled || (!selection.dataset_ids.includes(dataset.id) && selection.dataset_ids.length >= 8)" @change="chooseDataset(dataset.id, $event.target.checked)">
                <span><strong>{{ dataset.name }}</strong><small>{{ dataset.document_count }} 份文件 · {{ dataset.embedding_model || '未指定嵌入模型' }}</small></span>
              </label>
              <button type="button" class="rag-danger-btn" :aria-label="`刪除知識庫 ${dataset.name}`" :disabled="disabled || deletingDatasetId === dataset.id || reindexingDatasetId === dataset.id" @click="deleteDataset(dataset)">{{ deletingDatasetId === dataset.id ? '刪除中…' : '刪除' }}</button>
            </div>
            <div v-if="dataset.needs_reindex" class="rag-alert rag-reindex-alert" role="status">
              <span>此知識庫嵌入模型與目前設定不符，需重建索引後才能檢索。</span>
              <button type="button" :disabled="disabled || reindexingDatasetId === dataset.id || !ready" @click="reindexDataset(dataset)">{{ reindexingDatasetId === dataset.id ? '重建索引中…' : '重建索引' }}</button>
            </div>
          </div>
        </div>
        <p v-if="!loading && ready && !datasets.length" class="rag-hint">目前沒有知識庫，請先建立知識庫並上傳文件。</p>
        <div v-for="id in missingDatasets" :key="id" class="rag-alert">
          已選知識庫暫時無法讀取：<code>{{ id }}</code>
          <button type="button" :disabled="disabled" @click="chooseDataset(id, false)">移除選擇</button>
        </div>
        <p class="rag-hint">移除知識庫會清除指定文件選擇，請重新勾選所需文本。</p>
      </section>
      <section aria-label="選擇文本">
        <h4>2. 設定文本範圍</h4>
        <label class="rag-check"><input type="radio" :name="`rag-scope-${profileId}`" value="all" :checked="selection.document_scope === 'all'" :disabled="disabled" @change="update({ document_scope: 'all', document_ids: [] })">使用所選知識庫的全部文件</label>
        <label class="rag-check"><input type="radio" :name="`rag-scope-${profileId}`" value="selected" :checked="selection.document_scope === 'selected'" :disabled="disabled" @change="update({ document_scope: 'selected', document_ids: [] })">只使用指定文本（最多 200 份）</label>
        <p class="rag-hint">全部文件會包含之後新增的文件；指定文本只檢索勾選的文件。</p>
        <p v-if="!selection.dataset_ids.length" class="rag-hint">先選擇知識庫，再查看文件名稱與解析狀態。</p>
        <div v-for="id in selection.dataset_ids" :key="id" class="rag-document-group">
          <div class="rag-doc-header">
            <h5>{{ datasetName(id) }}</h5>
            <label class="rag-upload-label">
              <span>{{ uploadingDatasetId === id ? '上傳與解析中…' : '上傳文件（.txt、.md、.pdf、.docx）' }}</span>
              <input type="file" accept=".txt,.md,.pdf,.docx" :disabled="disabled || uploadingDatasetId === id || !ready" @change="uploadDocument(id, $event)">
            </label>
          </div>
          <p v-if="documentActionErrors[id]" class="rag-alert" role="alert">{{ documentActionErrors[id] }}</p>
          <p v-if="documentLists[id]?.loading" class="rag-hint" role="status">正在讀取文件…</p>
          <p v-if="documentLists[id]?.error" class="rag-alert" role="alert">{{ documentLists[id].error }} <button type="button" @click="loadDocuments(id)">重試</button></p>
          <div class="rag-list">
            <div v-for="doc in documentLists[id]?.documents || []" :key="doc.id" class="rag-item-wrap">
              <div class="rag-item-row">
                <label class="rag-item">
                  <input type="checkbox" :checked="selection.document_scope === 'all' || selection.document_ids.includes(doc.id)" :disabled="disabled || selection.document_scope === 'all' || (!selection.document_ids.includes(doc.id) && selection.document_ids.length >= 200)" @change="chooseDocument(doc.id, $event.target.checked)">
                  <span><strong>{{ doc.name }}</strong><small>{{ documentStatus(doc) }}</small></span>
                </label>
                <button type="button" class="rag-danger-btn" :aria-label="`刪除文件 ${doc.name}`" :disabled="disabled || deletingDocumentId === doc.id" @click="deleteDocument(id, doc)">{{ deletingDocumentId === doc.id ? '刪除中…' : '刪除' }}</button>
              </div>
            </div>
          </div>
          <p v-if="documentLists[id] && !documentLists[id].loading && !documentLists[id].error && !documentLists[id].documents.length" class="rag-hint">這個知識庫尚無文件。</p>
          <button v-if="documentLists[id]?.has_more" type="button" :disabled="documentLists[id].loading" @click="loadDocuments(id, documentLists[id].page + 1)">載入更多文件</button>
        </div>
        <div v-for="id in missingDocuments" :key="id" class="rag-alert">已指定文件尚未在清單中載入，或已移除：<code>{{ id }}</code><button type="button" :disabled="disabled" @click="chooseDocument(id, false)">移除選擇</button></div>
        <p v-if="selection.enabled && scopeError" class="rag-alert" role="alert">{{ scopeError }}</p>
      </section>
    </div>
    <section class="rag-test">
      <h4>3. 測試此角色的檢索範圍</h4>
      <p class="rag-hint">使用目前草稿的知識庫與文本選擇，只顯示檢索片段。儲存並套用設定後，正式對話才會使用這個範圍。</p>
      <label :for="`rag-question-${profileId}`">測試問題</label>
      <textarea :id="`rag-question-${profileId}`" v-model="testQuestion" rows="3" maxlength="2000" placeholder="輸入這些文本應該能回答的問題"></textarea>
      <button type="button" :disabled="disabled || testing || !ready || Boolean(scopeError) || !testQuestion.trim()" @click="runTest">{{ testing ? '檢索中…' : '測試目前草稿' }}</button>
      <p v-if="testError" class="rag-alert" role="alert">{{ testError }}</p>
      <div v-if="testResult" role="status">
        <p>{{ testResult.sources.length ? `找到 ${testResult.sources.length} 段文本參考` : '所選範圍內沒有找到相關資料' }}</p>
        <ol class="rag-results"><li v-for="(source, index) in testResult.sources" :key="index"><strong>{{ source.document_name || '未命名文件' }}</strong><p>{{ source.content }}</p></li></ol>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { normalizeRagSelection, toggleDataset, selectionError, ragScopeLabel } from '../ragScope.js'

const props = defineProps({
  modelValue: { type: Object, required: true },
  profileId: { type: String, required: true },
  profileName: { type: String, required: true },
  disabled: Boolean
})
const emit = defineEmits(['update:modelValue'])
const selection = computed(() => normalizeRagSelection(props.modelValue))
const scopeError = computed(() => selectionError(selection.value))
const configured = ref(false), ready = ref(false), loading = ref(false), loadError = ref('')
const embeddingModel = ref(''), statusError = ref('')
const datasets = ref([]), documentLists = ref({})
const newDatasetName = ref(''), creatingDataset = ref(false), deletingDatasetId = ref(''), reindexingDatasetId = ref(''), datasetActionError = ref('')
const uploadingDatasetId = ref(''), deletingDocumentId = ref(''), documentActionErrors = ref({})
const testQuestion = ref(''), testing = ref(false), testError = ref(''), testResult = ref(null)
let generation = 0, testGeneration = 0
const missingDatasets = computed(() => ready.value ? selection.value.dataset_ids.filter(id => !datasets.value.some(d => d.id === id)) : [])
const missingDocuments = computed(() => selection.value.document_ids.filter(id => !Object.values(documentLists.value).some(list => list.documents.some(d => d.id === id))))
const datasetName = id => datasets.value.find(d => d.id === id)?.name || id
const update = changes => emit('update:modelValue', { ...selection.value, ...changes })
const chooseDataset = (id, checked) => emit('update:modelValue', toggleDataset(selection.value, id, checked))
const chooseDocument = (id, checked) => update({ document_ids: checked ? [...new Set([...selection.value.document_ids, id])] : selection.value.document_ids.filter(x => x !== id) })

function documentStatus(doc) {
  const count = `${doc.chunk_count ?? 0} 個片段`
  if (doc.status === 'ready') return `解析完成 · ${count}`
  if (doc.status === 'empty') {
    const hint = doc.error || '無可抽取文字（若為掃描版 PDF，系統不支援 OCR）'
    return `無可抽取文字 · ${count} · ${hint}`
  }
  if (doc.status === 'failed') {
    return doc.error ? `解析失敗：${doc.error} · ${count}` : `解析失敗 · ${count}`
  }
  return `解析狀態未知 · ${count}`
}

async function readJson(response) {
  const body = await response.json()
  if (!response.ok || body.code !== 0) throw Error(body.msg || '知識庫請求失敗')
  return body.data
}

async function refresh() {
  const current = ++generation
  loading.value = true; loadError.value = ''; statusError.value = ''; ready.value = false
  documentLists.value = {}
  try {
    const status = await readJson(await fetch('/api/knowledge/status'))
    if (current !== generation) return
    configured.value = Boolean(status.configured)
    embeddingModel.value = status.embedding_model || ''
    statusError.value = status.error || ''
    const isReady = Boolean(status.ready)
    if (!configured.value || !isReady) return
    const data = await readJson(await fetch('/api/knowledge/datasets'))
    if (current !== generation) return
    datasets.value = data.datasets || []; ready.value = true
    await Promise.all(selection.value.dataset_ids.map(id => loadDocuments(id)))
  } catch (error) {
    if (current === generation) loadError.value = error.message
  } finally { if (current === generation) loading.value = false }
}

async function createDataset() {
  const name = newDatasetName.value.trim()
  if (!name) return
  creatingDataset.value = true; datasetActionError.value = ''
  try {
    const created = await readJson(await fetch('/api/knowledge/datasets', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name })
    }))
    datasets.value = [...datasets.value, created]
    newDatasetName.value = ''
  } catch (error) {
    datasetActionError.value = error.message
  } finally {
    creatingDataset.value = false
  }
}

async function deleteDataset(dataset) {
  deletingDatasetId.value = dataset.id; datasetActionError.value = ''
  try {
    await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(dataset.id)}`, { method: 'DELETE' }))
    datasets.value = datasets.value.filter(d => d.id !== dataset.id)
    const nextLists = { ...documentLists.value }
    delete nextLists[dataset.id]
    documentLists.value = nextLists
    if (selection.value.dataset_ids.includes(dataset.id)) {
      chooseDataset(dataset.id, false)
    }
  } catch (error) {
    datasetActionError.value = error.message
  } finally {
    deletingDatasetId.value = ''
  }
}

async function reindexDataset(dataset) {
  reindexingDatasetId.value = dataset.id; datasetActionError.value = ''
  try {
    const result = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(dataset.id)}/reindex`, { method: 'POST' }))
    if (result?.dataset) {
      datasets.value = datasets.value.map(d => d.id === dataset.id ? result.dataset : d)
    }
    if (documentLists.value[dataset.id]) {
      await loadDocuments(dataset.id)
    }
  } catch (error) {
    datasetActionError.value = error.message
  } finally {
    reindexingDatasetId.value = ''
  }
}

async function uploadDocument(datasetId, event) {
  const file = event?.target?.files?.[0]
  if (!file) return
  uploadingDatasetId.value = datasetId
  documentActionErrors.value = { ...documentActionErrors.value, [datasetId]: '' }
  try {
    const formData = new FormData()
    formData.append('file', file)
    const uploaded = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents`, {
      method: 'POST', body: formData
    }))
    const existing = documentLists.value[datasetId] || { documents: [], loading: false, error: '', page: 1, has_more: false }
    const filtered = existing.documents.filter(d => d.id !== uploaded.id)
    documentLists.value = {
      ...documentLists.value,
      [datasetId]: { ...existing, documents: [uploaded, ...filtered] }
    }
    datasets.value = datasets.value.map(d => d.id === datasetId
      ? { ...d, document_count: (d.document_count || 0) + (filtered.length === existing.documents.length ? 1 : 0), chunk_count: (d.chunk_count || 0) + (uploaded.chunk_count || 0) }
      : d)
  } catch (error) {
    documentActionErrors.value = { ...documentActionErrors.value, [datasetId]: error.message }
  } finally {
    uploadingDatasetId.value = ''
    if (event?.target) event.target.value = ''
  }
}

async function deleteDocument(datasetId, doc) {
  deletingDocumentId.value = doc.id
  documentActionErrors.value = { ...documentActionErrors.value, [datasetId]: '' }
  try {
    await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(datasetId)}/documents/${encodeURIComponent(doc.id)}`, {
      method: 'DELETE'
    }))
    const existing = documentLists.value[datasetId]
    if (existing) {
      documentLists.value = {
        ...documentLists.value,
        [datasetId]: { ...existing, documents: existing.documents.filter(d => d.id !== doc.id) }
      }
    }
    datasets.value = datasets.value.map(d => d.id === datasetId
      ? { ...d, document_count: Math.max(0, (d.document_count || 0) - 1), chunk_count: Math.max(0, (d.chunk_count || 0) - (doc.chunk_count || 0)) }
      : d)
    if (selection.value.document_ids.includes(doc.id)) {
      chooseDocument(doc.id, false)
    }
  } catch (error) {
    documentActionErrors.value = { ...documentActionErrors.value, [datasetId]: error.message }
  } finally {
    deletingDocumentId.value = ''
  }
}

async function loadDocuments(id, page = 1) {
  const current = generation
  const entry = documentLists.value[id] = { documents: page > 1 ? documentLists.value[id]?.documents || [] : [], loading: true, error: '', page, has_more: false }
  try {
    const data = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(id)}/documents?page=${page}`))
    if (current !== generation) return
    entry.documents = [...entry.documents, ...data.documents]; entry.has_more = data.has_more
  } catch (error) { if (current === generation) entry.error = error.message }
  finally { if (current === generation) { entry.loading = false; documentLists.value = { ...documentLists.value } } }
}

async function runTest() {
  const current = ++testGeneration
  testing.value = true; testError.value = ''; testResult.value = null
  try {
    const result = await readJson(await fetch('/api/knowledge/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ profile_id: props.profileId, selection: selection.value, question: testQuestion.value.trim() })
    }))
    if (current === testGeneration) testResult.value = result
  } catch (error) { if (current === testGeneration) testError.value = error.message }
  finally { if (current === testGeneration) testing.value = false }
}

watch(() => selection.value.dataset_ids.join(','), () => {
  if (ready.value) for (const id of selection.value.dataset_ids) if (!documentLists.value[id]) loadDocuments(id)
})
watch(() => [props.profileId, JSON.stringify(selection.value), testQuestion.value], () => {
  ++testGeneration; testing.value = false; testResult.value = null; testError.value = ''
})
onMounted(refresh)
onUnmounted(() => { ++generation; ++testGeneration })
</script>

<style scoped>
.rag-editor{min-width:0}.rag-heading{display:flex;justify-content:space-between;align-items:start;gap:16px;flex-wrap:wrap}.rag-editor h3{margin:0;font-size:18px}.rag-editor h4{font-size:14px;margin:16px 0}.rag-editor h5{font-size:13px;margin:12px 0}.rag-editor p,.rag-hint{font-size:13px;line-height:1.65;color:var(--text-secondary)}.rag-heading p{margin:8px 0}.rag-columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:28px}.rag-editor label{font-size:13px}.rag-check,.rag-item{display:flex;gap:10px;align-items:center;margin:12px 0}.rag-create-row{display:flex;gap:8px;align-items:center;margin-bottom:12px}.rag-create-row input[type=text]{flex:1;min-width:0;padding:8px 10px;border:1px solid var(--border-default);border-radius:var(--radius-sm);background:var(--bg-input);color:var(--text-primary);font:inherit;font-size:13px}.rag-item-wrap{display:grid;gap:6px}.rag-item-row{display:flex;gap:8px;align-items:stretch}.rag-item-row .rag-item{flex:1;min-width:0}.rag-item{padding:12px;border:1px solid var(--border-default);border-radius:var(--radius-sm);background:var(--bg-surface-elevated);margin:0}.rag-danger-btn{flex:none;color:var(--danger)}.rag-doc-header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin:12px 0 8px}.rag-doc-header h5{margin:0}.rag-upload-label{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:var(--text-secondary)}.rag-upload-label input[type=file]{font-size:12px;max-width:220px}.rag-item span{display:grid;gap:5px;min-width:0;overflow-wrap:anywhere}.rag-editor input[type=checkbox],.rag-editor input[type=radio]{width:17px;height:17px;flex:none;accent-color:var(--brand)}.rag-list{display:grid;gap:8px;max-height:310px;overflow:auto;padding:3px}.rag-editor small{font-size:12px;color:var(--text-secondary);font-weight:400}.rag-alert{padding:12px;border:1px solid var(--warn-border);border-left:4px solid var(--warn-bar);background:var(--warn-surface);border-radius:var(--radius-sm);overflow-wrap:anywhere;font-size:13px}.rag-reindex-alert{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.rag-alert[role=alert]{border-color:var(--danger-border);border-left-color:var(--danger);background:var(--danger-surface)}.rag-connected{margin:0}.rag-editor code{color:inherit;overflow-wrap:anywhere}.rag-test{border-top:1px solid var(--border-subtle);margin-top:24px;padding-top:8px}.rag-test>label{display:block;margin-bottom:8px}.rag-editor textarea{display:block;width:100%;padding:12px;color:var(--text-primary);background:var(--bg-input);border:1px solid var(--border-default);border-radius:var(--radius-sm);font:inherit;resize:vertical;margin-bottom:12px}.rag-editor button{font-size:13px;padding:8px 12px;border:1px solid var(--border-default);background:var(--bg-surface-elevated);color:var(--text-primary);border-radius:var(--radius-sm);cursor:pointer}.rag-editor button:disabled{opacity:.5;cursor:not-allowed}.rag-editor :focus-visible{outline:2px solid var(--focus-ring);outline-offset:3px}.rag-results li{padding:12px;overflow-wrap:anywhere}.rag-results p{white-space:pre-wrap}@media(max-width:900px){.rag-columns{grid-template-columns:1fr;gap:12px}}
</style>
