<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section v-show="enabled" ref="root" class="conversation-composer" :class="{ 'stage-composer': stage, 'stage-zero-text': stage, 'composer-preview': preview }"
    :style="stage ? placement : {}" @dragover.prevent @drop.prevent="drop" @paste="paste"
    @focusin="edit(true)" @focusout="focusOut">
    <label class="composer-label" :for="inputId">{{ tr('問題與附件', 'Question and attachments') }}</label>
    <div class="composer-body">
    <textarea :id="inputId" v-model="text" rows="2" :placeholder="placeholder"
      :disabled="preview || !connected || sending" @input="touch" @keydown="keydown"></textarea>
    <div v-if="draft.length" class="composer-files" :aria-label="tr('未送出附件', 'Unsent attachments')">
      <div v-for="(item, index) in draft" :key="item.key" class="composer-file">
        <img v-if="item.preview" :src="item.preview" :alt="item.file.name">
        <span>{{ item.file.name }} · {{ (item.file.size / 1e6).toFixed(1) }} MB</span>
        <button type="button" :disabled="sending" @click="removeDraft(index)" :aria-label="tr('移除', 'Remove') + ' ' + item.file.name">×</button>
      </div>
    </div>
    <details v-if="files.length" class="composer-references">
      <summary>{{ tr('本輪參考附件', 'Attachments for this question') }} · {{ selected.length }}/4 · {{ (bytes / 1e6).toFixed(1) }}/200 MB</summary>
      <div class="composer-reference-list">
        <div v-for="file in files" :key="file.id" class="composer-file">
          <label><input type="checkbox" :checked="selected.some(item => item.id === file.id)"
            :disabled="sending || !connected" @change="toggle(file, $event.target.checked)"> {{ file.name }}</label>
          <input v-if="file.kind === 'pdf' && selected.some(item => item.id === file.id)" class="composer-pages"
            :aria-label="tr('頁碼', 'Pages') + ': ' + file.name" :placeholder="`1-${file.pages}`"
            :value="selected.find(item => item.id === file.id)?.pages" :disabled="sending || !connected"
            @change="pages(file.id, $event.target.value)">
          <button type="button" :disabled="sending || !connected" @click="removeFile(file.id)" :aria-label="tr('刪除附件', 'Delete attachment') + ': ' + file.name">×</button>
        </div>
      </div>
    </details>

    <p class="composer-help" v-if="connected && !ready">{{ tr('附件分析尚未就緒：請載入相容的本機視覺模型。仍可文字對話。', 'Attachments unavailable: load a compatible local vision model. Text chat is available.') }}</p>
    <p class="composer-help" v-else-if="ready || preview">{{ tr('每輪最多 4 個、單檔 20 MB；每場最多 20 個／200 MB。PDF 每輪最多 40 頁，可選頁碼。', 'Up to 4 files per question, 20 MB each; 20 files / 200 MB per session. Up to 40 PDF pages per question; choose a page range.') }}</p>
    <p v-if="!connected && !preview" class="composer-help">{{ tr('連線後可使用文字與附件。', 'Connect to use text and attachments.') }}</p>
    <p v-if="status" class="composer-status" role="status" aria-live="polite">{{ status }}</p>
    <p v-if="lastSources.length" class="composer-help">{{ tr('分析來源：', 'Analyzed sources: ') }}{{ lastSources.join(' · ') }}</p>
    <div v-if="error" class="composer-error-recovery">
      <p class="composer-error" role="alert">{{ error }}</p>
      <div class="composer-error-actions">
        <button v-if="ready && connected && !sending" type="button" :aria-label="tr('重新選取檔案', 'Choose another file')" @click="error = ''; openPicker()">
          <svg v-if="stage" class="composer-sf" width="15" height="15" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36L21 8"/><path d="M21 3v5h-5"/></svg>
          <span :class="{ 'composer-sr-only': stage }">{{ tr('重新選取檔案', 'Choose another file') }}</span>
        </button>
        <button type="button" :aria-label="tr('關閉提示', 'Dismiss')" @click="error = ''">
          <svg v-if="stage" class="composer-sf" width="15" height="15" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg>
          <span :class="{ 'composer-sr-only': stage }">{{ tr('關閉提示', 'Dismiss') }}</span>
        </button>
      </div>
    </div>
    </div>
    <div class="composer-actions">
      <input ref="picker" type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" multiple hidden @change="pick" @cancel="edit(false)">
      <button type="button" :class="{ 'composer-icon-btn': stage }" :aria-label="tr('附加 PDF／圖片', 'Attach PDF / image')" :disabled="preview || !connected || !ready || sending" @click="openPicker">
        <svg v-if="stage" class="composer-sf" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
        <span :class="{ 'composer-sr-only': stage }">{{ tr('附加 PDF／圖片', 'Attach PDF / image') }}</span>
      </button>
      <button v-if="sending || active" type="button" :class="{ 'composer-icon-btn': stage }" :aria-label="tr('取消', 'Cancel')" @click="cancel">
        <svg v-if="stage" class="composer-sf-fill" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="3"/></svg>
        <span :class="{ 'composer-sr-only': stage }">{{ tr('取消', 'Cancel') }}</span>
      </button>
      <button type="button" class="composer-send" :class="{ 'composer-icon-btn': stage }" :aria-label="tr('送出', 'Send')" :disabled="!connected || sending || (!text.trim() && !draft.length && !selected.length)" @click="send">
        <svg v-if="stage" class="composer-sf" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
        <span :class="{ 'composer-sr-only': stage }">{{ tr('送出', 'Send') }}</span>
      </button>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { attachmentRequest, composerDefaults, composerGeometry, composerPlacement, shouldSend, validateDraft } from '../conversationAttachments.js'

