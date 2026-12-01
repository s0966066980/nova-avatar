<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section class="rag-card rag-editor">
    <div class="rag-heading">
      <div>
        <h2><i class="bi bi-journal-text" aria-hidden="true"></i> 知識庫檢索</h2>
        <p>設定數位人「<strong>{{ avatarId || '尚未選擇' }}</strong>」回答時可參考的知識庫與文本範圍。{{ ragScopeLabel(scopeDraft) }}</p>
      </div>
      <div class="rag-heading-actions">
        <span class="status-chip" :class="statusChipClass" role="status" aria-atomic="true">
          <span class="status-dot" aria-hidden="true"></span>
          {{ statusChipText }}
        </span>
        <button type="button" class="rag-workbench-btn" :disabled="disabled" @click="emit('open-workbench')">
          <i class="bi bi-database-fill-gear" aria-hidden="true"></i>
          前往知識庫工作台管理內容與模型
        </button>
        <button type="button" :disabled="loading || disabled || !avatarId" :aria-busy="loading" @click="load">
          {{ loading ? '狀態檢查中…' : '重新整理知識庫' }}
        </button>
      </div>
    </div>

    <p class="rag-hint">
      啟用狀態、知識庫範圍與嚴格拒答設定只套用於目前數位人；新增、編輯、上傳文本與切換嵌入模型請至「知識庫工作台」操作。
    </p>
    <p v-if="loadError" class="rag-alert" role="alert">{{ loadError }}</p>
    <p v-else-if="!loading && !configured" class="rag-alert" role="alert">
      {{ statusError || '尚未設定知識庫嵌入服務。' }}
    </p>
    <p v-else-if="!loading && !ready && statusError" class="rag-alert" role="alert">
      {{ statusError }}
    </p>
    <p v-else-if="ready" class="rag-connected status-chip is-ok" role="status">
      <span class="status-dot" aria-hidden="true"></span>
      知識庫已就緒<template v-if="embeddingModel"> · 嵌入模型：{{ embeddingModel }}</template>
    </p>
    <p v-else-if="!loading && configured" class="rag-hint" role="status">
      嵌入服務按需待命，將於首次查詢、測試檢索或開啟工作台時自動啟動<template v-if="embeddingModel">（模型：{{ embeddingModel }}）</template>。
    </p>

    <div class="rag-toggle-row">
      <label class="rag-check">
        <input
          type="checkbox"
          :checked="draft.enabled"
          :disabled="!avatarId || saving || disabled"
          @change="draft.enabled = $event.target.checked"
        >
        <span>為「{{ avatarId || '尚未選擇' }}」啟用知識庫檢索</span>
      </label>
      <span class="rag-hint">儲存後從下一輪對話生效</span>
    </div>

    <div class="rag-strict-box">
      <label class="rag-check">
        <input
          id="rag-strict-grounding"
          type="checkbox"
          :checked="draft.strictGrounding"
          :disabled="!avatarId || saving || disabled"
          @change="draft.strictGrounding = $event.target.checked"
        >
        <span>嚴格依據拒答模式</span>
      </label>
      <p class="rag-hint">
        開啟後，知識庫無命中、檢索逾時或無法連線時將直接輸出安全拒答訊息，不交由模型自由編造（已勾選本輪參考附件與天氣查詢除外）。
      </p>
      <label class="rag-field-label" for="rag-refusal-message">拒答話術（留空時自動套用預設安全訊息）</label>
      <textarea
        id="rag-refusal-message"
        v-model="draft.refusalMessage"
        rows="2"
        maxlength="300"
        :disabled="!avatarId || saving || disabled"
        :placeholder="DEFAULT_REFUSAL_MESSAGE"
      ></textarea>
    </div>

    <div class="rag-columns">
      <section aria-label="選擇知識庫">
        <h4>1. 選擇知識庫 <small>{{ draft.datasetIds.length }} / 8</small></h4>
        <div v-if="loading" class="rag-hint" role="status">正在載入知識庫…</div>
        <div v-else class="rag-list">
          <div v-for="dataset in datasets" :key="dataset.id" class="rag-item-wrap">
            <label class="rag-item">
              <input
                type="checkbox"
                :checked="draft.datasetIds.includes(dataset.id)"
                :disabled="!avatarId || saving || disabled || (!draft.datasetIds.includes(dataset.id) && draft.datasetIds.length >= 8)"
                @change="chooseDataset(dataset.id, $event.target.checked)"
              >
              <span>
                <strong>
                  {{ dataset.name }}
                  <span v-if="dataset.needs_reindex" class="status-chip is-warn rag-inline-chip">需重建索引</span>
                </strong>
                <small>{{ dataset.document_count }} 份文件 · {{ dataset.embedding_model || '未指定嵌入模型' }}</small>
              </span>
            </label>
            <div v-if="dataset.needs_reindex" class="rag-alert rag-reindex-alert" role="status">
              <span>此知識庫嵌入模型（{{ dataset.embedding_model || '舊模型' }}）與目前設定不符，需重建索引後才能檢索。</span>
              <button type="button" :disabled="disabled" @click="emit('open-workbench')">前往工作台重建</button>
            </div>
          </div>
        </div>
        <p v-if="!loading && configured && datasetsLoaded && !datasets.length" class="rag-hint">
          目前沒有知識庫，請點擊上方按鈕前往知識庫工作台建立並上傳文件。
        </p>
        <div v-for="id in missingDatasets" :key="id" class="rag-alert">
          已選知識庫暫時無法讀取：<code>{{ id }}</code>
          <button type="button" :disabled="saving || disabled" @click="chooseDataset(id, false)">移除選擇</button>
        </div>
        <p class="rag-hint">移除知識庫會清除指定文件選擇，請重新勾選所需文本。</p>
      </section>

      <section aria-label="選擇文本">
        <h4>2. 設定文本範圍</h4>
        <label class="rag-check">
          <input
            type="radio"
            :name="`rag-scope-${avatarId || 'default'}`"
            value="all"
            :checked="draft.documentScope === 'all'"
            :disabled="!avatarId || saving || disabled"
            @change="setDocumentScope('all')"
          >
          使用所選知識庫的全部文件
        </label>
        <label class="rag-check">
          <input
            type="radio"
            :name="`rag-scope-${avatarId || 'default'}`"
            value="selected"
            :checked="draft.documentScope === 'selected'"
            :disabled="!avatarId || saving || disabled"
            @change="setDocumentScope('selected')"
          >
          只使用指定文本（最多 200 份）
        </label>
        <p class="rag-hint">全部文件會包含之後新增的文件；指定文本只檢索勾選的文件。</p>
        <p v-if="!draft.datasetIds.length" class="rag-hint">先選擇知識庫，再查看文件名稱與解析狀態。</p>

        <div v-for="id in draft.datasetIds" :key="id" class="rag-document-group">
          <div class="rag-doc-header">
            <h5>{{ datasetName(id) }}</h5>
          </div>
          <p v-if="documentLists[id]?.loading" class="rag-hint" role="status">正在讀取文件…</p>
          <p v-if="documentLists[id]?.error" class="rag-alert" role="alert">
            {{ documentLists[id].error }}
            <button type="button" @click="loadDocuments(id)">重試</button>
          </p>
          <div class="rag-list">
            <div v-for="doc in documentLists[id]?.documents || []" :key="doc.id" class="rag-item-wrap">
              <label class="rag-item">
                <input
                  type="checkbox"
                  :checked="draft.documentScope === 'all' || draft.documentIds.includes(doc.id)"
                  :disabled="!avatarId || saving || disabled || draft.documentScope === 'all' || (!draft.documentIds.includes(doc.id) && draft.documentIds.length >= 200)"
                  @change="chooseDocument(doc.id, $event.target.checked)"
                >
                <span>
                  <strong>{{ doc.name }}</strong>
                  <small>{{ documentStatus(doc) }}</small>
                </span>
              </label>
            </div>
          </div>
          <p
            v-if="documentLists[id] && !documentLists[id].loading && !documentLists[id].error && !documentLists[id].documents.length"
            class="rag-hint"
          >
            這個知識庫尚無文件。
          </p>
          <button
            v-if="documentLists[id]?.has_more"
            type="button"
            :disabled="documentLists[id].loading"
            @click="loadDocuments(id, documentLists[id].page + 1)"
          >
            載入更多文件
          </button>
        </div>

        <div v-for="id in missingDocuments" :key="id" class="rag-alert">
          已指定文件尚未在清單中載入，或已移除：<code>{{ id }}</code>
          <button type="button" :disabled="saving || disabled" @click="chooseDocument(id, false)">移除選擇</button>
        </div>
        <p v-if="draft.enabled && scopeError" class="rag-alert" role="alert">{{ scopeError }}</p>
      </section>
    </div>

    <div class="rag-actions">
      <button
        type="button"
        class="rag-primary"
        :disabled="!avatarId || saving || disabled || !dirty"
        :aria-busy="saving"
        @click="save"
      >
        {{ saving ? '儲存中…' : '儲存檢索設定' }}
      </button>
    </div>
    <p v-if="saveNotice" class="rag-notice" role="status" aria-atomic="true">{{ saveNotice }}</p>
    <p v-if="saveError" class="rag-alert" role="alert">{{ saveError }}</p>

    <section class="rag-test">
      <h4>3. 測試檢索範圍</h4>
      <p class="rag-hint">使用目前草稿的知識庫與文本選擇，只顯示檢索片段。儲存設定後，正式對話才會使用這個範圍。</p>
      <label class="rag-field-label" for="rag-test-question">測試問題</label>
      <textarea
        id="rag-test-question"
        v-model="testQuestion"
        rows="3"
        maxlength="2000"
        placeholder="輸入這些文本應該能回答的問題"
      ></textarea>
      <div class="rag-actions">
        <button
          type="button"
          class="rag-primary"
          :disabled="disabled || testing || !configured || Boolean(statusError) || Boolean(scopeError) || !testQuestion.trim()"
          :aria-busy="testing"
          @click="runTest"
        >
          {{ testing ? '檢索中…' : '測試目前草稿' }}
        </button>
      </div>
      <p v-if="testError" class="rag-alert" role="alert">{{ testError }}</p>
      <div v-if="testResult" role="status" aria-atomic="true">
        <p class="rag-result-summary">
          {{ testResult.sources.length ? `找到 ${testResult.sources.length} 段文本參考` : '所選範圍內沒有找到相關資料' }}
        </p>
        <ol v-if="testResult.sources.length" class="rag-results">
          <li v-for="(source, index) in testResult.sources" :key="`${source.document_id || 'src'}-${index}`">
            <div class="rag-result-head">
              <strong>{{ source.document_name || '未命名文件' }}</strong>
              <span v-if="formatScore(source.score)" class="rag-score-badge">{{ formatScore(source.score) }}</span>
            </div>
            <p>{{ source.content }}</p>
          </li>
        </ol>
      </div>
    </section>
  </section>
