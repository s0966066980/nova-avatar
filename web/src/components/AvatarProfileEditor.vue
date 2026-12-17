<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="profile-editor">
    <nav class="profile-sections" aria-label="數位人設定分區">
      <button v-for="item in sections" :key="item.id" type="button" :aria-pressed="section === item.id" @click="section = item.id"><i :class="item.icon" aria-hidden="true"></i>{{ item.label }}</button>
    </nav>
    <section v-show="section === 'identity'" class="profile-section">
      <h3>身分與人物素材</h3>
      <p>這些設定只屬於「{{ profile.name }}」。人物素材可供其他設定檔共用。</p>
      <div class="profile-grid">
        <label>顯示名稱<input v-model="profile.name" required maxlength="80"></label>
        <label>人物素材<select v-model="profile.avatar_id" :disabled="!engineAvatars.length && !profile.avatar_id"><option v-for="a in engineAvatars" :key="a.id" :value="a.id">{{ a.label || a.name || a.id }}</option><option v-if="!engineAvatars.some(a => a.id === profile.avatar_id)" :value="profile.avatar_id">{{ profile.avatar_id ? `${profile.avatar_id}（不屬於此推理引擎）` : '此推理引擎尚無人物素材' }}</option></select></label>
        <label>推理引擎<select v-model="profile.engine"><option value="musetalk">MuseTalk</option><option value="feathertalk">FeatherTalk</option><option v-if="!['musetalk', 'feathertalk'].includes(profile.engine)" :value="profile.engine">{{ profile.engine }}</option></select></label>
        <label>助手自稱<input v-model="profile.assistant_profile.assistant_name" maxlength="200"></label>
      </div>
      <div v-if="profile.engine === 'musetalk'" class="quality-box">
        <h4><i class="bi bi-sliders"></i> MuseTalk 推論畫質</h4>
        <small>只調整「{{ profile.name }}」的嘴型貼回效果。套用組合後生效，無需重製素材。</small>
        <div class="profile-grid">
          <label>貼回插值演算法
            <select :value="quality.paste_interpolation" @change="updateQuality({ paste_interpolation: $event.target.value })">
              <option value="lanczos">Lanczos</option>
              <option value="cubic">Bicubic</option>
              <option value="linear">Bilinear</option>
            </select>
          </label>
          <label><span>嘴部銳化強度 <output>{{ quality.mouth_sharpen.toFixed(1) }}</output></span>
            <input type="range" class="std-range" min="0" max="2" step="0.1" :value="quality.mouth_sharpen"
              @input="updateQuality({ mouth_sharpen: $event.target.valueAsNumber })">
          </label>
        </div>
      </div>
      <p v-else>角色組合中的所有成員需使用同一推理引擎。</p>
      <h4>場域身分</h4>
      <p>此數位人所在的場域，皆為選填且屬公開資料；網頁搜尋規劃會用它判斷問題是否在問本場域。不可填入內部資料，與下方「身分 Prompt」及網頁搜尋的允許網域各自獨立。</p>
      <p v-if="venueEmpty" class="profile-alert" role="status">未設定場域身分，網頁搜尋可能搜到其他場域的資料。</p>
      <div class="profile-grid">
        <label>場域名稱<input :value="venue.name" :disabled="disabled" maxlength="80" @input="updateVenue({ name: $event.target.value })"></label>
        <label>官方網域（每行一個，例如 example.com）<textarea :value="venue.official_domains.join('\n')" :disabled="disabled" rows="3" placeholder="例如 example.com" @input="updateVenue({ official_domains: $event.target.value.split(/[\n,，]/).map(x => x.trim()).filter(Boolean) })"></textarea></label>
      </div>
      <label>場域簡述<textarea :value="venue.description" :disabled="disabled" rows="3" maxlength="500" @input="updateVenue({ description: $event.target.value })"></textarea></label>
      <label for="llm-system-prompt">身分 Prompt</label>
      <p id="llm-system-prompt-hint">角色身分、專長、語氣與回答原則。</p>
      <textarea id="llm-system-prompt" v-model="profile.assistant_profile.system_prompt" rows="8" maxlength="12000" data-editor-key="prompt" :style="{ height: `${editorHeights.prompt}px` }" @pointerup="rememberEditorHeight" aria-describedby="llm-system-prompt-hint llm-system-prompt-count"></textarea>
      <small id="llm-system-prompt-count">{{ profile.assistant_profile.system_prompt.length }} / 12000</small>
      <label>限制 Prompt<textarea v-model="profile.assistant_profile.restriction_prompt" rows="4" maxlength="12000"></textarea></label>
      <div class="profile-grid">
        <label>輸出語系<select v-model="profile.assistant_profile.output_locale"><option value="zh-TW">繁體中文（臺灣）</option><option value="zh-CN">簡體中文</option><option value="en-US">English (US)</option><option value="en">English</option><option value="auto">自動</option></select></label>
        <label>禁止自稱名稱（逗號分隔）<input :value="profile.assistant_profile.forbidden_self_names.join(', ')" @input="profile.assistant_profile.forbidden_self_names = $event.target.value.split(/[,，]/).map(x => x.trim()).filter(Boolean)"></label>
      </div>
      <label class="profile-check"><input type="checkbox" v-model="profile.assistant_profile.enforce_output_locale">限制輸出語系</label>
    </section>
    <section v-show="section === 'model'" class="profile-section">
      <h3>AI 模型與回覆規則</h3>
      <p>模型、回答長度與看板規則隨這份數位人設定檔一起儲存。</p>
      <div class="profile-grid">
        <label>LLM 端點<select :value="profile.llm.endpoint" required @change="selectEndpoint($event.target.value)"><option value="" disabled>請選擇端點</option><option v-for="e in endpointOptions" :key="e.name" :value="e.name">{{ e.name }} · {{ e.label || e.provider }}</option></select></label>
        <label>
          {{ manualModel ? '回答模型 ID' : '回答模型' }}
          <input v-if="manualModel" id="role-model" v-model.trim="profile.llm.model" maxlength="250"
            required aria-describedby="role-model-status">
          <select v-else id="role-model" v-model="profile.llm.model" required
            :disabled="!selectedEndpoint || (!modelNames.length && !profile.llm.model)"
            :aria-busy="loadingModels" aria-describedby="role-model-status">
            <option value="" disabled>請選擇模型</option>
            <option v-if="profile.llm.model && !modelNames.includes(profile.llm.model)"
              :value="profile.llm.model">{{ profile.llm.model }}（目前設定，未列於清單）</option>
            <option v-for="model in modelNames" :key="model" :value="model">{{ model }}</option>
          </select>
        </label>
      </div>
      <div v-if="selectedEndpoint" class="profile-heading">
        <button type="button" :disabled="disabled || loadingModels" @click="refreshModels">重新偵測模型</button>
        <button v-if="selectedEndpoint.cloud" type="button" :disabled="disabled" @click="manualModel = !manualModel">
          {{ manualModel ? '從下拉清單選擇' : '手動輸入模型 ID' }}
        </button>
      </div>
      <p id="role-model-status" role="status">{{ modelStatus }}</p>
      <p v-if="selectedEndpoint">服務網址：{{ selectedEndpoint.base_url }}</p>
      <p v-else-if="endpoints.length" role="alert">此設定檔的原服務網址不在伺服器設定檔的 LLM 端點清單中，請改選端點後再儲存套用。</p>
      <p>自訂端點的網址由部署者在伺服器的 <code>llm.endpoints</code> 登錄。</p>
      <CloudModelSettings v-if="selectedEndpoint" :endpoint="selectedEndpoint" :model="profile.llm.model"
        :session-id="sessionId" :disabled="disabled" @models="useDetectedModels" @credentials="credentialsChanged" />
      <div class="profile-grid">
        <label for="llm-response-max-chars">口語字數上限<input id="llm-response-max-chars" type="number" v-model.number="profile.llm.response_max_chars" min="20" max="2000" required aria-describedby="llm-response-max-chars-hint"></label>
        <label>模型 Token 預算<input type="number" v-model.number="profile.llm.max_tokens" min="16" max="8192" required></label>
        <label for="llm-board-max-items">看板項目上限<input id="llm-board-max-items" type="number" v-model.number="profile.llm.board_max_items" min="1" max="12" required></label>
      </div>
      <p id="llm-response-max-chars-hint">口語上限為 20–2000 字。看板的系統固定規則會維持資料與語音分流，JSON 不會送入語音。</p>
      <label for="semantic-wait">語意等待上限（秒）<input id="semantic-wait" type="number" v-model.number="profile.llm.semantic_wait_seconds" min="0.5" max="30" step="0.5" required></label>
      <p>串流回覆尚未形成完整句子時，最多等待多久才尋找下一個可朗讀子句。</p>
      <div class="profile-heading"><h4>回答與看板規則</h4><button type="button" @click="$emit('restore-rules')">還原此角色的預設規則</button></div>
      <label v-for="rule in ruleFields" :key="rule.key" :for="`rule-${rule.key}`">{{ rule.label }}<textarea :id="`rule-${rule.key}`" v-model="profile.reply_rules[rule.key]" rows="4" maxlength="12000" :data-editor-key="rule.key" :style="{ height: `${editorHeights[rule.key]}px` }" @pointerup="rememberEditorHeight"></textarea></label>
    </section>
    <section v-show="section === 'rag'" class="profile-section">
      <KnowledgeSettings :key="profile.id" v-model="profile.rag" :profile-id="profile.id" :profile-name="profile.name" :disabled="disabled" @open-workbench="$emit('open-knowledge-workbench')" />
    </section>
    <section v-show="section === 'web'" class="profile-section">
      <h3>網頁搜尋</h3>
      <label class="profile-check"><input type="checkbox" :checked="profile.web_search?.enabled || false" :disabled="disabled" @change="updateWeb({ enabled: $event.target.checked })">允許此數位人依問題搜尋公開網頁</label>
      <p>搜尋會將必要關鍵字送往外部搜尋引擎；附件內容與內部知識庫不自動外送。每輪最多五筆結果、讀取三頁，搜尋與讀頁合計最多八秒。</p>
      <label>允許讀取的網域（留空為公開網站，每行一個）<textarea :value="(profile.web_search?.allowed_domains || []).join('\n')" :disabled="disabled" rows="4" placeholder="例如 gov.tw" @input="updateWeb({ allowed_domains: $event.target.value.split(/[\n,，]/).map(x => x.trim()).filter(Boolean) })"></textarea></label>
      <p>搜尋來源由服務端決定。設定 Brave Search API 金鑰（<code>config/brave.env</code>）後，只使用該付費 API，可用於商用；未設定時改用免金鑰搜尋（先查 DuckDuckGo，沒有可用結果時再查 Brave），<strong>僅限開發與研究，不得商用</strong>。來源會另外顯示；實際回答時間另含模型處理與語音合成。</p>
    </section>
    <section v-show="section === 'voice'" class="profile-section">
      <h3>聲音</h3><p>請為這位數位人選擇語音合成引擎和聲線。主數位人的聲音也是尚未套用設定檔時的預設聲音。天氣等工具改在「角色組合與交接」中指定給一位成員。</p>
      <!-- A saved role named a removed engine; the server switched it to Edge TTS. -->
      <p v-if="speech.tts.notice" class="profile-alert" role="status">{{ speech.tts.notice }}</p>
      <div class="profile-grid">
        <label>語音引擎<select :value="profile.tts.type" @change="switchTtsEngine(profile.tts, $event.target.value, speech.tts.engines)"><option v-for="engine in ttsEngines" :key="engine" :value="engine">{{ ttsEngineLabel(engine) }}</option></select></label>
        <label v-if="usesGoogleVoice">聲線（Google Cloud）
          <select :value="profile.tts.ref_file || ''" @change="chooseVoice($event.target.value)">
            <option value="" disabled>請選擇聲線</option>
            <option v-for="voice in googleVoiceOptions" :key="voice.id" :value="voice.id" :disabled="Boolean(voice.blocked)">{{ formatGoogleVoiceOptionLabel(voice) }}</option>
          </select>
        </label>
        <label v-else-if="usesEdgeVoice">聲線（台灣華語）
          <select :value="profile.tts.ref_file || ''" @change="chooseVoice($event.target.value)">
            <option value="" disabled>請選擇聲線</option>
            <option v-for="voice in edgeVoiceOptions" :key="voice.id" :value="voice.id">{{ voice.name }}</option>
          </select>
        </label>
      </div>
      <p v-if="ttsEngineDescription">{{ ttsEngineDescription }}</p>
      <template v-if="usesGoogleVoice">
        <div class="profile-quota-summary">
          <div class="profile-quota-summary-text">
            <strong>雲端語音額度護欄</strong>
            <span>{{ googleQuotaSummaryText }}</span>
          </div>
          <button type="button" class="profile-quota-btn" :disabled="disabled" @click="$emit('open-google-quota')">
            <i class="bi bi-shield-check" aria-hidden="true"></i> 前往管理額度護欄
          </button>
        </div>
        <p v-if="googleCredentialsMissing" class="profile-alert" role="status">{{ googleCredentialsNotice }}</p>
        <p v-if="googleProfileAlert.visible" class="profile-alert" :role="googleProfileAlert.severity === 'danger' ? 'alert' : 'status'">{{ googleProfileAlert.headline }}<template v-if="googleProfileAlert.details.length">：{{ googleProfileAlert.details.join('；') }}</template></p>
      </template>
      <p v-if="voiceProblem" id="profile-voice-problem" class="profile-alert" role="alert">{{ voiceProblem }}</p>
      <div class="profile-preview">
        <button type="button" :disabled="previewDisabled" @click="previewVoice"><i class="bi bi-play-circle" aria-hidden="true"></i> 試聽此設定檔的聲音</button>
        <span v-if="previewPhase" role="status">合成試聽句中…</span>
      </div>
      <p v-if="previewError" class="profile-alert" role="alert">{{ previewError }}</p>
      <audio v-if="previewAudio" :src="previewAudio" controls autoplay></audio>
      <div v-if="usesGoogleVoice" class="profile-grid">
        <label>英文聲音
          <select v-model="profile.tts.voice_en_us">
            <option value="" disabled>請選擇英文聲音</option>
            <option v-for="voice in googleEnglishVoiceOptions" :key="voice.id" :value="voice.id" :disabled="Boolean(voice.blocked)">{{ formatGoogleVoiceOptionLabel(voice) }}</option>
          </select>
        </label>
        <label for="profile-tts-speaking-rate">語速倍率（0.25–4.0）
          <input id="profile-tts-speaking-rate" type="number" min="0.25" max="4.0" step="0.05" :value="profile.tts.speaking_rate ?? 1.0" @input="updateSpeakingRate($event.target.value)">
        </label>
      </div>
      <label v-else-if="usesEdgeVoice">英文聲音
        <select v-model="profile.tts.voice_en_us">
          <option value="" disabled>請選擇英文聲音</option>
          <option v-for="voice in speech.tts.edge_english_voices" :key="voice.id" :value="voice.id">{{ voice.label }}</option>
          <option v-if="unlistedEnglishVoice" :value="unlistedEnglishVoice">{{ unlistedEnglishVoice }}</option>
        </select>
      </label>
    </section>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import KnowledgeSettings from './KnowledgeSettings.vue'
