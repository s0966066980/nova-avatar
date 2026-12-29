<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section class="rag-studio rag-editor" aria-label="數位人知識庫檢索設定">
    <div class="rag-studio-shell">
      <header class="rag-topbar">
        <div class="rag-topbar-title">
          <div class="rag-title-row">
            <span class="rag-step-pill">STEP 01</span>
            <h2><i class="bi bi-journal-text" aria-hidden="true"></i> 知識庫檢索</h2>
            <span class="rag-scope-pill">{{ ragScopeLabel(scopeDraft) }}</span>
            <span v-if="ready" class="status-chip is-ok" role="status">
              <span class="status-dot" aria-hidden="true"></span>
              知識庫已就緒<template v-if="embeddingModel"> · {{ embeddingModel }}</template>
            </span>
          </div>
          <p class="rag-subtitle">
            設定數位人「<strong>{{ avatarId || '尚未選擇' }}</strong>」回答時可參考的知識庫、文本範圍與嚴格拒答策略。
          </p>
        </div>
        <div class="rag-topbar-actions">
          <span class="status-chip" :class="statusChipClass" role="status" aria-atomic="true">
            <span class="status-dot" aria-hidden="true"></span>
            {{ statusChipText }}
          </span>
          <button type="button" :disabled="loading || disabled || !avatarId" :aria-busy="loading" @click="load">
            <i class="bi bi-arrow-clockwise" aria-hidden="true"></i>
            {{ loading ? '狀態檢查中…' : '重新整理知識庫' }}
          </button>
          <button
            type="button"
            class="rag-primary"
            :disabled="!avatarId || saving || disabled || !dirty"
            :aria-busy="saving"
            @click="save"
          >
            <i class="bi bi-check2" aria-hidden="true"></i>
            {{ saving ? '儲存中…' : '儲存檢索設定' }}
          </button>
        </div>
      </header>

      <div class="rag-guidance-banner" role="note">
        <i class="bi bi-compass" aria-hidden="true"></i>
        <span>
          操作指引：此區專責目前數位人「{{ avatarId || '尚未選擇' }}」的檢索策略與範圍；新增知識庫、上傳文件、編輯筆記與管理嵌入模型請切換至「<strong>知識庫工作台</strong>」分頁操作，變更後會自動同步。
        </span>
      </div>

      <p v-if="loadError" class="rag-alert rag-status-strip" role="alert">{{ loadError }}</p>
      <p v-else-if="!loading && !configured" class="rag-alert rag-status-strip" role="alert">
        {{ statusError || '尚未設定知識庫嵌入服務。' }}
      </p>
      <p v-else-if="!loading && !ready && statusError" class="rag-alert rag-status-strip" role="alert">
        {{ statusError }}
      </p>
      <p v-else-if="!loading && configured && !ready" class="rag-hint rag-status-strip" role="status">
        嵌入服務按需待命，將於首次查詢、測試檢索或開啟工作台時自動啟動<template v-if="embeddingModel">（模型：{{ embeddingModel }}）</template>。
      </p>

      <p v-if="saveNotice" class="rag-notice rag-status-strip" role="status" aria-atomic="true">
        <i class="bi bi-check-circle-fill" aria-hidden="true"></i>
        {{ saveNotice }}
      </p>
      <p v-if="saveError" class="rag-alert rag-status-strip" role="alert">{{ saveError }}</p>

      <div class="rag-studio-columns">
        <!-- 左欄：啟用開關與嚴格拒答策略 -->
        <div class="rag-subcard rag-policy-card">
          <div class="rag-subcard-head">
            <h3><i class="bi bi-shield-check" aria-hidden="true"></i> 開關與拒答策略</h3>
            <span class="rag-mini-hint">下一輪對話生效</span>
          </div>

          <div class="rag-col-scroll">
            <label class="rag-switch-card">
              <input
                type="checkbox"
                :checked="draft.enabled"
                :disabled="!avatarId || saving || disabled"
                @change="draft.enabled = $event.target.checked"
              >
              <span>
                <strong>為「{{ avatarId || '尚未選擇' }}」啟用知識庫檢索</strong>
                <small>開啟後，對話將依所選知識範圍補充依據片段。</small>
              </span>
            </label>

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
                rows="3"
                maxlength="300"
                :disabled="!avatarId || saving || disabled"
                :placeholder="DEFAULT_REFUSAL_MESSAGE"
              ></textarea>
            </div>
          </div>
        </div>

        <!-- 中欄：知識範圍挑選（1. 知識庫 + 2. 指定文本） -->
        <div class="rag-subcard rag-scope-card">
          <div class="rag-subcard-head">
            <h3><i class="bi bi-diagram-3" aria-hidden="true"></i> 知識範圍挑選</h3>
            <span class="rag-mini-hint">至多 8 庫 · 200 份文本</span>
          </div>

          <div class="rag-col-scroll">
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
                      <span>此知識庫嵌入模型（{{ dataset.embedding_model || '舊模型' }}）與目前設定不符，需重建索引後才能檢索；請於下方「知識庫工作台」執行重建。</span>
                    </div>
                  </div>
                </div>
                <p v-if="!loading && configured && datasetsLoaded && !datasets.length" class="rag-hint">
                  目前沒有知識庫，請直接於下方「知識庫工作台」建立並上傳文件。
                </p>
                <div v-for="id in missingDatasets" :key="id" class="rag-alert">
                  已選知識庫暫時無法讀取：<code>{{ id }}</code>
                  <button type="button" :disabled="saving || disabled" @click="chooseDataset(id, false)">移除選擇</button>
                </div>
                <p class="rag-hint">移除知識庫會清除指定文件選擇，請重新勾選所需文本。</p>
              </section>

              <section aria-label="選擇文本">
                <h4>2. 設定文本範圍</h4>
                <div class="rag-scope-radios">
                  <label class="rag-radio-pill">
                    <input
                      type="radio"
                      :name="`rag-scope-${avatarId || 'default'}`"
                      value="all"
                      :checked="draft.documentScope === 'all'"
                      :disabled="!avatarId || saving || disabled"
                      @change="setDocumentScope('all')"
                    >
                    <span>使用所選知識庫的全部文件</span>
                  </label>
                  <label class="rag-radio-pill">
                    <input
                      type="radio"
                      :name="`rag-scope-${avatarId || 'default'}`"
                      value="selected"
                      :checked="draft.documentScope === 'selected'"
                      :disabled="!avatarId || saving || disabled"
                      @change="setDocumentScope('selected')"
                    >
                    <span>只使用指定文本（最多 200 份）</span>
                  </label>
                </div>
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
          </div>
        </div>

        <!-- 右欄：3. 範圍草稿即時試測 -->
        <section class="rag-subcard rag-test-card" aria-label="測試檢索範圍">
          <div class="rag-subcard-head">
            <h3><i class="bi bi-search" aria-hidden="true"></i> 3. 測試檢索範圍</h3>
            <span class="rag-mini-hint">預覽草稿命中</span>
          </div>

          <p class="rag-hint">使用目前草稿選擇只顯示檢索片段；儲存後正式對話生效。</p>
          <label class="rag-field-label" for="rag-test-question">測試問題</label>
          <textarea
            id="rag-test-question"
            v-model="testQuestion"
            rows="3"
            maxlength="2000"
            placeholder="輸入這些文本應該能回答的問題"
          ></textarea>
          <div class="rag-test-actions">
            <button
              type="button"
              class="rag-primary"
              :disabled="disabled || testing || !configured || Boolean(statusError) || Boolean(scopeError) || !testQuestion.trim()"
              :aria-busy="testing"
              @click="runTest"
            >
              <i class="bi bi-play-fill" aria-hidden="true"></i>
              {{ testing ? '檢索中…' : '測試目前草稿' }}
            </button>
          </div>
          <p v-if="testError" class="rag-alert rag-status-strip" role="alert">{{ testError }}</p>

          <div class="rag-col-scroll">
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
            <div v-else class="rag-test-placeholder">
              <i class="bi bi-chat-square-text" aria-hidden="true"></i>
              <span>輸入問題並執行試測後，命中的片段與相似度分數將顯示於此欄。</span>
            </div>
          </div>
        </section>
      </div>
    </div>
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