const props = defineProps({ sessionId: { type: Number, default: 0 }, clientId: { type: String, default: '' }, connected: Boolean,
  locale: { type: String, default: 'zh-TW' }, stage: Boolean, preview: Boolean, enabled: { type: Boolean, default: true },
  settings: { type: Object, default: () => ({ ...composerDefaults }) }, modelValue: { type: String, default: '' } })
const emit = defineEmits(['update:modelValue', 'accepted', 'editing', 'layout'])
const text = ref(props.modelValue), root = ref(null), picker = ref(null), draft = ref([])
const files = ref([]), selected = ref([]), bytes = ref(0), ready = ref(false), sending = ref(false)
const status = ref(''), error = ref(''), active = ref(false), placement = ref({})
const lastSources = ref([])
let acceptedSources = []
const safeUuid = () => globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`
const inputId = `composer-${safeUuid()}`
let request = null, requestId = null, ownedTurnId = null, conversationBusy = false
let epoch = 0, operation = 0, retry = null, timer = null, poll = null, observer = null, lastTouch = 0
let selectionRevision = 0, preserveSelection = false, selectionWrites = Promise.resolve()
const selectionPending = new Set()
let editing = false
const COMPOSER_UI_TEXT = {
  'ja-JP': {
    '問題與附件': '質問と添付ファイル',
    '未送出附件': '未送信の添付ファイル',
    '移除': '削除',
    '本輪參考附件': 'この質問の添付ファイル',
    '頁碼': 'ページ',
    '刪除附件': '添付ファイルを削除',
    '附件分析尚未就緒：請載入相容的本機視覺模型。仍可文字對話。': '添付解析の準備ができていません：対応するローカル視覚モデルを読み込んでください。テキスト会話は利用できます。',
    '每輪最多 4 個、單檔 20 MB；每場最多 20 個／200 MB。PDF 每輪最多 40 頁，可選頁碼。': '1回につき最大4件・各20 MB、セッション合計20件／200 MBまで。PDFは1回最大40ページ（範囲指定可）。',
    '連線後可使用文字與附件。': '接続後にテキストと添付ファイルを利用できます。',
    '分析來源：': '解析ソース：',
    '重新選取檔案': '別のファイルを選択',
    '關閉提示': '閉じる',
    '附加 PDF／圖片': 'PDF／画像を添付',
    '取消': 'キャンセル',
    '送出': '送信'
  },
  'ko-KR': {
    '問題與附件': '질문 및 첨부 파일',
    '未送出附件': '전송 전 첨부 파일',
    '移除': '제거',
    '本輪參考附件': '이번 질문 첨부 파일',
    '頁碼': '페이지',
    '刪除附件': '첨부 파일 삭제',
    '附件分析尚未就緒：請載入相容的本機視覺模型。仍可文字對話。': '첨부 분석이 준비되지 않았습니다: 호환되는 로컬 비전 모델을 불러오세요. 텍스트 대화는 가능합니다.',
    '每輪最多 4 個、單檔 20 MB；每場最多 20 個／200 MB。PDF 每輪最多 40 頁，可選頁碼。': '질문당 최대 4개·파일당 20 MB, 세션당 최대 20개 / 200 MB. PDF는 질문당 최대 40페이지(범위 지정 가능).',
    '連線後可使用文字與附件。': '연결 후 텍스트와 첨부 파일을 사용할 수 있습니다.',
    '分析來源：': '분석 출처: ',
    '重新選取檔案': '다른 파일 선택',
    '關閉提示': '닫기',
    '附加 PDF／圖片': 'PDF / 이미지 첨부',
    '取消': '취소',
    '送出': '전송'
  }
}
const DEFAULT_PLACEHOLDERS = {
  'ja-JP': '質問を入力するか、PDF／画像を添付してください',
  'ko-KR': '질문을 입력하거나 PDF/이미지를 첨부하세요'
}
const tr = (zh, en) => props.locale === 'en-US' ? en : (COMPOSER_UI_TEXT[props.locale]?.[zh] ?? zh)
const placeholder = computed(() => {
  if (props.locale === 'en-US') return props.settings.composer_placeholder_en
  if (props.locale === 'zh-TW') return props.settings.composer_placeholder_zh
  return DEFAULT_PLACEHOLDERS[props.locale] || props.settings.composer_placeholder_zh
})
const path = () => `/api/conversations/${props.sessionId}`
const headers = (extra = {}) => props.clientId ? { ...extra, 'X-Client-Id': props.clientId } : extra
const json = (body) => ({ method: 'POST', headers: headers({ 'Content-Type': 'application/json' }), body: JSON.stringify(body) })
const messages = {
  reference_limit: {
    'zh-TW': '每輪最多四個附件（包含已選附件）。',
    'en-US': 'Choose at most four attachments, including existing files.',
    'ja-JP': '1回の質問につき添付ファイルは最大4件（選択済みを含む）です。',
    'ko-KR': '질문당 최대 4개의 첨부 파일(기존 선택 포함)만 선택할 수 있습니다.'
  },
  file_size: {
    'zh-TW': '單檔須為 1 byte–20 MB。',
    'en-US': 'Each file must be between 1 byte and 20 MB.',
    'ja-JP': '1ファイルあたり 1 byte 〜 20 MB にしてください。',
    'ko-KR': '파일 크기는 1 byte ~ 20 MB여야 합니다.'
  },
  unsupported_file: {
    'zh-TW': '支援 PDF、JPG、PNG、WebP。',
    'en-US': 'Supported formats: PDF, JPG, PNG, WebP.',
    'ja-JP': '対応形式：PDF、JPG、PNG、WebP。',
    'ko-KR': '지원 형식: PDF, JPG, PNG, WebP.'
  },
  invalid_file: {
    'zh-TW': '檔案無法讀取，請更換檔案。',
    'en-US': 'Unable to read this file. Choose another file.',
    'ja-JP': 'このファイルを読み込めません。別のファイルを選択してください。',
    'ko-KR': '이 파일을 읽을 수 없습니다. 다른 파일을 선택하세요.'
  },
  encrypted_pdf: {
    'zh-TW': '請先解密 PDF 再上傳。',
    'en-US': 'Decrypt the PDF before uploading.',
    'ja-JP': 'PDF の暗号化を解除してからアップロードしてください。',
    'ko-KR': 'PDF 암호를 해제한 후 업로드하세요.'
  },
  session_quota: {
    'zh-TW': '本場已達 20 個附件或 200 MB，請先刪除舊檔。',
    'en-US': 'Session limit reached (20 files / 200 MB). Delete an earlier file.',
    'ja-JP': 'セッションの添付上限（20件 / 200 MB）に達しました。古いファイルを削除してください。',
    'ko-KR': '세션 첨부 한도(20개 / 200 MB)에 도달했습니다. 이전 파일을 먼저 삭제하세요.'
  },
  invalid_pages: {
    'zh-TW': '頁碼無效，請使用例如 1-3,5。',
    'en-US': 'Invalid pages. Use a range such as 1-3,5.',
    'ja-JP': 'ページ範囲が無効です。1-3,5 のように指定してください。',
    'ko-KR': '페이지 범위가 올바르지 않습니다. 예: 1-3,5'
  },
  page_limit: {
    'zh-TW': '每輪最多 40 頁，請選擇較小的頁碼範圍。',
    'en-US': 'Choose a smaller range (up to 40 pages per question).',
    'ja-JP': '1回の質問につき最大40ページです。より狭い範囲を選択してください。',
    'ko-KR': '질문당 최대 40페이지입니다. 더 작은 범위를 선택하세요.'
  },
  pixel_limit: {
    'zh-TW': '圖片超過 2400 萬像素，請先縮小。',
    'en-US': 'Resize the image to at most 24 megapixels.',
    'ja-JP': '画像が2400万画素を超えています。サイズを小さくしてください。',
    'ko-KR': '이미지가 2400만 화소를 초과합니다. 크기를 줄여 주세요.'
  },
  missing_attachment: {
    'zh-TW': '附件已移除或場次已變更，請重新上傳。',
    'en-US': 'Attachment removed or session changed. Upload it again.',
    'ja-JP': '添付ファイルが削除されたかセッションが変更されました。再度アップロードしてください。',
    'ko-KR': '첨부 파일이 제거되었거나 세션이 변경되었습니다. 다시 업로드하세요.'
  },
  session_reset: {
    'zh-TW': '對話已清空，請重新選取附件。',
    'en-US': 'Conversation cleared. Select your files again.',
    'ja-JP': '会話がリセットされました。ファイルを再度選択してください。',
    'ko-KR': '대화가 초기화되었습니다. 파일을 다시 선택하세요.'
  },
  composer_disabled: {
    'zh-TW': '舞台文字與附件輸入已關閉。',
    'en-US': 'Stage text and attachment input is disabled.',
    'ja-JP': 'ステージのテキストおよび添付入力は無効です。',
    'ko-KR': '스테이지 텍스트 및 첨부 입력이 비활성화되었습니다.'
  },
  vision_unavailable: {
    'zh-TW': '本機視覺分析尚未就緒，請稍後重試。',
    'en-US': 'Local vision is not ready. Try again later.',
    'ja-JP': 'ローカル画像解析の準備ができていません。しばらくしてから再試行してください。',
    'ko-KR': '로컬 비전 분석이 아직 준비되지 않았습니다. 잠시 후 다시 시도하세요.'
  },
  analysis_capacity: {
    'zh-TW': '分析內容超過模型容量，請縮小頁碼範圍。',
    'en-US': 'Analysis exceeds model capacity. Choose fewer pages.',
    'ja-JP': '解析内容がモデル容量を超えました。ページ範囲を絞ってください。',
    'ko-KR': '분석 내용이 모델 용량을 초과했습니다. 페이지 범위를 줄여 주세요.'
  },
  analysis_unreadable: {
    'zh-TW': '未能取得可靠的頁面分析，請指定較小頁碼範圍或重試。',
    'en-US': 'Unable to read the page reliably. Choose a smaller page range or retry.',
    'ja-JP': 'ページを正しく解析できませんでした。ページ数を減らすか再試行してください。',
    'ko-KR': '페이지를 안정적으로 읽지 못했습니다. 페이지 범위를 줄이거나 다시 시도하세요.'
  },
  context_capacity: {
    'zh-TW': '對話內容超過模型容量，請減少參考頁面、縮短問題或清空對話。',
    'en-US': 'Context is full. Select fewer pages, shorten the question or clear the conversation.',
    'ja-JP': '会話コンテキストが上限に達しました。ページ数を減らすか質問を短くするか会話をリセットしてください。',
    'ko-KR': '대화 컨텍스트가 가득 찼습니다. 페이지를 줄이거나 질문을 짧게 하거나 대화를 초기화하세요.'
  },
  llm_rate_limit: {
    'zh-TW': '雲端 LLM 免費額度或請求頻率已達上限（429），請稍候再試。',
    'en-US': 'Cloud LLM rate limit or free-tier quota reached (429). Please retry shortly.',
    'ja-JP': 'クラウド LLM のリクエスト上限または無料枠（429）に達しました。しばらくしてから再試行してください。',
    'ko-KR': '클라우드 LLM 요청 한도 또는 무료 할당량(429)에 도달했습니다. 잠시 후 다시 시도하세요.'
  },
  llm_auth_error: {
    'zh-TW': '雲端 LLM API 金鑰無效或未就緒（401/403），請聯絡管理員檢查 config/llm.env。',
    'en-US': 'Cloud LLM authentication failed (401/403). Check server config/llm.env.',
    'ja-JP': 'クラウド LLM の認証に失敗しました（401/403）。管理者に config/llm.env の確認を依頼してください。',
    'ko-KR': '클라우드 LLM 인증에 실패했습니다(401/403). 관리자에게 config/llm.env 확인을 요청하세요.'
  },
  llm_model_not_found: {
    'zh-TW': '找不到指定的雲端 LLM 模型（404），請聯絡管理員檢查模型設定。',
    'en-US': 'Cloud LLM model or endpoint not found (404). Check model settings.',
    'ja-JP': '指定されたクラウド LLM モデルが見つかりません（404）。モデル設定を確認してください。',
    'ko-KR': '지정한 클라우드 LLM 모델을 찾을 수 없습니다(404). 모델 설정을 확인하세요.'
  },
  pipeline_error: {
    'zh-TW': '分析或回覆失敗，已保留問題與附件，可修改後重試。',
    'en-US': 'Analysis or reply failed. Your question and attachments are available for retry.',
    'ja-JP': '解析または応答に失敗しました。質問と添付ファイルは保持されているため再試行できます。',
    'ko-KR': '분석 또는 응답에 실패했습니다. 질문과 첨부 파일이 유지되었으니 수정 후 다시 시도하세요.'
  }
}
function fail(value) {
  const entry = messages[value]
  error.value = entry ? (entry[props.locale] || entry['zh-TW']) : value
}
let lastLayout = ''
function layout() {
  if (!props.stage || !root.value?.parentElement) return
  const canvas = root.value.closest?.('[data-composer-canvas]') || root.value.closest?.('.stage') || root.value.parentElement
  const parent = canvas.getBoundingClientRect()
  const width = canvas.clientWidth || parent.width, height = canvas.clientHeight || parent.height
  if (!width || !height) return
  const viewport = props.preview ? null : window.visualViewport
  const bottom = viewport ? Math.min(parent.bottom, viewport.offsetTop + viewport.height) : parent.bottom
  const top = Math.max(parent.top, viewport?.offsetTop || 0)
  const options = { availableHeight: Math.max(64, bottom - top) }
  const box = composerGeometry(props.settings, width, height, options)
  box.top += Math.max(0, top - parent.top)
  placement.value = { ...composerPlacement(props.settings, width, height, options), top: `${box.top}px` }
  const next = JSON.stringify(box)
  if (next !== lastLayout) { lastLayout = next; emit('layout', box) }
}

function deadline() {
  clearTimeout(timer)
  if (props.stage && !conversationBusy && !sending.value) timer = setTimeout(() => reset(), 120000)
}
function touch() {
  if (root.value?.contains(document.activeElement)) edit(true)
  deadline()
  if (!props.connected || Date.now() - lastTouch < 500) return
  lastTouch = Date.now()
  attachmentRequest(path() + '/interaction', json({ editing: root.value?.contains(document.activeElement) })).catch(() => {})
}
function edit(value) {
  if (editing === value) return
  editing = value; emit('editing', value)
  if (props.connected) attachmentRequest(path() + '/interaction', json({ editing: value })).catch(() => {})
  deadline()
}
function focusOut(event) { if (!root.value?.contains(event.relatedTarget)) edit(false) }
function add(values) {
  error.value = ''
  try {
    if (!ready.value) throw new Error('vision_unavailable')
    const all = [...draft.value.map(item => item.file), ...values]
    validateDraft(all, oldReferenceCount())
    for (const file of values) draft.value.push({ file, key: safeUuid(), preview: file.type.startsWith('image/') ? URL.createObjectURL(file) : '' })
    touch()
  } catch (exc) { fail(exc.message) }
}
function openPicker() { edit(true); picker.value.click() }
function pick(event) { add([...event.target.files]); event.target.value = ''; edit(false) }
function drop(event) { if (!sending.value && props.connected) add([...event.dataTransfer.files]) }
function paste(event) { const images = [...event.clipboardData.files].filter(file => file.type.startsWith('image/')); if (images.length) { event.preventDefault(); add(images) } }
function oldReferenceCount() { const pending = new Set(draft.value.map(item => item.uploadedId)); return selected.value.filter(item => !pending.has(item.id)).length }
function removeDraft(index) {
  const [item] = draft.value.splice(index, 1)
  if (item.preview) URL.revokeObjectURL(item.preview)
  if (item.uploadedId) { selected.value = selected.value.filter(file => file.id !== item.uploadedId); selectionRevision++; removeFile(item.uploadedId) }
  touch()
}
function clearDraft() { for (const item of draft.value) if (item.preview) URL.revokeObjectURL(item.preview); draft.value = [] }
async function refresh() {
  if (props.preview || !props.connected || !props.sessionId) return
  const identity = props.sessionId, generation = epoch, revision = selectionRevision
  try {
    const data = await attachmentRequest(path() + '/attachments', props.clientId ? { headers: headers() } : undefined)
    if (identity !== props.sessionId || generation !== epoch) return
    files.value = data.files; bytes.value = data.bytes; ready.value = data.vision_ready
    if (!sending.value && !selectionPending.size && !preserveSelection && revision === selectionRevision) selected.value = data.selection
  } catch (_) { /* Connection feedback is owned by the surrounding stage/console. */ }
}
async function saveSelection(next) {
  const before = selected.value, identity = props.sessionId, generation = epoch
  const revision = ++selectionRevision
  selected.value = next
  const token = Symbol('selection')
  selectionPending.add(token)
  const payload = next.map(item => ({ ...item }))
  const write = selectionWrites.catch(() => {}).then(async () => {
    if (identity !== props.sessionId || generation !== epoch) return
    await attachmentRequest(`/api/conversations/${identity}/attachments/selection`, json({ selection: payload }))
  })
  selectionWrites = write
  try { await write; if (generation === epoch && identity === props.sessionId) touch() }
  catch (exc) { if (generation === epoch && identity === props.sessionId && revision === selectionRevision) { selected.value = before; fail(exc.message) } }
  finally { selectionPending.delete(token) }
}
async function toggle(file, enabled) {
  const next = enabled ? [...selected.value, { id: file.id, pages: '' }] : selected.value.filter(item => item.id !== file.id)
  try { if (next.length + draft.value.filter(item => !item.uploadedId).length > 4) throw new Error('reference_limit'); await saveSelection(next) }
  catch (exc) { fail(exc.message) }
}
async function pages(id, value) { await saveSelection(selected.value.map(item => item.id === id ? { ...item, pages: value } : item)) }
async function removeFile(id) {
  const identity = props.sessionId, generation = epoch
  try { await attachmentRequest(path() + '/attachments/' + id, { method: 'DELETE', ...(props.clientId ? { headers: headers() } : {}) }); if (identity === props.sessionId && generation === epoch) { await refresh(); touch() } }
  catch (exc) { if (identity === props.sessionId && generation === epoch) fail(exc.message) }
}
function keydown(event) { if (window.matchMedia('(pointer: fine)').matches && shouldSend(event)) { event.preventDefault(); send() } }
async function send() {
  if (!props.connected || sending.value || (!text.value.trim() && !draft.value.length && !selected.value.length)) return
  operation++
  const generation = epoch, identity = props.sessionId
  error.value = ''; sending.value = true; active.value = false; ownedTurnId = null
  request = new AbortController(); requestId = safeUuid(); deadline(); edit(true)
  try {
    await selectionWrites.catch(() => {})
    if (generation !== epoch || identity !== props.sessionId) return
    validateDraft(draft.value.map(item => item.file), oldReferenceCount())
    if ((draft.value.length || selected.value.length) && !ready.value) throw new Error('vision_unavailable')
    const pending = draft.value.filter(item => !item.uploadedId)
    if (pending.length) {
      status.value = tr('正在上傳及檢查附件…', 'Uploading and checking attachments…')
      const body = new FormData(); for (const item of pending) body.append('files', item.file)
      const uploaded = await attachmentRequest(path() + '/attachments', { method: 'POST', body, ...(props.clientId ? { headers: headers() } : {}), signal: request.signal })
      if (generation !== epoch || identity !== props.sessionId) return
      pending.forEach((item, index) => { item.uploadedId = uploaded[index].id })
      files.value.push(...uploaded); selected.value.push(...uploaded.map(item => ({ id: item.id, pages: '' })))
      selectionRevision++; preserveSelection = true
    }
    retry = { text: text.value, selection: selected.value.map(item => ({ ...item })) }
    const response = await attachmentRequest('/human', { ...json({ text: text.value, type: 'chat', interrupt: true, sessionid: identity, attachments: selected.value, request_id: requestId }), signal: request.signal })
    if (generation !== epoch || identity !== props.sessionId) return
    const description = text.value || tr('分析附件', 'Analyze attachments')
    acceptedSources = selected.value.map(item => {
      const file = files.value.find(file => file.id === item.id)
      return file ? file.name + (file.kind === 'pdf' ? ` (${tr('頁', 'pages')} ${item.pages || `1-${file.pages}`})` : '') : ''
    }).filter(Boolean)
    emit('accepted', { text: description, attachments: selected.value, turnId: response.turn_id })
    text.value = ''; clearDraft(); preserveSelection = false
    ownedTurnId = response.turn_id; active.value = true; conversationBusy = true
    status.value = tr('正在讀取與分析…', 'Reading and analyzing…')
  } catch (exc) { if (generation === epoch && exc.name !== 'AbortError') fail(exc.message) }
  finally { if (generation === epoch) { sending.value = false; request = null; edit(false); deadline(); refresh() } }
}
async function cancel() {
  const identity = props.sessionId, token = requestId
  const cancellation = ++operation
  request?.abort(); const generation = ++epoch; sending.value = false
  if (token && props.connected) await attachmentRequest('/interrupt_talk', json({ sessionid: identity, request_id: token })).catch(() => {})
  if (identity !== props.sessionId || generation !== epoch || cancellation !== operation) return
  active.value = false; if (retry && !text.value) text.value = retry.text
  status.value = tr('已取消，可修改後重試。', 'Cancelled. Edit and retry.'); edit(false); deadline()
}
function reset() { epoch++; request?.abort(); request = null; requestId = null; ownedTurnId = null; conversationBusy = false; if (editing) { editing = false; emit('editing', false) } text.value = ''; clearDraft(); files.value = []; selected.value = []; lastSources.value = []; acceptedSources = []; preserveSelection = false; retry = null; active.value = false; sending.value = false; status.value = ''; error.value = ''; clearTimeout(timer) }
function receive(event) {
  if (event.type === 'conversation_reset') { reset(); refresh() }
  if (event.type === 'composer_disabled') { text.value = ''; clearDraft(); edit(false) }
  const owned = event.turn_id && event.turn_id === ownedTurnId
  if (owned && event.type === 'assistant_response_start') lastSources.value = acceptedSources
  if (event.type === 'attachment_status') { conversationBusy = true; deadline(); if (owned || sending.value) status.value = `${tr('分析中', 'Analyzing')} ${event.index || 0}/${event.total}${event.source ? ' · ' + event.source : ''}` }
  if (event.type === 'state' && ['stt', 'retrieving', 'llm', 'tts_ready', 'avatar_speaking', 'tail_guard'].includes(event.state)) { conversationBusy = true; deadline() }
  if (event.type === 'state' && event.state === 'error') { conversationBusy = false; if (owned) { active.value = false; if (retry && !text.value) text.value = retry.text; fail(event.error || 'analysis_capacity') } deadline() }
  if (event.type === 'turn_committed' && owned) { active.value = false; if (event.reason === 'completed') { retry = null; status.value = '' } }
  if (event.type === 'state' && ['listening', 'paused'].includes(event.state) && !sending.value) { conversationBusy = false; deadline() }
  if (event.type === 'turn_cancelled' && owned) { active.value = false; conversationBusy = false; deadline() }
}
watch(() => props.modelValue, value => { if (value !== text.value) text.value = value })
watch(text, value => emit('update:modelValue', value))
watch(() => props.sessionId, (value, previous) => {
  if (value && value !== previous) {
    epoch++; request?.abort(); sending.value = false; active.value = false; conversationBusy = false
    files.value = []; selected.value = []; retry = null; requestId = null; ownedTurnId = null; preserveSelection = false
    lastSources.value = []; acceptedSources = []
    selectionWrites = Promise.resolve(); selectionPending.clear(); selectionRevision++
    for (const item of draft.value) delete item.uploadedId
    refresh(); deadline()
  }
})
watch(() => props.connected, value => {
  if (value) refresh()
  else { epoch++; request?.abort(); sending.value = false; active.value = false; conversationBusy = false; deadline() }
})
watch(() => props.enabled, value => { if (!value) { text.value = ''; clearDraft(); edit(false) } else refresh() })
watch(() => props.settings, () => nextTick(layout), { deep: true })
onMounted(() => {
  observer = new ResizeObserver(layout)
  observer.observe(root.value)
  const canvas = root.value.closest?.('[data-composer-canvas]') || root.value.parentElement
  if (canvas) observer.observe(canvas)
  if (!props.preview) { window.visualViewport?.addEventListener('resize', layout); refresh(); poll = setInterval(refresh, 5000); deadline() }
  layout()
})
onBeforeUnmount(() => { request?.abort(); clearInterval(poll); clearTimeout(timer); observer?.disconnect(); window.visualViewport?.removeEventListener('resize', layout); clearDraft() })
defineExpose({ send, receive, reset })
</script>

<style>
.conversation-composer{box-sizing:border-box;width:100%;padding:12px;border:1px solid #65738b;border-radius:14px;background:var(--bg-surface,#151d2c);color:var(--text-primary,#f5f7ff);font:inherit;line-height:1.5}
.conversation-composer.stage-composer{position:absolute;z-index:4;color:#f5f7ff;padding:var(--composer-pad,12px);display:flex;flex-direction:column;overflow:auto;box-shadow:0 6px 30px #0006}
.stage-composer .composer-body{min-height:0;flex:1;overflow:auto;display:flex;flex-direction:column}
.stage-composer .composer-body>textarea{flex:1;resize:none;max-height:none}
.stage-composer .composer-body>:not(textarea){flex-shrink:0}
.stage-composer .composer-label,.stage-composer .composer-actions{flex-shrink:0}
.composer-preview{cursor:grab;touch-action:none}.composer-preview *{pointer-events:none}
.composer-label{display:block;font-size:.8em;margin-bottom:4px}.conversation-composer textarea{box-sizing:border-box;width:100%;min-height:54px;max-height:140px;resize:vertical;background:transparent;color:inherit;border:1px solid #76859e;border-radius:8px;padding:8px;font:inherit}
.conversation-composer button{min-height:44px;min-width:44px;border:1px solid #7b8da9;border-radius:8px;background:#25334b;color:#fff;padding:6px 12px;cursor:pointer;font:inherit}
.conversation-composer button:disabled{opacity:.5;cursor:default}.conversation-composer :focus-visible{outline:2px solid #b3ceff;outline-offset:2px}.composer-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}.composer-send{margin-left:auto;background:#234ba3!important}
.composer-help,.composer-status,.composer-error{font-size:max(12px,.8em);margin:6px 0 0}.composer-help{opacity:.85}.composer-error{color:#ffb9b9}.composer-error-recovery{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin-top:4px}.composer-error-actions{display:flex;gap:6px}.composer-error-actions button{min-height:28px;min-width:auto;padding:3px 9px;font-size:11.5px;border-radius:999px}.composer-files,.composer-reference-list{max-height:130px;overflow:auto}.composer-file{display:flex;align-items:center;gap:8px;padding:4px 0;font-size:.85em;overflow-wrap:anywhere}.composer-file>span,.composer-file>label{flex:1;min-width:0}.composer-file img{width:36px;height:36px;object-fit:cover}.composer-pages{width:70px;min-height:36px;background:#182236;color:#fff;border:1px solid #7b8da9;border-radius:4px}.composer-references{margin-top:6px;font-size:.85em}.composer-references summary{cursor:pointer;min-height:32px}.composer-file input[type=checkbox]{width:20px;height:20px;vertical-align:middle}
.composer-sr-only{position:absolute!important;width:1px!important;height:1px!important;padding:0!important;margin:-1px!important;overflow:hidden!important;clip:rect(0,0,0,0)!important;white-space:nowrap!important;border:0!important}
.composer-sf{display:block;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round;pointer-events:none}
.composer-sf-fill{display:block;fill:currentColor;stroke:none;pointer-events:none}
.stage-zero-text .composer-label,.stage-zero-text .composer-help{position:absolute!important;width:1px!important;height:1px!important;padding:0!important;margin:-1px!important;overflow:hidden!important;clip:rect(0,0,0,0)!important;white-space:nowrap!important;border:0!important}
.stage-zero-text .composer-icon-btn{width:44px;height:44px;padding:0;border-radius:999px;display:inline-flex;align-items:center;justify-content:center}
.stage-zero-text .composer-error-actions button{min-width:36px;min-height:36px;padding:0;display:inline-flex;align-items:center;justify-content:center}
</style>