</template>

<script setup>
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  normalizeRagSelection,
  toggleDataset,
  selectionError,
  ragScopeLabel,
  formatScore,
  readJson
} from '../ragScope.js'

const DEFAULT_REFUSAL_MESSAGE = '抱歉，目前的知識庫中找不到足夠的相關資料，無法確認此問題，建議洽詢現場或客服人員。'

const props = defineProps({
  avatarId: { type: String, default: '' },
  active: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false }
})
const emit = defineEmits(['open-workbench'])

const draft = reactive({
  enabled: false,
  strictGrounding: true,
  refusalMessage: DEFAULT_REFUSAL_MESSAGE,
  datasetIds: [],
  documentScope: 'all',
  documentIds: []
})
const saved = reactive({
  enabled: false,
  strictGrounding: true,
  refusalMessage: DEFAULT_REFUSAL_MESSAGE,
  datasetIds: [],
  documentScope: 'all',
  documentIds: []
})

const configured = ref(false)
const ready = ref(false)
const datasetsLoaded = ref(false)
const loading = ref(false)
const loadError = ref('')
const statusError = ref('')
const embeddingModel = ref('')
const datasets = ref([])
const documentLists = ref({})

const saving = ref(false)
const saveError = ref('')
const saveNotice = ref('')

const testQuestion = ref('')
const testing = ref(false)
const testError = ref('')
const testResult = ref(null)