import CloudModelSettings from './CloudModelSettings.vue'
import { EDGE_VOICES, GOOGLE_ENGLISH_VOICES, GOOGLE_VOICES, VOICE_SOURCE, switchTtsEngine, ttsVoiceProblem, voiceSourceOf } from '../voiceSelection.js'
import { annotateGoogleVoicesWithQuota, classifyGoogleVoiceTier, evaluateGoogleQuotaAlert, formatGoogleVoiceOptionLabel, formatRemainingPct, googleCredentialsHint } from '../googleTtsQuota.js'
import { useI18n } from '../composables/useI18n.js'
import { useRuntimeSettings } from '../composables/useRuntimeSettings'
import { STORAGE_KEYS, LEGACY_STORAGE_KEYS, readMigratedStorage } from '../storageKeys.js'
const profile = defineModel({ type: Object, required: true })
const quality = computed(() => profile.value.mouth_quality || {
  paste_interpolation: props.defaultQuality?.paste_interpolation ?? 'lanczos',
  mouth_sharpen: props.defaultQuality?.mouth_sharpen ?? 0.5
})
function updateQuality(change) {
  profile.value.mouth_quality = { ...quality.value, ...change }
}
const props = defineProps({ defaultQuality: Object, avatars: { type: Array, default: () => [] }, endpoints: { type: Array, default: () => [] }, initialSection: { type: String, default: 'identity' }, sessionId: { type: Number, default: 0 }, disabled: Boolean })
defineEmits(['restore-rules', 'open-knowledge-workbench', 'open-google-quota'])
const section = ref(props.initialSection)
function updateWeb(patch) { profile.value.web_search = { enabled: false, allowed_domains: [], ...profile.value.web_search, ...patch } }
// Profiles saved before the venue identity existed have no block; treat it as empty.
const venue = computed(() => ({ name: '', description: '', official_domains: [], ...profile.value.venue_identity }))
const venueEmpty = computed(() => !venue.value.name.trim() && !venue.value.description.trim() && !venue.value.official_domains.length)
function updateVenue(patch) { profile.value.venue_identity = { ...venue.value, ...patch } }
// Only avatars built for the selected inference engine can be used with it.
const engineAvatars = computed(() => props.avatars.filter(a => !a.type || a.type === profile.value.engine))
watch(() => profile.value.engine, () => {
  if (!engineAvatars.value.some(a => a.id === profile.value.avatar_id) && engineAvatars.value.length) {
    profile.value.avatar_id = engineAvatars.value[0].id
  }
})
const sections = [
  { id: 'identity', icon: 'bi bi-person-badge', label: '身分與素材' },
  { id: 'model', icon: 'bi bi-cpu', label: 'AI 模型與規則' },
  { id: 'rag', icon: 'bi bi-journal-text', label: '數位人知識範圍' },
  { id: 'web', icon: 'bi bi-globe', label: '網頁搜尋' },
  { id: 'voice', icon: 'bi bi-soundwave', label: '聲音' }
]
const ruleFields = [{ key: 'activation', label: '何時使用看板' }, { key: 'speech', label: '口語回覆規則' }, { key: 'board', label: '看板內容規則' }]
// A voice is an Edge or Google voice name; the server rejects file paths.
const { speech, previewProfileVoice } = useRuntimeSettings()
const voiceProblem = computed(() => ttsVoiceProblem(profile.value.tts, speech.tts.engines))
function chooseVoice(id) { profile.value.tts.ref_file = id }
// Server catalog labels carry each engine's usage restriction (e.g. Edge TTS is development only).
const ttsEngineLabel = id => speech.tts.engines.find(engine => engine.id === id)?.label || id
const ttsEngineDescription = computed(() => speech.tts.engines.find(engine => engine.id === profile.value.tts.type)?.description || '')
// The server's engine catalog; it switches saved roles of removed engines to Edge TTS.
const ttsEngines = computed(() => speech.tts.engines.map(engine => engine.id))
const edgeVoiceOptions = computed(() => {
  const listed = speech.tts.edge_voices?.length ? speech.tts.edge_voices : EDGE_VOICES
  const current = profile.value.tts.ref_file
  return current && !listed.some(voice => voice.id === current)
    ? [...listed, { id: current, name: current }]
    : listed
})
const googleVoiceOptions = computed(() => {
  const listed = speech.tts.google_voices?.length ? speech.tts.google_voices : GOOGLE_VOICES
  const annotated = annotateGoogleVoicesWithQuota(listed, speech.tts.google_tts_quota)
  const current = profile.value.tts.ref_file
  return current && !annotated.some(voice => voice.id === current)
    ? annotateGoogleVoicesWithQuota([...annotated, { id: current, name: current, gender: 'neutral' }], speech.tts.google_tts_quota)
    : annotated
})
const googleEnglishVoiceOptions = computed(() => {
  const listed = speech.tts.google_english_voices?.length ? speech.tts.google_english_voices : GOOGLE_ENGLISH_VOICES
  const annotated = annotateGoogleVoicesWithQuota(listed, speech.tts.google_tts_quota)
  const current = profile.value.tts.voice_en_us
  return current && !annotated.some(voice => voice.id === current)
    ? annotateGoogleVoicesWithQuota([...annotated, { id: current, name: current, gender: 'neutral' }], speech.tts.google_tts_quota)
    : annotated
})
const googleCredentialsMissing = computed(() => Boolean(speech.tts.google_tts_credentials && !speech.tts.google_tts_credentials.ready))
const googleCredentialsNotice = computed(() => `伺服器端憑證尚未就緒：${googleCredentialsHint(speech.tts.google_tts_credentials)}`)
const googleQuotaSummaryText = computed(() => {
  const credReady = speech.tts.google_tts_credentials?.ready
  const credText = credReady ? '憑證已就緒' : '憑證尚未就緒'
  const tier = classifyGoogleVoiceTier(profile.value.tts.ref_file)
  const tierInfo = speech.tts.google_tts_quota?.tiers?.[tier]
  if (!tierInfo) return `${credText} · 可至「訪客互動與語音辨識」分頁檢視各階級免費額度`
  const pct = formatRemainingPct(tierInfo.remaining_pct)
  return `${credText} · 目前聲線階級（${tier}）剩餘 ${pct}`
})
const googleProfileAlert = computed(() => evaluateGoogleQuotaAlert({
  type: profile.value.tts.type,
  ref_file: profile.value.tts.ref_file,
  voice_en_us: profile.value.tts.voice_en_us,
  google_voices: speech.tts.google_voices,
  google_english_voices: speech.tts.google_english_voices,
  google_tts_quota: speech.tts.google_tts_quota,
}))
function updateSpeakingRate(raw) {
  const value = Number(raw)
  profile.value.tts.speaking_rate = Number.isFinite(value) ? value : 1.0
}
const unlistedEnglishVoice = computed(() => {
  const current = profile.value.tts.voice_en_us
  return current && !speech.tts.edge_english_voices?.some(voice => voice.id === current) ? current : ''
})
// What the engine's voice is chosen from comes from the server's engine catalog.
const voiceSource = computed(() => voiceSourceOf(speech.tts.engines, profile.value.tts.type))
const usesEdgeVoice = computed(() => voiceSource.value === VOICE_SOURCE.EDGE)
const usesGoogleVoice = computed(() => voiceSource.value === VOICE_SOURCE.GOOGLE)
const { t } = useI18n()
// Preview the unsaved voice: '' idle or 'synthesizing'.
const previewPhase = ref(''), previewAudio = ref(''), previewError = ref('')
const previewDisabled = computed(() => Boolean(previewPhase.value || !profile.value.tts.ref_file || voiceProblem.value))
let previewRequest = 0
const voiceKey = computed(() => ['type', 'ref_file', 'speaking_rate'].map(key => profile.value.tts[key] ?? '').join('\n'))
// A sample of another voice is stale; a late answer for it is dropped.
watch(voiceKey, () => { previewRequest++; previewPhase.value = ''; previewAudio.value = ''; previewError.value = '' })
async function previewVoice() {
  const request = ++previewRequest
  const tts = profile.value.tts
  previewAudio.value = ''; previewError.value = ''
  try {
    previewPhase.value = 'synthesizing'
    const audio = await previewProfileVoice(tts)
    if (request === previewRequest) previewAudio.value = audio
  } catch (error) {
    if (request === previewRequest) previewError.value = error.message || String(error)
  } finally {
    if (request === previewRequest) previewPhase.value = ''
  }
}
const endpointOptions = computed(() => {
  const listed = props.endpoints || []
  const current = profile.value.llm.endpoint
  // Keep an unlisted saved name visible so the admin sees what must be changed.
  return current && !listed.some(e => e.name === current) ? [...listed, { name: current, label: '未列於伺服器設定' }] : listed
})
const selectedEndpoint = computed(() => (props.endpoints || []).find(e => e.name === profile.value.llm.endpoint))
const detectedModels = ref(new Map())
const credentialSources = new Map()
const manualModel = ref(false)
const loadingModels = ref(false)
const modelError = ref('')
let modelProbe
const modelNames = computed(() => {
  const endpoint = selectedEndpoint.value
  const models = detectedModels.value.get(endpoint?.name) || endpoint?.models || []
  return [...new Set(models.map(item => typeof item === 'string' ? item : item?.name || item?.id).filter(Boolean))]
})
const modelStatus = computed(() => {
  if (loadingModels.value) return '正在偵測回答模型…'
  if (modelError.value) return modelError.value
  if (modelNames.value.length) return `已偵測到 ${modelNames.value.length} 個模型。`
  if (selectedEndpoint.value?.provider === 'llamacpp') return '尚未找到 GGUF 模型。放入模型資料夾後，按「重新偵測模型」。'
  if (selectedEndpoint.value?.provider === 'ollama') return '尚未找到已安裝的 Ollama 模型。'
  if (selectedEndpoint.value?.cloud) {
    if (detectedModels.value.has(selectedEndpoint.value.name)) return '此端點未回傳可選模型，可手動輸入模型 ID。'
    return '貼上 API Key 後，可先查詢該金鑰的模型清單。'
  }
  return ''
})
function selectEndpoint(endpoint) {
  if (endpoint === profile.value.llm.endpoint) return
  profile.value.llm.endpoint = endpoint
  profile.value.llm.model = ''
}
function useDetectedModels({ endpoint, models }) {
  if (endpoint !== selectedEndpoint.value?.name) return
  modelProbe?.abort()
  loadingModels.value = false
  modelError.value = ''
  detectedModels.value.set(endpoint, models)
}
function credentialsChanged({ endpoint, source }) {
  if (endpoint !== selectedEndpoint.value?.name) return
  credentialSources.set(endpoint, source)
  if (source === 'missing') {
    modelProbe?.abort()
    loadingModels.value = false
    modelError.value = ''
    detectedModels.value.delete(endpoint)
    if (selectedEndpoint.value.provider === 'openai') refreshModels()
  } else {
    refreshModels()
  }
}
async function refreshModels() {
  const endpoint = selectedEndpoint.value?.name
  if (!endpoint) return
  modelProbe?.abort()
  const probe = new AbortController()
  modelProbe = probe
  loadingModels.value = true
  modelError.value = ''
  try {
    const response = await fetch('/api/llm/models?endpoint=' + encodeURIComponent(endpoint), { signal: probe.signal })
    const body = await response.json()
    if (probe.signal.aborted) return
    const result = body.data?.endpoints?.find(item => item.name === endpoint)
    if (!response.ok || body.code !== 0 || !result) throw Error(body.msg || '無法取得模型清單，請重新偵測。')
    detectedModels.value.set(endpoint, result.models || [])
    modelError.value = result.error || ''
  } catch (error) {
    if (!probe.signal.aborted) modelError.value = error.message
  } finally {
    if (modelProbe === probe) loadingModels.value = false
  }
}
watch([section, selectedEndpoint], ([sectionId, endpoint], previous) => {
  modelProbe?.abort()
  loadingModels.value = false
  modelError.value = ''
  if (endpoint?.name !== previous?.[1]?.name) manualModel.value = false
  const credentialSource = credentialSources.get(endpoint?.name) ?? endpoint?.credential_source
  if (sectionId === 'model' && endpoint && (endpoint.provider === 'openai' || credentialSource !== 'missing')) {
    refreshModels()
  }
}, { immediate: true })
onBeforeUnmount(() => modelProbe?.abort())
const EDITOR_HEIGHT_STORAGE_KEY = STORAGE_KEYS.editorHeights
const defaults = { prompt: 200, activation: 120, speech: 120, board: 120 }
function loadHeights() {
  try {
    const stored = JSON.parse(readMigratedStorage(localStorage, EDITOR_HEIGHT_STORAGE_KEY, LEGACY_STORAGE_KEYS.editorHeights) || '{}')
    return Object.fromEntries(Object.entries(defaults).map(([key, fallback]) => [key, Number.isFinite(stored[key]) && stored[key] >= 72 && stored[key] <= 1600 ? stored[key] : fallback]))
  } catch { return { ...defaults } }
}
const editorHeights = ref(loadHeights())
function rememberEditorHeight(event) {
  const key = event.currentTarget.dataset.editorKey
  const height = Math.round(parseFloat(getComputedStyle(event.currentTarget).height))
  if (!key || !Number.isFinite(height) || height < 72) return
  editorHeights.value = { ...editorHeights.value, [key]: height }
  try { localStorage.setItem(EDITOR_HEIGHT_STORAGE_KEY, JSON.stringify(editorHeights.value)) } catch { /* Storage can be unavailable in private browsing. */ }
}
defineExpose({ openSection: value => { section.value = value } })
</script>