defineExpose({
  load
})
</script>

<style scoped>
.rag-studio {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-raised);
  box-shadow: var(--shadow-1);
  min-width: 0;
  color: var(--text-primary);
}
.rag-studio-shell {
  position: absolute;
  inset: 0;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
}
.rag-topbar {
  flex: none;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px 18px;
  flex-wrap: wrap;
  padding: 12px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-1);
}
.rag-topbar-title {
  display: grid;
  gap: 4px;
  min-width: 0;
  flex: 1 1 20rem;
}
.rag-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rag-step-pill {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  color: var(--brand-ink);
}
.rag-scope-pill {
  font-size: 12px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  color: var(--text-2);
}
.rag-topbar h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.rag-topbar h2 i {
  color: var(--brand-light);
}
.rag-subtitle {
  margin: 0;
  color: var(--text-secondary);
  font-size: 12.5px;
  line-height: 1.45;
}
.rag-topbar-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.rag-guidance-banner {
  flex: none;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-strong);
  border-left: 4px solid var(--brand);
  background: var(--brand-surface);
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.45;
}
.rag-guidance-banner > i {
  color: var(--brand-ink);
  font-size: 15px;
  flex: none;
}
.rag-status-strip {
  flex: none;
  margin: 0;
}
.rag-studio-columns {
  flex: 1 1 0;
  min-height: 0;
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(225px, 0.85fr) minmax(0, 1.45fr) minmax(240px, 0.9fr);
  gap: 12px;
  align-items: stretch;
}
.rag-subcard {
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  box-shadow: var(--shadow-1);
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.rag-col-scroll {
  flex: 1 1 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-right: 2px;
}
.rag-subcard-head {
  flex: none;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border-subtle);
}
.rag-subcard-head h3 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.rag-subcard-head h3 i {
  color: var(--brand);
}
.rag-mini-hint {
  font-size: 11.5px;
  color: var(--text-3);
}
.rag-switch-card {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--bg-raised);
  cursor: pointer;
}
.rag-switch-card span {
  display: grid;
  gap: 3px;
}
.rag-switch-card strong {
  font-size: 13.5px;
  color: var(--text-primary);
}
.rag-editor h4 { font-size: 13.5px; margin: 0 0 8px; display: flex; align-items: center; gap: 6px; }
.rag-editor h4 i { color: var(--brand); }
.rag-editor h5 { font-size: 12.5px; margin: 0; }
.rag-hint { font-size: 12.5px; line-height: 1.5; color: var(--text-secondary); margin: 2px 0; }
.rag-strict-box {
  display: grid;
  gap: 6px;
}
.rag-field-label {
  display: block;
  margin-top: 2px;
  font-size: 12.5px;
  font-weight: 700;
}
.rag-columns {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
  gap: 14px;
  align-items: start;
}
.rag-editor label { font-size: 13px; }
.rag-check, .rag-item {
  display: flex;
  gap: 10px;
  align-items: center;
  cursor: pointer;
}
.rag-check {
  margin: 2px 0;
  font-size: 13.5px;
  font-weight: 700;
  color: var(--text-primary);
}
.rag-scope-radios {
  display: grid;
  gap: 6px;
  margin-bottom: 6px;
}
.rag-radio-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--bg-raised);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.rag-item-wrap { display: grid; gap: 6px; }
.rag-item {
  padding: 9px 11px;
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
  margin: 8px 0 4px;
}
.rag-item span { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
.rag-editor input[type=checkbox],
.rag-editor input[type=radio] {
  width: 17px;
  height: 17px;
  flex: none;
  accent-color: var(--brand);
}
.rag-list {
  display: grid;
  gap: 7px;
  padding: 2px;
}
.rag-editor small { font-size: 11.5px; color: var(--text-secondary); font-weight: 400; }
.rag-alert {
  margin: 4px 0;
  padding: 9px 11px;
  border: 1px solid var(--warn-border);
  border-left: 4px solid var(--warn-bar);
  background: var(--warn-surface);
  border-radius: var(--radius-sm);
  overflow-wrap: anywhere;
  font-size: 12.5px;
  color: var(--text);
}
.rag-reindex-alert {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.rag-alert[role=alert] {
  border-color: var(--danger-border);
  border-left-color: var(--danger);
  background: var(--danger-surface);
}
.rag-editor code { color: inherit; overflow-wrap: anywhere; }
.rag-notice {
  color: var(--ok);
  font-size: 12.5px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.rag-test-actions {
  flex: none;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.rag-test-placeholder {
  min-height: 96px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 14px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--bg-raised);
  color: var(--text-3);
  font-size: 12px;
  text-align: center;
}
.rag-test-placeholder i { font-size: 18px; color: var(--brand); }
.rag-editor textarea {
  display: block;
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  color: var(--text-primary);
  background: var(--bg-input);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  font: inherit;
  font-size: 12.5px;
  resize: vertical;
  flex: none;
}
.rag-editor button {
  min-height: 34px;
  font-size: 12.5px;
  font-weight: 600;
  padding: 6px 12px;
  border: 1px solid var(--border-default);
  background: var(--bg-surface-elevated);
  color: var(--text-primary);
  border-radius: var(--radius-sm);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  cursor: pointer;
}
.rag-editor button.rag-primary {
  border-color: var(--brand);
  background: var(--brand);
  color: var(--on-brand);
  font-weight: 700;
}
.rag-editor button:disabled { opacity: 0.5; cursor: not-allowed; }
.rag-editor :focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.rag-result-summary { margin: 0 0 8px; font-weight: 700; font-size: 12.5px; }
.rag-results { display: grid; gap: 8px; padding-left: 18px; margin: 0; }
.rag-results li {
  padding: 9px 11px;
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
  margin-bottom: 4px;
}
.rag-score-badge {
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--brand-ink);
  background: var(--brand-surface);
  border: 1px solid var(--brand);
  border-radius: 999px;
  padding: 1px 7px;
}
.rag-results p { white-space: pre-wrap; margin: 0; font-size: 12px; color: var(--text-secondary); }
@media (min-width: 1280px) and (min-height: 640px) {
  .rag-studio {
    aspect-ratio: auto;
    flex: 1 1 0;
    height: 100%;
    min-height: 0;
  }
}
@media (max-height: 820px) {
  .rag-topbar { padding: 8px 14px; }
  .rag-guidance-banner { padding: 6px 12px; }
}
@media (max-width: 959px) {
  .rag-studio {
    aspect-ratio: auto;
    overflow: visible;
  }
  .rag-studio-shell {
    position: static;
    inset: auto;
  }
  .rag-studio-columns,
  .rag-columns {
    grid-template-columns: 1fr;
  }
  .rag-subcard,
  .rag-col-scroll {
    flex: none;
    overflow: visible;
  }
}
@media (max-width: 540px) {
  .rag-topbar,
  .rag-subcard { padding: 14px; }
}
</style>