let loadGeneration = 0
let testGeneration = 0

const scopeDraft = computed(() => normalizeRagSelection({
  enabled: draft.enabled,
  dataset_ids: draft.datasetIds,
  document_scope: draft.documentScope,
  document_ids: draft.documentIds
}))
const scopeError = computed(() => selectionError(scopeDraft.value))

function normalizedDocIds(state) {
  return state.documentScope === 'selected' ? [...state.documentIds].sort() : []
}

const dirty = computed(() => (
  draft.enabled !== saved.enabled ||
  draft.strictGrounding !== saved.strictGrounding ||
  (draft.refusalMessage.trim() || DEFAULT_REFUSAL_MESSAGE) !== saved.refusalMessage ||
  draft.documentScope !== saved.documentScope ||
  JSON.stringify([...draft.datasetIds].sort()) !== JSON.stringify([...saved.datasetIds].sort()) ||
  JSON.stringify(normalizedDocIds(draft)) !== JSON.stringify(normalizedDocIds(saved))
))

const missingDatasets = computed(() => (
  datasetsLoaded.value ? draft.datasetIds.filter(id => !datasets.value.some(d => d.id === id)) : []
))
const missingDocuments = computed(() => (
  draft.documentIds.filter(id => !Object.values(documentLists.value).some(list => list.documents.some(d => d.id === id)))
))
const statusChipClass = computed(() => {
  if (loading.value) return 'is-busy'
  if (ready.value) return 'is-ok'
  if (!configured.value) return ''
  if (statusError.value) return 'is-warn'
  return ''
})
const statusChipText = computed(() => {
  if (loading.value) return '檢查中…'
  if (ready.value) return '知識庫已就緒'
  if (!configured.value) return '尚未設定'
  if (statusError.value) return '嵌入服務異常'
  return '按需待命（首次查詢或開啟工作台時啟動）'
})