<style scoped>
.quality-box { background: var(--bg-raised); border: 1px solid var(--border); border-radius: 12px; padding: 0 18px; }
.quality-box output { float: right; color: var(--brand-light); }
.quality-box input.std-range { padding: 0; border: none; height: 42px; accent-color: var(--brand); }
.profile-sections{display:flex;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--border-default);padding-bottom:18px}.profile-sections button{display:flex;gap:7px;align-items:center}.profile-sections button[aria-pressed=true]{border-color:var(--brand-light);color:var(--brand-light);background:var(--bg-surface-elevated)}.profile-section{padding-top:24px}.profile-section h3{font-size:18px;margin:0 0 10px}.profile-section h4{font-size:15px;margin:16px 0}.profile-section p{font-size:13px;line-height:1.7;color:var(--text-secondary)}.profile-section label{display:flex;flex-direction:column;gap:8px;margin:16px 0;font-size:13px}.profile-section .profile-check{flex-direction:row;align-items:center}.profile-section .profile-alert{color:var(--warning);font-weight:600}.profile-section .profile-alert[role=alert]{color:var(--danger)}.profile-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 20px}.profile-section input,.profile-section textarea,.profile-section select{width:100%;padding:10px 12px;border:1px solid var(--border-default);border-radius:var(--radius-sm);background:var(--bg-input);color:var(--text-primary);font:inherit;box-sizing:border-box}.profile-section .profile-check input{width:auto}.profile-section textarea{resize:vertical;min-height:90px}.profile-section small{font-size:12px;color:var(--text-secondary)}.profile-heading{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}.profile-editor button{padding:9px 12px;border:1px solid var(--border-default);border-radius:var(--radius-sm);background:var(--bg-surface);color:var(--text-primary);font-size:13px;cursor:pointer}.profile-editor :focus-visible{outline:2px solid var(--focus-ring);outline-offset:3px}.profile-editor summary{font-size:13px;cursor:pointer;padding:12px 0}@media(min-width:1280px) and (min-height:640px){.profile-sections{position:sticky;top:0;z-index:2;margin-top:-12px;padding-top:12px;background:var(--bg-surface)}}
.profile-preview{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:16px 0;font-size:13px;color:var(--text-secondary)}.profile-preview button{display:flex;gap:7px;align-items:center}.profile-preview button:disabled{opacity:.55;cursor:not-allowed}.profile-section audio{display:block;width:100%;max-width:420px;margin:8px 0 16px}
.profile-quota-summary{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:12px 0;padding:10px 12px;border:1px solid var(--border-default);border-radius:var(--radius-sm);background:var(--bg-surface-elevated)}.profile-quota-summary-text{display:flex;flex-direction:column;gap:2px;font-size:12.5px;color:var(--text-secondary)}.profile-quota-summary-text strong{color:var(--text-primary);font-size:13px}.profile-quota-btn{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
@media(max-width:700px){.profile-grid{grid-template-columns:1fr}.profile-sections button{flex:1;justify-content:center}}
</style>