const datasetName = id => datasets.value.find(d => d.id === id)?.name || id

function applySettingsSnapshot(data) {
  const normalized = normalizeRagSelection(data)
  saved.enabled = normalized.enabled
  saved.strictGrounding = data.strict_grounding !== false
  saved.refusalMessage = data.refusal_message || DEFAULT_REFUSAL_MESSAGE
  saved.datasetIds = [...normalized.dataset_ids]
  saved.documentScope = normalized.document_scope
  saved.documentIds = [...normalized.document_ids]

  draft.enabled = saved.enabled
  draft.strictGrounding = saved.strictGrounding
  draft.refusalMessage = saved.refusalMessage
  draft.datasetIds = [...saved.datasetIds]
  draft.documentScope = saved.documentScope
  draft.documentIds = [...saved.documentIds]
}

function chooseDataset(id, checked) {
  const next = toggleDataset(scopeDraft.value, id, checked)
  draft.datasetIds = next.dataset_ids
  draft.documentScope = next.document_scope
  draft.documentIds = next.document_ids
}

function setDocumentScope(scope) {
  draft.documentScope = scope
  draft.documentIds = []
}

function chooseDocument(id, checked) {
  draft.documentIds = checked
    ? [...new Set([...draft.documentIds, id])]
    : draft.documentIds.filter(x => x !== id)
}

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

async function loadDocuments(id, page = 1, generation = loadGeneration) {
  const prev = page > 1 ? (documentLists.value[id]?.documents || []) : []
  const entry = documentLists.value[id] = {
    documents: prev, loading: true, error: '', page, has_more: false
  }
  try {
    const data = await readJson(await fetch(`/api/knowledge/datasets/${encodeURIComponent(id)}/documents?page=${page}`))
    if (generation !== loadGeneration) return
    entry.documents = [...prev, ...(data.documents || [])]
    entry.has_more = Boolean(data.has_more)
  } catch (error) {
    if (generation === loadGeneration) entry.error = error.message
  } finally {
    if (generation === loadGeneration) {
      entry.loading = false
      documentLists.value = { ...documentLists.value }
    }
  }
}

async function load() {
  const generation = ++loadGeneration
  if (!props.active || !props.avatarId) return
  const avatarId = props.avatarId
  loading.value = true
  saving.value = false
  testing.value = false
  ready.value = false
  datasetsLoaded.value = false
  loadError.value = ''
  statusError.value = ''
  saveNotice.value = ''
  saveError.value = ''
  testResult.value = null
  documentLists.value = {}
  try {
    const [settingsData, statusData] = await Promise.all([
      readJson(await fetch(`/api/knowledge/settings?avatar_id=${encodeURIComponent(avatarId)}`)),
      readJson(await fetch('/api/knowledge/status'))
    ])
    if (generation !== loadGeneration) return
    applySettingsSnapshot(settingsData)
    configured.value = Boolean(statusData.configured)
    ready.value = Boolean(statusData.ready)
    embeddingModel.value = statusData.embedding_model || settingsData.embedding_model || ''
    statusError.value = statusData.error || ''
    if (!configured.value) {
      datasets.value = []
      return
    }
    const datasetData = await readJson(await fetch('/api/knowledge/datasets'))
    if (generation !== loadGeneration) return
    datasets.value = datasetData.datasets || []
    datasetsLoaded.value = true
    await Promise.all(draft.datasetIds.map(id => loadDocuments(id, 1, generation)))
  } catch (error) {
    if (generation === loadGeneration) loadError.value = error.message
  } finally {
    if (generation === loadGeneration) loading.value = false
  }
}

async function save() {
  const generation = loadGeneration
  const avatarId = props.avatarId
  saveError.value = ''
  saveNotice.value = ''
  if (draft.enabled && scopeError.value) {
    saveError.value = scopeError.value
    return
  }
  saving.value = true
  try {
    const data = await readJson(await fetch('/api/knowledge/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        avatar_id: avatarId,
        enabled: draft.enabled,
        dataset_ids: draft.datasetIds,
        document_ids: draft.documentScope === 'selected' ? draft.documentIds : [],
        strict_grounding: draft.strictGrounding,
        refusal_message: draft.refusalMessage.trim() || DEFAULT_REFUSAL_MESSAGE
      })
    }))
    if (generation !== loadGeneration) return
    applySettingsSnapshot(data)
    saveNotice.value = '已儲存，從下一輪對話生效。'
  } catch (error) {
    if (generation === loadGeneration) saveError.value = error.message
  } finally {
    if (generation === loadGeneration) saving.value = false
  }
}

async function runTest() {
  const current = ++testGeneration
  testing.value = true
  testError.value = ''
  testResult.value = null
  try {
    const result = await readJson(await fetch('/api/knowledge/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question: testQuestion.value.trim(),
        dataset_ids: draft.datasetIds,
        document_ids: draft.documentScope === 'selected' ? draft.documentIds : []
      })
    }))
    if (current === testGeneration) {
      testResult.value = result
      ready.value = true
      statusError.value = ''
    }
  } catch (error) {
    if (current === testGeneration) testError.value = error.message
  } finally {
    if (current === testGeneration) testing.value = false
  }
}

watch(() => [props.active, props.avatarId], load, { immediate: true })
watch(() => draft.datasetIds.join(','), () => {
  if (configured.value) {
    for (const id of draft.datasetIds) {
      if (!documentLists.value[id]) loadDocuments(id)
    }
  }
})
watch(
  () => [props.avatarId, JSON.stringify(scopeDraft.value), testQuestion.value],
  () => {
    ++testGeneration
    testing.value = false
    testResult.value = null
    testError.value = ''
  }
)
onUnmounted(() => {
  ++loadGeneration
  ++testGeneration
})
</script>

<style scoped>
.rag-card {
  padding: 24px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  background: var(--bg-surface);
  color: var(--text-primary);
}
.rag-editor { min-width: 0; }
.rag-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  flex-wrap: wrap;
}
.rag-heading-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.rag-heading h2 {
  margin: 0;
  font-size: 19px;
  font-weight: 700;
}
.rag-heading h2 i {
  color: var(--brand-light);
  margin-right: 8px;
}
.rag-heading p {
  margin: 8px 0 0;
  color: var(--text-secondary);
  font-size: 13px;
  line-height: 1.55;
}
.rag-workbench-btn {
  background: var(--brand-surface);
  border-color: var(--brand);
  color: var(--brand-ink);
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rag-workbench-btn:hover:not(:disabled) { background: var(--bg-hover); }
.rag-editor h4 { font-size: 14px; margin: 16px 0; }
.rag-editor h5 { font-size: 13px; margin: 12px 0; }
.rag-hint { font-size: 13px; line-height: 1.6; color: var(--text-secondary); margin: 10px 0; }
.rag-toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 0;
  margin-top: 12px;
  border-block: 1px solid var(--border-subtle);
}
.rag-strict-box {
  padding: 14px 0;
  border-bottom: 1px solid var(--border-subtle);
}
.rag-strict-box .rag-hint { margin: 8px 0 10px; }
.rag-field-label {
  display: block;
  margin-bottom: 7px;
  font-size: 13px;
  font-weight: 700;
}
.rag-columns {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr);
  gap: 28px;
}
.rag-editor label { font-size: 13px; }
.rag-check, .rag-item {
  display: flex;
  gap: 10px;
  align-items: center;
  cursor: pointer;
}
.rag-check {
  margin: 10px 0;
  font-size: 14px;
  font-weight: 700;
  color: var(--text-primary);
}
.rag-item-wrap { display: grid; gap: 6px; }
.rag-item {
  padding: 12px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  margin: 0;
}
.rag-inline-chip { margin-left: 6px; font-size: 11px; padding: 1px 8px; }
.rag-doc-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin: 12px 0 8px;
}
.rag-doc-header h5 { margin: 0; }
.rag-item span { display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; }
.rag-editor input[type=checkbox],
.rag-editor input[type=radio] {
  width: 17px;
  height: 17px;
  flex: none;
  accent-color: var(--brand);
}
.rag-list {
  display: grid;
  gap: 8px;
  max-height: 310px;
  overflow: auto;
  padding: 3px;
}
.rag-editor small { font-size: 12px; color: var(--text-secondary); font-weight: 400; }
.rag-alert {
  margin: 10px 0;
  padding: 10px 12px;
  border: 1px solid var(--warn-border);
  border-left: 4px solid var(--warn-bar);
  background: var(--warn-surface);
  border-radius: var(--radius-sm);
  overflow-wrap: anywhere;
  font-size: 13px;
  color: var(--text);
}
.rag-reindex-alert {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.rag-alert[role=alert] {
  border-color: var(--danger-border);
  border-left-color: var(--danger);
  background: var(--danger-surface);
}
.rag-connected { margin: 8px 0 0; }
.rag-editor code { color: inherit; overflow-wrap: anywhere; }
.rag-actions {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}
.rag-notice { color: var(--success); font-size: 13px; margin-top: 10px; }
.rag-test {
  border-top: 1px solid var(--border-subtle);
  margin-top: 20px;
  padding-top: 8px;
}
.rag-editor textarea {
  display: block;
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  color: var(--text-primary);
  background: var(--bg-input);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  font: inherit;
  resize: vertical;
}
.rag-editor button {
  min-height: 38px;
  font-size: 13px;
  font-weight: 600;
  padding: 8px 14px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface-elevated);
  color: var(--text-primary);
  border-radius: var(--radius-sm);
  cursor: pointer;
}
.rag-editor button.rag-primary {
  border-color: var(--brand-light);
  background: var(--brand-light);
  color: #111827;
  font-weight: 700;
}
.rag-editor button:disabled { opacity: 0.5; cursor: not-allowed; }
.rag-editor :focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.rag-result-summary { margin: 14px 0 8px; font-weight: 700; font-size: 13px; }
.rag-results { display: grid; gap: 10px; padding-left: 18px; }
.rag-results li {
  padding: 12px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-raised);
  overflow-wrap: anywhere;
}
.rag-result-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.rag-score-badge {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  border-radius: 999px;
  padding: 1px 8px;
}
.rag-results p { white-space: pre-wrap; margin: 0; font-size: 13px; color: var(--text-secondary); }
@media (max-width: 900px) { .rag-columns { grid-template-columns: 1fr; gap: 12px; } }
@media (max-width: 540px) {
  .rag-card { padding: 16px; }
  .rag-toggle-row { align-items: flex-start; flex-direction: column; }
}
</style>
