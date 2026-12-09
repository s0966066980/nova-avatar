// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { composerDefaults, composerSettings } from '../conversationAttachments.js'
import { computed, reactive, ref, watch } from 'vue'

const runtime = reactive({
  llm: {
    model: '',
    base_url: '',
    provider: 'ollama',
    cloud_preset: 'gemini',
    key_configured: false,
    expected_env_var: 'NOVA_GEMINI_API_KEY',
    key_source: '',
    system_prompt: '',
    assistant_profile: { assistant_name: '', system_prompt: '', restriction_prompt: '', output_locale: 'zh-TW', enforce_output_locale: true, forbidden_self_names: [] },
    response_max_chars: 120,
    board_max_items: 8,
    semantic_wait_seconds: 0.5,
    reply_rules: { revision: 1, activation: '', speech: '', board: '' }
  },
  stage: {
    background_id: '',
    caption_max_chars: 120,
    idle_reset_seconds: 10,
    caption_x: 50,
    caption_y: 90,
    caption_width: 100,
    board_style: 'glass',
    board_width: 252,
    board_height: 300,
    board_transparency: 28,
    board_x: 100,
    board_y: 0,
    board_preset: 'tr',
    board_preview: false,
    board_open_x: 50,
    board_open_y: 8,
    mic_x: 50,
    mic_y: 62,
    mic_preset: 'custom',
    welcome_text: '',
    welcome_speak: false,
    recommended_prompts: []
  },
  avatar: {
    type: '',
    avatar_id: ''
  },
  video: {
    max_height: 0,
    height_options: [450, 540, 720, 960, 1280, 1920, 0],
    source_width: null,
    source_height: null,
    output_width: null,
    output_height: null
  },
  avatar_quality: {
    mouth_sharpen: 0.5,
    paste_interpolation: 'lanczos',
    musetalk: {
      bbox_shift: 0,
      extra_margin: 10,
      parsing_mode: 'jaw',
      left_cheek_width: 90,
      right_cheek_width: 90,
      upper_boundary_ratio: 0.5,
      expand: 1.5,
      mask_blur_ratio: 0.05
    }
  },
  engines: [],
  characters: [],
  session_count: 0,
  switching: false,
  ready: false,
  model_ready: false
})

const ollama = reactive({
  models: [],
  reachable: false,
  error: '',
  current: '',
  base_url: ''
})

const llamacpp = reactive({
  models: [],
  reachable: false,
  error: '',
  base_url: '',
  server_running: false,
  binary: ''
})

const cloud = reactive({
  presets: [],
  models: [],
  reachable: false,
  error: '',
  base_url: '',
  preset: 'gemini',
  key_configured: false,
  expected_env_var: 'NOVA_GEMINI_API_KEY',
  key_source: '',
  remote_models_by_preset: {}
})

const SILERO_ENGINE = {
  id: 'silero',
  label: 'Silero VAD',
  available: true,
  install: 'uv pip install "silero-vad>=5.1"'
}

const vad = reactive({
  supported: false,
  enabled: true,
  type: 'silero',
  threshold: 0.5,
  aggressiveness: 2,
  min_speech_ms: 250,
  min_silence_ms: 500,
  speech_pad_ms: 150,
  engines: [SILERO_ENGINE],
  asr_mode: 'server',
  effective: false
})

// 面板上正在編輯的值；啟用開關會立刻提交
const vadDraft = reactive({
  enabled: true,
  type: 'silero',
  threshold: 0.5,
  aggressiveness: 2,
  min_silence_ms: 500,
  asr_mode: 'server'
})

const speech = reactive({
  local_path_picker_available: true,
  stt: {
    type: 'whisper',
    model_size: 'base',
    language: 'zh',
    device: 'auto',
    engines: [],
    model_sizes: ['tiny', 'base', 'small', 'medium', 'large-v3'],
    models_by_engine: {
      whisper: ['tiny', 'base', 'small', 'medium', 'large-v3']
    },
    languages: ['zh', 'en', 'auto'],
    devices: ['auto', 'cpu', 'cuda']
  },
  tts: {
    type: 'edgetts',
    mode: 'auto',
    ref_file: 'zh-TW-HsiaoChenNeural',
    voice_zh_tw: 'zh-TW-HsiaoChenNeural',
    voice_en_us: 'en-US-JennyNeural',
    voice_ja_jp: 'ja-JP-NanamiNeural',
    voice_ko_kr: 'ko-KR-SunHiNeural',
    ref_text: '',
    tts_server: '',
    model: '',
    language: 'Chinese',
    speaker: 'Vivian',
    instruct: '',
    device: 'auto',
    speaking_rate: 1.0,
    engines: [],
    models: [],
    languages: [],
    speakers: [],
    edge_voices: [],
    edge_voices_zh_tw: [],
    edge_voices_en_us: [],
    edge_voices_ja_jp: [],
    edge_voices_ko_kr: [],
    google_credentials_ready: false,
    google_credentials_hint: '',
    google_credentials: null,
    google_voices_zh_tw: [],
    google_voices_en_us: [],
    google_voices_ja_jp: [],
    google_voices_ko_kr: [],
    google_voices_source: 'fallback',
    devices: ['auto', 'cpu', 'cuda']
  }
})

const defaultLocale = ref('zh-TW')
const previewingLocale = ref('')

const sttDraft = reactive({
  type: 'whisper',
  model_size: 'base',
  language: 'zh',
  device: 'auto'
})
const ttsDraft = reactive({
  type: 'edgetts',
  mode: 'auto',
  ref_file: 'zh-TW-HsiaoChenNeural',
  voice_zh_tw: 'zh-TW-HsiaoChenNeural',
  voice_en_us: 'en-US-JennyNeural',
  voice_ja_jp: 'ja-JP-NanamiNeural',
  voice_ko_kr: 'ko-KR-SunHiNeural',
  ref_text: '',
  tts_server: '',
  model: '',
  language: 'Chinese',
  speaker: 'Vivian',
  instruct: '',
  device: 'auto',
  speaking_rate: 1.0
})
const applyingStt = ref(false)
const applyingTts = ref(false)
const speechError = ref('')
const refreshingGoogleVoices = ref(false)
const googleVoicesError = ref('')

const selectedProvider = ref('ollama')
const selectedCloudPreset = ref('gemini')
const selectedCloudBaseUrl = ref('')

const loadingSettings = ref(false)
const loadingModels = ref(false)
const applyingLlm = ref(false)
const applyingAvatar = ref(false)
const applyingStage = ref(false)
const backgrounds = reactive({ items: [], archivedItems: [], background_id: '', loading: false, busy: false, error: '' })
const archivedCharacters = reactive({ items: [] })
const applyingVad = ref(false)
const comparingVad = ref(false)
const settingsError = ref('')
const modelsError = ref('')
const stageError = ref('')
const vadError = ref('')
const vadCompareError = ref('')
const vadCompareResult = ref(null)

const selectedEngine = ref('')
const selectedAvatarId = ref('')
const selectedLlm = ref('')
const selectedSystemPrompt = ref('')
const selectedRestrictionPrompt = ref('')
const selectedAssistantName = ref('')
const selectedOutputLocale = ref('zh-TW')
const selectedEnforceOutputLocale = ref(true)
const selectedForbiddenSelfNames = ref('')
const selectedResponseMaxChars = ref(120)
const selectedBoardMaxItems = ref(8)
const selectedSemanticWaitSeconds = ref(0.5)
const rulesDraft = reactive({ activation: '', speech: '', board: '' })
const rulesApplied = reactive({ revision: 1, activation: '', speech: '', board: '' })
const rulesDefaults = reactive({ revision: 1, activation: '', speech: '', board: '' })
const rulesLimits = reactive({ max_rule_chars: 12000, max_total_chars: 24000 })
const rulesLoading = ref(false)
const rulesSaving = ref(false)
const rulesError = ref('')
const rulesNotice = ref('')
const rulesDirty = computed(() => JSON.stringify(rulesDraft) !== JSON.stringify({
  activation: rulesApplied.activation,
  speech: rulesApplied.speech,
  board: rulesApplied.board
}))
const selectedStageCaptionMaxChars = ref(120)
const selectedStageIdleResetSeconds = ref(3)
const composerDraft = reactive({ ...composerDefaults })
const selectedCaptionX = ref(50)
const selectedCaptionY = ref(90)
const selectedCaptionWidth = ref(100)
const selectedBoardStyle = ref('glass')
const selectedBoardWidth = ref(252)
const selectedBoardHeight = ref(300)
const selectedBoardTransparency = ref(28)
const selectedBoardX = ref(100)
const selectedBoardY = ref(0)
const selectedBoardPreset = ref('tr')
const selectedBoardPreview = ref(false)
const isStageConfiguring = ref(false)
const selectedBoardOpenX = ref(50)
const selectedBoardOpenY = ref(8)
const selectedMicX = ref(50)
const selectedMicY = ref(62)
const selectedMicPreset = ref('custom')
const selectedWelcomeText = ref('')
const selectedWelcomeSpeak = ref(false)
const selectedRecommendedPrompts = ref([])

function normalizeRecommendedPrompts(list) {
  return (Array.isArray(list) ? list : [])
    .map((item) => String(item || '').trim())
    .filter(Boolean)
}

function addRecommendedPrompt() {
  if (selectedRecommendedPrompts.value.length >= 4) return
  selectedRecommendedPrompts.value = [...selectedRecommendedPrompts.value, '']
}

function removeRecommendedPrompt(index) {
  selectedRecommendedPrompts.value = selectedRecommendedPrompts.value.filter((_, idx) => idx !== index)
}
const BOARD_PRESETS = {
  tl: [0, 0],
  tc: [50, 0],
  tr: [100, 0],
  ml: [0, 50],
  mc: [50, 50],
  mr: [100, 50],
  bl: [0, 100],
  bc: [50, 100],
  br: [100, 100]
}

const responseLengthError = computed(() => {
  const value = Number(selectedResponseMaxChars.value)
  return !Number.isInteger(value) || value < 20 || value > 2000
})

const boardItemsError = computed(() => {
  const value = Number(selectedBoardMaxItems.value)
  return !Number.isInteger(value) || value < 1 || value > 12
})

const stageCaptionLengthError = computed(() => {
  const value = Number(selectedStageCaptionMaxChars.value)
  return !Number.isInteger(value) || value < 20 || value > 2000
})

const stageIdleResetError = computed(() => {
  const value = Number(selectedStageIdleResetSeconds.value)
  return !Number.isInteger(value) || value < 3 || value > 300
})

const stageWelcomeError = computed(() => selectedWelcomeText.value.trim().length > 500)

const stageRecommendedPromptsError = computed(() => {
  const cleaned = normalizeRecommendedPrompts(selectedRecommendedPrompts.value)
  return cleaned.length > 4 || cleaned.some((item) => item.length > 200)
})

const filteredCharacters = computed(() => {
  if (!selectedEngine.value) return runtime.characters
  return runtime.characters.filter((item) => item.type === selectedEngine.value)
})

const activeCloudPreset = computed(() => (
  cloud.presets.find((item) => item.id === selectedCloudPreset.value) || null
))

function buildPresetCloudModels(preset, remoteModels = []) {
  const seen = new Set()
  const items = []
  const recommended = preset?.recommended_models || []
  for (const name of recommended) {
    const clean = String(name || '').trim()
    if (!clean || seen.has(clean)) continue
    seen.add(clean)
    items.push({ name: clean, size: null, size_label: '推薦', family: '', parameter_size: '', recommended: true })
  }
  for (const item of remoteModels || []) {
    const clean = String(item?.name || '').trim()
    if (!clean || seen.has(clean)) continue
    seen.add(clean)
    items.push({ ...item, recommended: false })
  }
  return items
}

const currentProviderModels = computed(() => {
  if (selectedProvider.value === 'llamacpp') return llamacpp.models
  if (selectedProvider.value === 'openai') return cloud.models
  return ollama.models
})

const promptDirty = computed(() => (
  selectedSystemPrompt.value !== (runtime.llm.system_prompt || '') ||
  selectedRestrictionPrompt.value !== (runtime.llm.assistant_profile?.restriction_prompt || '') ||
  selectedAssistantName.value !== (runtime.llm.assistant_profile?.assistant_name || '') ||
  selectedOutputLocale.value !== (runtime.llm.assistant_profile?.output_locale || 'zh-TW') ||
  Boolean(selectedEnforceOutputLocale.value) !== Boolean(runtime.llm.assistant_profile?.enforce_output_locale ?? true) ||
  selectedForbiddenSelfNames.value !== (runtime.llm.assistant_profile?.forbidden_self_names || []).join('\n')
))

function normalizeBaseUrl(url) {
  return String(url || '').trim().replace(/\/+$/, '')
}

const llmDirty = computed(() => {
  if (!selectedLlm.value || responseLengthError.value || boardItemsError.value) return false
  if (selectedProvider.value === 'openai') {
    if (!normalizeBaseUrl(selectedCloudBaseUrl.value)) return false
    if (normalizeBaseUrl(selectedCloudBaseUrl.value) !== normalizeBaseUrl(runtime.llm.base_url)) {
      return true
    }
  }
  return (
    selectedProvider.value !== runtime.llm.provider ||
    selectedLlm.value !== runtime.llm.model ||
    Number(selectedResponseMaxChars.value) !== Number(runtime.llm.response_max_chars || 120) ||
    Number(selectedBoardMaxItems.value) !== Number(runtime.llm.board_max_items || 8) ||
    Number(selectedSemanticWaitSeconds.value) !== Number(runtime.llm.semantic_wait_seconds || 0.5)
  )
})

const boardSizeError = computed(() => {
  const width = Number(selectedBoardWidth.value)
  const height = Number(selectedBoardHeight.value)
  const transparency = Number(selectedBoardTransparency.value)
  const x = Number(selectedBoardX.value)
  const y = Number(selectedBoardY.value)
  const captionX = Number(selectedCaptionX.value)
  const captionY = Number(selectedCaptionY.value)
  const captionWidth = Number(selectedCaptionWidth.value)
  return (
    !Number.isInteger(width) || width < 200 || width > 720 ||
    !Number.isInteger(height) || height < 180 || height > 720 ||
    !Number.isInteger(transparency) || transparency < 0 || transparency > 100 ||
    !Number.isInteger(x) || x < 0 || x > 100 ||
    !Number.isInteger(y) || y < 0 || y > 100 ||
    !Number.isInteger(captionX) || captionX < 0 || captionX > 100 ||
    !Number.isInteger(captionY) || captionY < 0 || captionY > 100 ||
    !Number.isInteger(captionWidth) || captionWidth < 40 || captionWidth > 100
  )
})

const stageDirty = computed(() => (
  !stageCaptionLengthError.value &&
  !stageIdleResetError.value &&
  !stageWelcomeError.value &&
  !stageRecommendedPromptsError.value &&
  !boardSizeError.value &&
  (
    Object.keys(composerDefaults).some(key => composerDraft[key] !== (runtime.stage[key] ?? composerDefaults[key])) ||
    Number(selectedStageCaptionMaxChars.value) !== Number(runtime.stage.caption_max_chars || 120) ||
    Number(selectedStageIdleResetSeconds.value) !== Number(runtime.stage.idle_reset_seconds || 10) ||
    Number(selectedCaptionX.value) !== Number(runtime.stage.caption_x ?? 50) ||
    Number(selectedCaptionY.value) !== Number(runtime.stage.caption_y ?? 90) ||
    Number(selectedCaptionWidth.value) !== Number(runtime.stage.caption_width ?? 100) ||
    selectedBoardStyle.value !== (runtime.stage.board_style || 'glass') ||
    Number(selectedBoardWidth.value) !== Number(runtime.stage.board_width || 252) ||
    Number(selectedBoardHeight.value) !== Number(runtime.stage.board_height || 300) ||
    Number(selectedBoardTransparency.value) !== Number(runtime.stage.board_transparency || 28) ||
    Number(selectedBoardX.value) !== Number(runtime.stage.board_x || 100) ||
    Number(selectedBoardY.value) !== Number(runtime.stage.board_y || 0) ||
    selectedBoardPreset.value !== (runtime.stage.board_preset || 'tr') ||
    Boolean(selectedBoardPreview.value) !== Boolean(runtime.stage.board_preview) ||
    Number(selectedBoardOpenX.value) !== Number(runtime.stage.board_open_x ?? 50) ||
    Number(selectedBoardOpenY.value) !== Number(runtime.stage.board_open_y ?? 8) ||
    Number(selectedMicX.value) !== Number(runtime.stage.mic_x ?? 50) ||
    Number(selectedMicY.value) !== Number(runtime.stage.mic_y ?? 62) ||
    selectedMicPreset.value !== (runtime.stage.mic_preset || 'custom') ||
    selectedWelcomeText.value.trim() !== String(runtime.stage.welcome_text || '').trim() ||
    Boolean(selectedWelcomeSpeak.value) !== Boolean(runtime.stage.welcome_speak) ||
    JSON.stringify(normalizeRecommendedPrompts(selectedRecommendedPrompts.value)) !== JSON.stringify(normalizeRecommendedPrompts(runtime.stage.recommended_prompts))
  )
))

const avatarDirty = computed(() => {
  const changed = (
    selectedEngine.value !== runtime.avatar.type ||
    selectedAvatarId.value !== runtime.avatar.avatar_id
  )
  return changed || !runtime.model_ready
})

const vadDirty = computed(() => {
  return (
    vadDraft.enabled !== vad.enabled ||
    vadDraft.type !== vad.type ||
    Number(vadDraft.threshold) !== Number(vad.threshold) ||
    Number(vadDraft.aggressiveness) !== Number(vad.aggressiveness) ||
    Number(vadDraft.min_silence_ms) !== Number(vad.min_silence_ms) ||
    vadDraft.asr_mode !== vad.asr_mode
  )
})

const sttDirty = computed(() => (
  sttDraft.type !== speech.stt.type ||
  sttDraft.model_size !== speech.stt.model_size ||
  sttDraft.language !== speech.stt.language ||
  sttDraft.device !== speech.stt.device
))

const ttsDirty = computed(() => (
  ttsDraft.type !== speech.tts.type ||
  ttsDraft.mode !== speech.tts.mode ||
  ttsDraft.ref_file !== speech.tts.ref_file ||
  LOCALE_VOICE_CONFIGS.some((cfg) => ttsDraft[cfg.voiceField] !== speech.tts[cfg.voiceField]) ||
  ttsDraft.ref_text !== speech.tts.ref_text ||
  ttsDraft.tts_server !== speech.tts.tts_server ||
  ttsDraft.model !== speech.tts.model ||
  ttsDraft.language !== speech.tts.language ||
  ttsDraft.speaker !== speech.tts.speaker ||
  ttsDraft.instruct !== speech.tts.instruct ||
  ttsDraft.device !== speech.tts.device ||
  Number(ttsDraft.speaking_rate ?? 1.0) !== Number(speech.tts.speaking_rate ?? 1.0)
))

const STT_ENGINE_FALLBACK = [
  { id: 'whisper', label: 'Whisper' }
]

const EDGE_VOICES_FALLBACK = {
  'zh-TW': [
    { id: 'zh-TW-HsiaoChenNeural', name: 'HsiaoChen', label: '曉臻 HsiaoChen（女聲）', gender: 'female', locale: 'zh-TW' },
    { id: 'zh-TW-HsiaoYuNeural', name: 'HsiaoYu', label: '曉雨 HsiaoYu（女聲）', gender: 'female', locale: 'zh-TW' },
    { id: 'zh-TW-YunJheNeural', name: 'YunJhe', label: '雲哲 YunJhe（男聲）', gender: 'male', locale: 'zh-TW' }
  ],
  'en-US': [
    { id: 'en-US-JennyNeural', name: 'Jenny', label: 'Jenny（美式女聲）', gender: 'female', locale: 'en-US' },
    { id: 'en-US-AriaNeural', name: 'Aria', label: 'Aria（美式女聲）', gender: 'female', locale: 'en-US' },
    { id: 'en-US-GuyNeural', name: 'Guy', label: 'Guy（美式男聲）', gender: 'male', locale: 'en-US' }
  ],
  'ja-JP': [
    { id: 'ja-JP-NanamiNeural', name: 'Nanami', label: 'Nanami（日語女聲）', gender: 'female', locale: 'ja-JP' },
    { id: 'ja-JP-KeitaNeural', name: 'Keita', label: 'Keita（日語男聲）', gender: 'male', locale: 'ja-JP' }
  ],
  'ko-KR': [
    { id: 'ko-KR-SunHiNeural', name: 'SunHi', label: 'SunHi（韓語女聲）', gender: 'female', locale: 'ko-KR' },
    { id: 'ko-KR-InJoonNeural', name: 'InJoon', label: 'InJoon（韓語男聲）', gender: 'male', locale: 'ko-KR' },
    { id: 'ko-KR-HyunsuMultilingualNeural', name: 'HyunsuMultilingual', label: 'Hyunsu（韓語多語男聲）', gender: 'male', locale: 'ko-KR' }
  ]
}

const GOOGLE_VOICES_FALLBACK = {
  'zh-TW': [
    { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', locale: 'zh-TW', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'cmn-TW-Standard-B', name: 'cmn-TW-Standard-B', gender: 'male', locale: 'zh-TW', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'cmn-TW-Standard-C', name: 'cmn-TW-Standard-C', gender: 'male', locale: 'zh-TW', tier: 'standard', remaining_pct: 100, blocked: false }
  ],
  'en-US': [
    { id: 'en-US-Standard-C', name: 'en-US-Standard-C', gender: 'female', locale: 'en-US', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'en-US-Standard-A', name: 'en-US-Standard-A', gender: 'male', locale: 'en-US', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'en-US-Neural2-C', name: 'en-US-Neural2-C', gender: 'female', locale: 'en-US', tier: 'neural2', remaining_pct: 100, blocked: false }
  ],
  'ja-JP': [
    { id: 'ja-JP-Standard-A', name: 'ja-JP-Standard-A', gender: 'female', locale: 'ja-JP', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'ja-JP-Standard-B', name: 'ja-JP-Standard-B', gender: 'female', locale: 'ja-JP', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'ja-JP-Standard-C', name: 'ja-JP-Standard-C', gender: 'male', locale: 'ja-JP', tier: 'standard', remaining_pct: 100, blocked: false }
  ],
  'ko-KR': [
    { id: 'ko-KR-Standard-A', name: 'ko-KR-Standard-A', gender: 'female', locale: 'ko-KR', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'ko-KR-Standard-B', name: 'ko-KR-Standard-B', gender: 'female', locale: 'ko-KR', tier: 'standard', remaining_pct: 100, blocked: false },
    { id: 'ko-KR-Standard-C', name: 'ko-KR-Standard-C', gender: 'male', locale: 'ko-KR', tier: 'standard', remaining_pct: 100, blocked: false }
  ]
}

const MELOTTS_VOICES_FALLBACK = {
  'zh-TW': [
    { id: 'ZH', name: 'ZH', label: 'MeloTTS 中文（ZH）', gender: 'female', locale: 'zh-TW' }
  ],
  'en-US': [
    { id: 'EN-US', name: 'EN-US', label: 'MeloTTS 美式英語（EN-US）', gender: 'female', locale: 'en-US' },
    { id: 'EN-BR', name: 'EN-BR', label: 'MeloTTS 英式英語（EN-BR）', gender: 'female', locale: 'en-US' },
    { id: 'EN-AU', name: 'EN-AU', label: 'MeloTTS 澳式英語（EN-AU）', gender: 'female', locale: 'en-US' },
    { id: 'EN-Default', name: 'EN-Default', label: 'MeloTTS 預設英語（EN-Default）', gender: 'female', locale: 'en-US' }
  ],
  'ja-JP': [
    { id: 'JP', name: 'JP', label: 'MeloTTS 日語（JP）', gender: 'female', locale: 'ja-JP' }
  ],
  'ko-KR': [
    { id: 'KR', name: 'KR', label: 'MeloTTS 韓語（KR）', gender: 'female', locale: 'ko-KR' }
  ]
}

const LOCALE_VOICE_CONFIGS = [
  {
    code: 'zh-TW',
    label: '繁體中文',
    edgeLabel: '中文語音設定 (zh-TW)',
    googleLabel: '中文語音設定 (cmn-TW)',
    meloLabel: '中文語音設定 (MeloTTS ZH)',
    edgeHint: '當前繁體中文模式使用的播音聲線',
    googleHint: '依目前額度狀態顯示模型階級與剩餘免費百分比；停用階級無法選用。',
    meloHint: '本機離線繁中語音（自動轉簡體分詞合成）',
    voiceField: 'voice_zh_tw',
    draftModelField: 'ref_file',
    edgePrefix: 'zh-TW-',
    googlePrefix: 'cmn-TW-',
    edgeKey: 'edge_voices_zh_tw',
    googleKey: 'google_voices_zh_tw',
    refreshKey: 'zh_tw',
    defaultEdgeVoice: 'zh-TW-HsiaoChenNeural',
    defaultGoogleVoice: 'cmn-TW-Standard-A',
    defaultMeloVoice: 'ZH'
  },
  {
    code: 'en-US',
    label: 'English',
    edgeLabel: '英文語音設定 (en-US)',
    googleLabel: '英文語音設定 (en-US)',
    meloLabel: '英文語音設定 (MeloTTS EN)',
    edgeHint: '當前英文模式使用的播音聲線',
    googleHint: '英文對話模式使用之 Google Cloud TTS 聲線',
    meloHint: '本機離線英語語音（支援美/英/澳口音）',
    voiceField: 'voice_en_us',
    draftModelField: 'voice_en_us',
    edgePrefix: 'en-US-',
    googlePrefix: 'en-US-',
    edgeKey: 'edge_voices_en_us',
    googleKey: 'google_voices_en_us',
    refreshKey: 'en_us',
    defaultEdgeVoice: 'en-US-JennyNeural',
    defaultGoogleVoice: 'en-US-Standard-C',
    defaultMeloVoice: 'EN-US'
  },
  {
    code: 'ja-JP',
    label: '日本語',
    edgeLabel: '日文語音設定 (ja-JP)',
    googleLabel: '日文語音設定 (ja-JP)',
    meloLabel: '日文語音設定 (MeloTTS JP)',
    edgeHint: '當前日文模式使用的播音聲線',
    googleHint: '日文對話模式使用之 Google Cloud TTS 聲線',
    meloHint: '本機離線日語語音',
    voiceField: 'voice_ja_jp',
    draftModelField: 'voice_ja_jp',
    edgePrefix: 'ja-JP-',
    googlePrefix: 'ja-JP-',
    edgeKey: 'edge_voices_ja_jp',
    googleKey: 'google_voices_ja_jp',
    refreshKey: 'ja_jp',
    defaultEdgeVoice: 'ja-JP-NanamiNeural',
    defaultGoogleVoice: 'ja-JP-Standard-A',
    defaultMeloVoice: 'JP'
  },
  {
    code: 'ko-KR',
    label: '한국어',
    edgeLabel: '韓文語音設定 (ko-KR)',
    googleLabel: '韓文語音設定 (ko-KR)',
    meloLabel: '韓文語音設定 (MeloTTS KR)',
    edgeHint: '當前韓文模式使用的播音聲線',
    googleHint: '韓文對話模式使用之 Google Cloud TTS 聲線',
    meloHint: '本機離線韓語語音',
    voiceField: 'voice_ko_kr',
    draftModelField: 'voice_ko_kr',
    edgePrefix: 'ko-KR-',
    googlePrefix: 'ko-KR-',
    edgeKey: 'edge_voices_ko_kr',
    googleKey: 'google_voices_ko_kr',
    refreshKey: 'ko_kr',
    defaultEdgeVoice: 'ko-KR-SunHiNeural',
    defaultGoogleVoice: 'ko-KR-Standard-A',
    defaultMeloVoice: 'KR'
  }
]

const sttEngineOptions = computed(() => {
  const available = Array.isArray(speech.stt.engines) && speech.stt.engines.length
    ? speech.stt.engines
    : STT_ENGINE_FALLBACK
  return available.some((engine) => engine.id === sttDraft.type)
    ? available
    : [{ id: sttDraft.type, label: sttDraft.type }, ...available]
})

const sttModelOptions = computed(() => (
  speech.stt.models_by_engine?.[sttDraft.type] || speech.stt.model_sizes || []
))

function buildEdgeVoiceOptions(rawList, fallbackList, selectedVoice, prefix) {
  const fromRaw = Array.isArray(rawList) && rawList.length
    ? rawList
    : (Array.isArray(speech.tts.edge_voices) && speech.tts.edge_voices.length
        ? speech.tts.edge_voices.filter((v) => String(v.id || '').startsWith(prefix))
        : fallbackList)
  const available = fromRaw.length ? fromRaw : fallbackList
  const selected = selectedVoice
  if (!selected || available.some((voice) => voice.id === selected)) return available
  return [{ id: selected, name: selected, label: selected }, ...available]
}

function buildGoogleVoiceOptions(rawList, fallbackList, selectedVoice, prefix) {
  const usable = (Array.isArray(rawList) ? rawList : []).filter((voice) => {
    const id = String(voice?.id || voice?.name || '').trim()
    return id.startsWith(prefix) && !id.endsWith('Neural')
  })
  const source = usable.length ? usable : fallbackList
  const selected = String(selectedVoice || '').trim()
  if (!selected || !selected.startsWith(prefix) || selected.endsWith('Neural') || source.some((voice) => voice.id === selected)) {
    return source
  }
  return [{ id: selected, name: selected, label: selected, gender: 'neutral' }, ...source]
}

const edgeOptionsByLocale = computed(() => Object.fromEntries(
  LOCALE_VOICE_CONFIGS.map((cfg) => [
    cfg.code,
    buildEdgeVoiceOptions(speech.tts[cfg.edgeKey], EDGE_VOICES_FALLBACK[cfg.code], ttsDraft[cfg.draftModelField], cfg.edgePrefix)
  ])
))

const googleOptionsByLocale = computed(() => Object.fromEntries(
  LOCALE_VOICE_CONFIGS.map((cfg) => [
    cfg.code,
    buildGoogleVoiceOptions(speech.tts[cfg.googleKey], GOOGLE_VOICES_FALLBACK[cfg.code], ttsDraft[cfg.draftModelField], cfg.googlePrefix)
  ])
))

const meloOptionsByLocale = computed(() => Object.fromEntries(
  LOCALE_VOICE_CONFIGS.map((cfg) => [
    cfg.code,
    (speech.tts.melotts_voices_by_locale?.[cfg.code]?.length
      ? speech.tts.melotts_voices_by_locale[cfg.code]
      : MELOTTS_VOICES_FALLBACK[cfg.code] || [])
  ])
))

const edgeVoiceOptions = computed(() => edgeOptionsByLocale.value['zh-TW'])
const edgeEnVoiceOptions = computed(() => edgeOptionsByLocale.value['en-US'])
const googleZhVoiceOptions = computed(() => googleOptionsByLocale.value['zh-TW'])
const googleEnVoiceOptions = computed(() => googleOptionsByLocale.value['en-US'])

const ttsLocaleVoiceRows = computed(() => {
  const isGoogle = ttsDraft.type === 'googletts'
  const isMelo = ttsDraft.type === 'melotts'
  const optionsMap = isGoogle
    ? googleOptionsByLocale.value
    : (isMelo ? meloOptionsByLocale.value : edgeOptionsByLocale.value)
  return LOCALE_VOICE_CONFIGS.map((cfg) => ({
    code: cfg.code,
    label: isGoogle ? cfg.googleLabel : (isMelo ? cfg.meloLabel : cfg.edgeLabel),
    hint: isGoogle ? cfg.googleHint : (isMelo ? cfg.meloHint : cfg.edgeHint),
    voiceField: cfg.voiceField,
    draftModelField: cfg.draftModelField,
    options: optionsMap[cfg.code] || [],
    isPrimaryRefresh: isGoogle && cfg.code === 'zh-TW'
  }))
})

watch(() => sttDraft.type, () => {
  if (sttModelOptions.value.length && !sttModelOptions.value.includes(sttDraft.model_size)) {
    sttDraft.model_size = sttModelOptions.value[0]
  }
})

function pickDefaultVoice(options) {
  return options[0]?.id || ''
}

watch(() => ttsDraft.type, (type) => {
  if (type === speech.tts.type && ttsDraft.ref_file === speech.tts.ref_file) {
    return
  }
  if (type !== 'edgetts' && type !== 'googletts' && type !== 'melotts') return
  const isGoogle = type === 'googletts'
  const isMelo = type === 'melotts'
  const optionsMap = isGoogle
    ? googleOptionsByLocale.value
    : (isMelo ? meloOptionsByLocale.value : edgeOptionsByLocale.value)
  for (const cfg of LOCALE_VOICE_CONFIGS) {
    const list = optionsMap[cfg.code] || []
    const current = ttsDraft[cfg.draftModelField]
    if (isMelo) {
      if (list.length && !list.some((voice) => voice.id === current)) {
        const picked = pickDefaultVoice(list)
        ttsDraft[cfg.draftModelField] = picked
        ttsDraft[cfg.voiceField] = picked
      }
      continue
    }
    const prefix = isGoogle ? cfg.googlePrefix : cfg.edgePrefix
    if (list.length && !list.some((voice) => voice.id === current && String(voice.id).startsWith(prefix))) {
      const picked = pickDefaultVoice(list)
      ttsDraft[cfg.draftModelField] = picked
      ttsDraft[cfg.voiceField] = picked
    }
  }
})

const selectedVadEngine = computed(() => {
  return vad.engines.find((item) => item.id === vadDraft.type) || null
})

const selectedEngineInfo = computed(() => {
  return runtime.engines.find((item) => item.id === selectedEngine.value) || null
})

const QUALITY_DEFAULTS = {
  mouth_sharpen: 0.5,
  paste_interpolation: 'lanczos',
  musetalk: {
    bbox_shift: 0,
    extra_margin: 10,
    parsing_mode: 'jaw',
    left_cheek_width: 90,
    right_cheek_width: 90,
    upper_boundary_ratio: 0.5,
    expand: 1.5,
    mask_blur_ratio: 0.05
  }
}

function mergeQuality(raw) {
  const value = raw || {}
  return {
    mouth_sharpen: Number(value.mouth_sharpen ?? QUALITY_DEFAULTS.mouth_sharpen),
    paste_interpolation: value.paste_interpolation || QUALITY_DEFAULTS.paste_interpolation,
    musetalk: { ...QUALITY_DEFAULTS.musetalk, ...(value.musetalk || {}) }
  }
}

const qualityDraft = reactive(mergeQuality())
const applyingQuality = ref(false)
const qualityError = ref('')

const selectedOutputHeight = ref(0)
const applyingVideo = ref(false)
const videoError = ref('')
const videoDirty = computed(() => selectedOutputHeight.value !== runtime.video.max_height)
const outputHeightOptions = computed(() => {
  const values = [...runtime.video.height_options]
  for (const height of [runtime.video.max_height, selectedOutputHeight.value]) {
    if (!values.includes(height)) values.unshift(height)
  }
  return values
})
const outputDimensions = computed(() => {
  const { source_width: width, source_height: height } = runtime.video
  if (!width || !height) return ''
  const limit = selectedOutputHeight.value
  if (!limit || limit >= height) return `${width} × ${height}`
  const outputHeight = Math.max(2, Math.floor(limit / 2) * 2)
  const outputWidth = Math.max(2, Math.floor(Math.round(width * outputHeight / height) / 2) * 2)
  return `${outputWidth} × ${outputHeight}`
})

function assignQualityDraft(value) {
  const merged = mergeQuality(value)
  qualityDraft.mouth_sharpen = merged.mouth_sharpen
  qualityDraft.paste_interpolation = merged.paste_interpolation
  Object.assign(qualityDraft.musetalk, merged.musetalk)
}

const qualityDirty = computed(() => (
  JSON.stringify(mergeQuality(qualityDraft)) !== JSON.stringify(mergeQuality(runtime.avatar_quality))
))

async function parseJson(response) {
  let data = {}
  try {
    data = await response.json()
  } catch (error) {
    if (response.status === 404) {
      throw new Error('後端尚未更新設定介面，請重啟後端與前端服務')
    }
    throw error
  }
  if (!response.ok || data.code !== 0) {
    const message = data.msg || (
      response.status === 404
        ? '後端尚未更新設定介面，請重啟後端與前端服務'
        : `HTTP ${response.status}`
    )
    const error = new Error(message)
    error.status = response.status
    error.payload = data
    throw error
  }
  return data.data
}

function applyVadSnapshot(data) {
  if (!data) return
  Object.assign(vad, data)
  vad.type = 'silero'
  vad.engines = [SILERO_ENGINE]
  vadDraft.enabled = Boolean(data.enabled)
  vadDraft.type = 'silero'
  vadDraft.threshold = Number(data.threshold ?? 0.5)
  vadDraft.aggressiveness = Number(data.aggressiveness ?? 2)
  vadDraft.min_silence_ms = Number(data.min_silence_ms ?? 500)
  vadDraft.asr_mode = data.asr_mode || 'browser'
}

function applySpeechSnapshot(data) {
  if (!data) return
  if (typeof data.local_path_picker_available === 'boolean') {
    speech.local_path_picker_available = data.local_path_picker_available
  }
  if (data.stt) {
    Object.assign(speech.stt, data.stt)
    Object.assign(sttDraft, {
      type: data.stt.type,
      model_size: data.stt.model_size,
      language: data.stt.language,
      device: data.stt.device
    })
  }
  if (data.tts) {
    Object.assign(speech.tts, data.tts)
    const isGoogle = data.tts.type === 'googletts'
    const isMelo = data.tts.type === 'melotts'
    const resolvedVoices = {}
    for (const cfg of LOCALE_VOICE_CONFIGS) {
      const prefix = isGoogle ? cfg.googlePrefix : cfg.edgePrefix
      const fallback = isGoogle ? cfg.defaultGoogleVoice : (isMelo ? cfg.defaultMeloVoice : cfg.defaultEdgeVoice)
      const fromData = data.tts[cfg.voiceField]
      const fromRef = !isMelo && String(data.tts.ref_file || '').startsWith(prefix) ? data.tts.ref_file : ''
      const fromPrev = !isMelo && String(speech.tts[cfg.voiceField] || '').startsWith(prefix) ? speech.tts[cfg.voiceField] : ''
      const voice = fromData || fromRef || fromPrev || fallback
      resolvedVoices[cfg.voiceField] = voice
      speech.tts[cfg.voiceField] = voice
      if (Array.isArray(data.tts[cfg.googleKey])) {
        speech.tts[cfg.googleKey] = data.tts[cfg.googleKey]
      }
      if (Array.isArray(data.tts[cfg.edgeKey])) {
        speech.tts[cfg.edgeKey] = data.tts[cfg.edgeKey]
      }
    }
    speech.tts.mode = data.tts.mode || 'auto'
    speech.tts.language = data.tts.language || 'Chinese'
    speech.tts.speaking_rate = Number(data.tts.speaking_rate ?? 1.0)
    Object.assign(ttsDraft, {
      type: data.tts.type,
      mode: data.tts.mode || 'auto',
      ref_file: data.tts.ref_file || '',
      ...resolvedVoices,
      ref_text: data.tts.ref_text || '',
      tts_server: data.tts.tts_server || '',
      model: data.tts.model || '',
      language: data.tts.language || 'Chinese',
      speaker: data.tts.speaker || 'Vivian',
      instruct: data.tts.instruct || '',
      device: data.tts.device || 'auto',
      speaking_rate: Number(data.tts.speaking_rate ?? 1.0)
    })
    if (isGoogle) {
      const rawRef = String(data.tts.ref_file || '').trim()
      if (!LOCALE_VOICE_CONFIGS.some((cfg) => rawRef.startsWith(cfg.googlePrefix))) {
        speech.tts.ref_file = resolvedVoices.voice_zh_tw
        ttsDraft.ref_file = resolvedVoices.voice_zh_tw
      }
    }
  }
}

async function refreshGoogleTtsVoices() {
  refreshingGoogleVoices.value = true
  googleVoicesError.value = ''
  try {
    const data = await parseJson(await fetch('/api/tts/google/voices/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    }))
    for (const cfg of LOCALE_VOICE_CONFIGS) {
      const list = data[cfg.refreshKey] || data.voices?.[cfg.code]
      if (Array.isArray(list)) {
        speech.tts[cfg.googleKey] = list
      }
    }
    if (data.source) speech.tts.google_voices_source = data.source
    if (data.credentials) {
      speech.tts.google_credentials = data.credentials
      speech.tts.google_credentials_ready = Boolean(data.credentials.ready)
    }
    return data
  } catch (error) {
    googleVoicesError.value = error.message
    throw error
  } finally {
    refreshingGoogleVoices.value = false
  }
}

async function syncConversationVoiceDefaults() {
  try {
    const res = await fetch('/api/conversations', { cache: 'no-store' })
    const json = await res.json()
    if (res.ok && json.code === 0 && json.data?.defaults) {
      const defs = json.data.defaults
      if (defs.locale && LOCALE_VOICE_CONFIGS.some((cfg) => cfg.code === defs.locale)) {
        defaultLocale.value = defs.locale
      }
      if (ttsDraft.type === 'googletts' && json.data?.voices) {
        for (const cfg of LOCALE_VOICE_CONFIGS) {
          if (Array.isArray(json.data.voices[cfg.code]) && !speech.tts[cfg.googleKey].length) {
            speech.tts[cfg.googleKey] = json.data.voices[cfg.code]
          }
        }
      }
      for (const cfg of LOCALE_VOICE_CONFIGS) {
        const val = defs[cfg.voiceField]
        if (!val) continue
        speech.tts[cfg.voiceField] = val
        ttsDraft[cfg.voiceField] = val
        if (cfg.code === 'zh-TW' && (ttsDraft.type === 'edgetts' || ttsDraft.type === 'googletts' || ttsDraft.type === 'melotts')) {
          speech.tts.ref_file = val
          ttsDraft.ref_file = val
        }
      }
    }
  } catch (_) {}
}

async function saveDefaultLocale(locale) {
  const target = LOCALE_VOICE_CONFIGS.some((cfg) => cfg.code === locale) ? locale : 'zh-TW'
  const data = await parseJson(await fetch('/api/conversations/defaults', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ locale: target })
  }))
  defaultLocale.value = data?.locale || target
  return data
}

async function previewLocaleVoice(locale) {
  const cfg = LOCALE_VOICE_CONFIGS.find((item) => item.code === locale)
  if (!cfg) return null
  const voiceId = String(ttsDraft[cfg.draftModelField] || ttsDraft[cfg.voiceField] || '').trim()
  if (!voiceId) return null
  previewingLocale.value = locale
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        type: ttsDraft.type,
        ref_file: voiceId,
        speaking_rate: ttsDraft.speaking_rate,
        preview_only: true
      })
    }))
    if (data.preview_audio && typeof Audio !== 'undefined') {
      const preview = new Audio(data.preview_audio)
      await preview.play()
    }
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  } finally {
    previewingLocale.value = ''
  }
}

async function loadSpeechSettings() {
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech'))
    applySpeechSnapshot(data)
    await syncConversationVoiceDefaults()
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  }
}

async function applySttSettings() {
  applyingStt.value = true
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech/stt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(sttDraft)
    }))
    applySpeechSnapshot({ stt: data })
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  } finally {
    applyingStt.value = false
  }
}

async function applyTtsSettings() {
  applyingTts.value = true
  speechError.value = ''
  try {
    if (ttsDraft.type === 'edgetts' && String(ttsDraft.ref_file || '').startsWith('zh-TW-')) {
      ttsDraft.voice_zh_tw = ttsDraft.ref_file
    }
    if (ttsDraft.type === 'googletts' && String(ttsDraft.ref_file || '').startsWith('cmn-TW-')) {
      ttsDraft.voice_zh_tw = ttsDraft.ref_file
    }
    if (ttsDraft.type === 'melotts' && MELOTTS_VOICES_FALLBACK['zh-TW'].some((v) => v.id === ttsDraft.ref_file)) {
      ttsDraft.voice_zh_tw = ttsDraft.ref_file
    }
    const data = await parseJson(await fetch('/api/speech/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ttsDraft)
    }))
    const voicePayload = {
      voice_zh_tw: ttsDraft.voice_zh_tw || ttsDraft.ref_file,
      voice_en_us: ttsDraft.voice_en_us,
      voice_ja_jp: ttsDraft.voice_ja_jp,
      voice_ko_kr: ttsDraft.voice_ko_kr
    }
    if (ttsDraft.type === 'edgetts' || ttsDraft.type === 'googletts' || ttsDraft.type === 'melotts') {
      try {
        await fetch('/api/conversations/defaults', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            locale: defaultLocale.value,
            ...voicePayload
          })
        })
      } catch (_) {}
    }
    applySpeechSnapshot({ tts: { ...data, ...voicePayload } })
    if (data.preview_audio) {
      const preview = new Audio(data.preview_audio)
      await preview.play()
    }
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  } finally {
    applyingTts.value = false
  }
}

async function loadVadSettings() {
  vadError.value = ''
  try {
    const data = await parseJson(await fetch('/api/vad'))
    applyVadSnapshot(data)
    return data
  } catch (error) {
    vadError.value = error.message
    throw error
  }
}

async function compareVadEngines(file) {
  comparingVad.value = true
  vadCompareError.value = ''
  vadCompareResult.value = null
  try {
    const form = new FormData()
    form.append('file', file)
    const data = await parseJson(await fetch('/api/vad/compare', {
      method: 'POST',
      body: form
    }))
    vadCompareResult.value = data
    return data
  } catch (error) {
    vadCompareError.value = error.message
    throw error
  } finally {
    comparingVad.value = false
  }
}

async function applyVadSettings() {
  applyingVad.value = true
  vadError.value = ''
  try {
    const data = await parseJson(await fetch('/api/vad', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enabled: vadDraft.enabled,
        type: 'silero',
        threshold: Number(vadDraft.threshold),
        aggressiveness: Number(vadDraft.aggressiveness),
        min_silence_ms: Number(vadDraft.min_silence_ms),
        asr_mode: vadDraft.enabled ? 'server' : 'browser'
      })
    }))
    applyVadSnapshot(data)
    if (data.warmup_error) {
      vadError.value = data.warmup_error
    }
    return data
  } catch (error) {
    vadError.value = error.message
    throw error
  } finally {
    applyingVad.value = false
  }
}

async function applyVideoSettings() {
  applyingVideo.value = true
  videoError.value = ''
  try {
    const data = await parseJson(await fetch('/api/avatar/output', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_height: selectedOutputHeight.value })
    }))
    Object.assign(runtime.video, data)
    selectedOutputHeight.value = data.max_height
    return data
  } catch (error) {
    videoError.value = error.message
    throw error
  } finally {
    applyingVideo.value = false
  }
}

async function applyMouthQuality() {
  applyingQuality.value = true
  qualityError.value = ''
  try {
    const data = await parseJson(await fetch('/api/avatar/quality', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(mergeQuality(qualityDraft))
    }))
    runtime.avatar_quality = mergeQuality(data)
    assignQualityDraft(data)
    return data
  } catch (error) {
    qualityError.value = error.message
    throw error
  } finally {
    applyingQuality.value = false
  }
}

function applySnapshot(data) {
  runtime.llm = data.llm
  const snapshotRules = data.llm?.reply_rules
  if (snapshotRules) {
    Object.assign(rulesApplied, snapshotRules)
    Object.assign(rulesDraft, {
      activation: snapshotRules.activation || '',
      speech: snapshotRules.speech || '',
      board: snapshotRules.board || ''
    })
  }
  Object.assign(composerDraft, composerSettings(data.stage))
  runtime.stage = {
    ...composerSettings(data.stage),
    background_id: data.stage?.background_id || '',
    caption_max_chars: Number(data.stage?.caption_max_chars || 120),
    idle_reset_seconds: Number(data.stage?.idle_reset_seconds || 10),
    caption_x: Number(data.stage?.caption_x ?? 50),
    caption_y: Number(data.stage?.caption_y ?? 90),
    caption_width: Number(data.stage?.caption_width ?? 100),
    board_style: data.stage?.board_style || 'glass',
    board_width: Number(data.stage?.board_width || 252),
    board_height: Number(data.stage?.board_height || 300),
    board_transparency: Number(data.stage?.board_transparency ?? 28),
    board_x: Number(data.stage?.board_x ?? 100),
    board_y: Number(data.stage?.board_y ?? 0),
    board_preset: data.stage?.board_preset || 'tr',
    board_preview: Boolean(data.stage?.board_preview),
    board_open_x: Number(data.stage?.board_open_x ?? 50),
    board_open_y: Number(data.stage?.board_open_y ?? 8),
    mic_x: Number(data.stage?.mic_x ?? 50),
    mic_y: Number(data.stage?.mic_y ?? 62),
    mic_preset: data.stage?.mic_preset || 'custom',
    welcome_text: String(data.stage?.welcome_text || '').trim(),
    welcome_speak: Boolean(data.stage?.welcome_speak),
    recommended_prompts: normalizeRecommendedPrompts(data.stage?.recommended_prompts).slice(0, 4)
  }
  runtime.avatar = data.avatar
  Object.assign(runtime.video, data.video || {})
  selectedOutputHeight.value = runtime.video.max_height
  runtime.avatar_quality = mergeQuality(data.avatar_quality)
  assignQualityDraft(runtime.avatar_quality)
  runtime.engines = data.engines || []
  runtime.characters = data.characters || []
  runtime.session_count = data.session_count || 0
  runtime.switching = Boolean(data.switching)
  runtime.ready = Boolean(data.ready)
  runtime.model_ready = Boolean(data.model_ready)
  applyVadSnapshot(data.vad)
  applySpeechSnapshot(data.speech)
  selectedEngine.value = data.avatar?.type || ''
  selectedAvatarId.value = data.avatar?.avatar_id || ''
  selectedProvider.value = data.llm?.provider || selectedProvider.value || 'ollama'
  if (data.llm?.cloud_preset) {
    selectedCloudPreset.value = data.llm.cloud_preset
  }
  if (data.llm?.provider === 'openai' && data.llm?.base_url) {
    selectedCloudBaseUrl.value = data.llm.base_url
  }
  if (data.llm) {
    cloud.key_configured = Boolean(data.llm.key_configured)
    cloud.expected_env_var = data.llm.expected_env_var || cloud.expected_env_var
    cloud.key_source = data.llm.key_source || ''
  }
  if (!selectedLlm.value || selectedLlm.value === runtime.llm.model) {
    selectedLlm.value = data.llm?.model || ''
  }
  selectedSystemPrompt.value = data.llm?.system_prompt || ''
  selectedRestrictionPrompt.value = data.llm?.assistant_profile?.restriction_prompt || ''
  selectedAssistantName.value = data.llm?.assistant_profile?.assistant_name || ''
  selectedOutputLocale.value = data.llm?.assistant_profile?.output_locale || 'zh-TW'
  selectedEnforceOutputLocale.value = Boolean(data.llm?.assistant_profile?.enforce_output_locale ?? true)
  selectedForbiddenSelfNames.value = (data.llm?.assistant_profile?.forbidden_self_names || []).join('\n')
  selectedResponseMaxChars.value = Number(data.llm?.response_max_chars || 120)
  selectedBoardMaxItems.value = Number(data.llm?.board_max_items || 8)
  selectedSemanticWaitSeconds.value = Number(data.llm?.semantic_wait_seconds || 0.5)
  selectedStageCaptionMaxChars.value = runtime.stage.caption_max_chars
  selectedStageIdleResetSeconds.value = runtime.stage.idle_reset_seconds
  selectedCaptionX.value = runtime.stage.caption_x
  selectedCaptionY.value = runtime.stage.caption_y
  selectedCaptionWidth.value = runtime.stage.caption_width
  selectedBoardStyle.value = runtime.stage.board_style
  selectedBoardWidth.value = runtime.stage.board_width
  selectedBoardHeight.value = runtime.stage.board_height
  selectedBoardTransparency.value = runtime.stage.board_transparency
  selectedBoardX.value = runtime.stage.board_x
  selectedBoardY.value = runtime.stage.board_y
  selectedBoardPreset.value = runtime.stage.board_preset
  selectedBoardPreview.value = runtime.stage.board_preview
  selectedBoardOpenX.value = runtime.stage.board_open_x
  selectedBoardOpenY.value = runtime.stage.board_open_y
  selectedMicX.value = runtime.stage.mic_x
  selectedMicY.value = runtime.stage.mic_y
  selectedMicPreset.value = runtime.stage.mic_preset
  selectedWelcomeText.value = runtime.stage.welcome_text
  selectedWelcomeSpeak.value = runtime.stage.welcome_speak
  selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
}

async function loadRuntimeSettings(options = {}) {
  const includeReplyRules = options?.includeReplyRules !== false
  loadingSettings.value = true
  settingsError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings'))
    applySnapshot(data)
    const followUps = [syncConversationVoiceDefaults()]
    if (includeReplyRules) followUps.push(loadReplyRules())
    await Promise.all(followUps)
    return data
  } catch (error) {
    settingsError.value = error.message
    throw error
  } finally {
    loadingSettings.value = false
  }
}

async function loadReplyRules() {
  rulesLoading.value = true
  rulesError.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/rules'))
    Object.assign(rulesApplied, data.rules || {})
    runtime.llm.reply_rules = { ...rulesApplied }
    Object.assign(rulesDraft, {
      activation: data.rules?.activation || '',
      speech: data.rules?.speech || '',
      board: data.rules?.board || ''
    })
    Object.assign(rulesDefaults, data.defaults || {})
    Object.assign(rulesLimits, data.limits || {})
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesLoading.value = false
  }
}

function restoreDefaultRules() {
  rulesDraft.activation = rulesDefaults.activation || ''
  rulesDraft.speech = rulesDefaults.speech || ''
  rulesDraft.board = rulesDefaults.board || ''
  rulesNotice.value = '已回填預設規則，請按儲存並套用。'
}

async function applyReplyRules() {
  if (!rulesDirty.value) return rulesApplied
  rulesSaving.value = true
  rulesError.value = ''
  rulesNotice.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/rules', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_revision: rulesApplied.revision,
        rules: { ...rulesDraft }
      })
    }))
    Object.assign(rulesApplied, data.rules || {})
    runtime.llm.reply_rules = { ...rulesApplied }
    rulesNotice.value = '已套用，從下一輪生效。'
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesSaving.value = false
  }
}

async function applyLlmBehavior() {
  rulesSaving.value = true
  rulesError.value = ''
  rulesNotice.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/behavior', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_revision: rulesApplied.revision,
        assistant_profile: {
          assistant_name: selectedAssistantName.value,
          system_prompt: selectedSystemPrompt.value,
          restriction_prompt: selectedRestrictionPrompt.value,
          output_locale: selectedOutputLocale.value,
          enforce_output_locale: Boolean(selectedEnforceOutputLocale.value),
          forbidden_self_names: selectedForbiddenSelfNames.value.split('\n').map((value) => value.trim()).filter(Boolean)
        },
        rules: { ...rulesDraft }
      })
    }))
    runtime.llm.system_prompt = data.system_prompt
    runtime.llm.assistant_profile = data.assistant_profile
    Object.assign(rulesApplied, data.rules)
    runtime.llm.reply_rules = { ...rulesApplied }
    rulesNotice.value = '角色與規則已儲存，切換模型後繼續共用。'
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesSaving.value = false
  }
}

function applyProviderBlock(target, block) {
  target.models = block.models || []
  target.reachable = Boolean(block.reachable)
  target.error = block.error || ''
  target.base_url = block.base_url || ''
}

async function loadOllamaModels(options = {}) {
  loadingModels.value = true
  modelsError.value = ''
  try {
    const query = new URLSearchParams()
    const reqPreset = options?.preset || (selectedProvider.value === 'openai' ? selectedCloudPreset.value : '')
    const reqBaseUrl = options?.baseUrl ?? (selectedProvider.value === 'openai' ? selectedCloudBaseUrl.value : '')
    if (reqPreset) query.set('preset', reqPreset)
    if (reqBaseUrl) query.set('base_url', reqBaseUrl)
    const endpoint = query.toString() ? `/api/llm/models?${query.toString()}` : '/api/llm/models'
    const data = await parseJson(await fetch(endpoint))
    const current = data.current || {}
    const providers = data.providers || {}

    if (providers.ollama) {
      applyProviderBlock(ollama, providers.ollama)
    } else {
      applyProviderBlock(ollama, data)
    }
    ollama.current = current.model || runtime.llm.model

    if (providers.llamacpp) {
      applyProviderBlock(llamacpp, providers.llamacpp)
      llamacpp.server_running = Boolean(providers.llamacpp.server_running)
      llamacpp.binary = providers.llamacpp.binary || ''
    }

    if (providers.openai) {
      applyProviderBlock(cloud, providers.openai)
      cloud.presets = Array.isArray(providers.openai.presets) ? providers.openai.presets : cloud.presets
      cloud.preset = providers.openai.preset || cloud.preset
      cloud.key_configured = Boolean(providers.openai.key_configured)
      cloud.expected_env_var = providers.openai.expected_env_var || cloud.expected_env_var
      cloud.key_source = providers.openai.key_source || ''
      const remoteOnly = (providers.openai.models || []).filter((item) => !item.recommended)
      cloud.remote_models_by_preset[cloud.preset] = remoteOnly
      if (!selectedCloudPreset.value || (current.provider === 'openai' && !options?.preset)) {
        selectedCloudPreset.value = cloud.preset
      }
      if (!selectedCloudBaseUrl.value && providers.openai.base_url) {
        selectedCloudBaseUrl.value = providers.openai.base_url
      }
    }

    if (current.provider && !options?.preserveSelection) {
      selectedProvider.value = current.provider
    }
    if (current.model && !options?.preserveSelection) {
      selectedLlm.value = current.model
    }

    const active = selectedProvider.value === 'llamacpp'
      ? llamacpp
      : selectedProvider.value === 'openai'
        ? cloud
        : ollama
    modelsError.value = active.reachable ? '' : (active.error || '')
    return data
  } catch (error) {
    ollama.reachable = false
    ollama.models = []
    modelsError.value = error.message
    throw error
  } finally {
    loadingModels.value = false
  }
}

async function applyLlmModel(
  model = selectedLlm.value,
  provider = selectedProvider.value,
  responseMaxChars = selectedResponseMaxChars.value,
  boardMaxItems = selectedBoardMaxItems.value
) {
  applyingLlm.value = true
  try {
    const payload = {
      model,
      provider,
      response_max_chars: Number(responseMaxChars),
      board_max_items: Number(boardMaxItems),
      semantic_wait_seconds: Number(selectedSemanticWaitSeconds.value)
    }
    if (provider === 'openai') {
      payload.cloud_preset = selectedCloudPreset.value
      payload.base_url = selectedCloudBaseUrl.value
    }
    const data = await parseJson(await fetch('/api/llm/model', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    runtime.llm.model = data.model
    runtime.llm.provider = data.provider || provider
    runtime.llm.base_url = data.base_url || runtime.llm.base_url
    if (data.cloud_preset !== undefined) runtime.llm.cloud_preset = data.cloud_preset
    if (data.key_configured !== undefined) runtime.llm.key_configured = Boolean(data.key_configured)
    if (data.expected_env_var !== undefined) runtime.llm.expected_env_var = data.expected_env_var
    if (data.key_source !== undefined) runtime.llm.key_source = data.key_source
    runtime.llm.system_prompt = data.system_prompt || runtime.llm.system_prompt
    runtime.llm.assistant_profile = data.assistant_profile || runtime.llm.assistant_profile
    runtime.llm.response_max_chars = Number(data.response_max_chars || responseMaxChars)
    runtime.llm.board_max_items = Number(data.board_max_items || boardMaxItems)
    runtime.llm.semantic_wait_seconds = Number(data.semantic_wait_seconds || selectedSemanticWaitSeconds.value)
    ollama.current = data.model
    selectedLlm.value = data.model
    selectedProvider.value = data.provider || provider
    if (data.cloud_preset) selectedCloudPreset.value = data.cloud_preset
    if (selectedProvider.value === 'openai' && data.base_url) selectedCloudBaseUrl.value = data.base_url
    selectedResponseMaxChars.value = runtime.llm.response_max_chars
    selectedBoardMaxItems.value = runtime.llm.board_max_items
    selectedSemanticWaitSeconds.value = runtime.llm.semantic_wait_seconds
    modelsError.value = ''
    return data
  } finally {
    applyingLlm.value = false
  }
}

function selectBoardPreset(preset) {
  selectedBoardPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedBoardX.value = point[0]
    selectedBoardY.value = point[1]
  }
}

function markBoardPositionCustom() {
  selectedBoardPreset.value = 'custom'
}

function selectMicPreset(preset) {
  selectedMicPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedMicX.value = point[0]
    selectedMicY.value = point[1]
  }
}

function markMicPositionCustom() {
  selectedMicPreset.value = 'custom'
}

async function applyStageSettings(
  captionMaxChars = selectedStageCaptionMaxChars.value
) {
  applyingStage.value = true
  stageError.value = ''
  try {
    const data = await parseJson(await fetch('/api/stage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...composerDraft,
        caption_max_chars: Number(captionMaxChars),
        idle_reset_seconds: Number(selectedStageIdleResetSeconds.value),
        caption_x: Number(selectedCaptionX.value),
        caption_y: Number(selectedCaptionY.value),
        caption_width: Number(selectedCaptionWidth.value),
        board_style: selectedBoardStyle.value,
        board_width: Number(selectedBoardWidth.value),
        board_height: Number(selectedBoardHeight.value),
        board_transparency: Number(selectedBoardTransparency.value),
        board_x: Number(selectedBoardX.value),
        board_y: Number(selectedBoardY.value),
        board_preset: selectedBoardPreset.value,
        board_preview: Boolean(selectedBoardPreview.value),
        board_open_x: Number(selectedBoardOpenX.value),
        board_open_y: Number(selectedBoardOpenY.value),
        mic_x: Number(selectedMicX.value),
        mic_y: Number(selectedMicY.value),
        mic_preset: selectedMicPreset.value,
        welcome_text: selectedWelcomeText.value.trim(),
        welcome_speak: Boolean(selectedWelcomeSpeak.value),
        recommended_prompts: normalizeRecommendedPrompts(selectedRecommendedPrompts.value).slice(0, 4)
      })
    }))
    Object.assign(runtime.stage, composerSettings(data))
    Object.assign(composerDraft, composerSettings(data))
    runtime.stage.caption_max_chars = Number(data.caption_max_chars)
    runtime.stage.idle_reset_seconds = Number(data.idle_reset_seconds ?? selectedStageIdleResetSeconds.value)
    runtime.stage.caption_x = Number(data.caption_x ?? selectedCaptionX.value)
    runtime.stage.caption_y = Number(data.caption_y ?? selectedCaptionY.value)
    runtime.stage.caption_width = Number(data.caption_width ?? selectedCaptionWidth.value)
    runtime.stage.board_style = data.board_style
    runtime.stage.board_width = Number(data.board_width)
    runtime.stage.board_height = Number(data.board_height)
    runtime.stage.board_transparency = Number(data.board_transparency)
    runtime.stage.board_x = Number(data.board_x)
    runtime.stage.board_y = Number(data.board_y)
    runtime.stage.board_preset = data.board_preset
    runtime.stage.board_preview = Boolean(data.board_preview)
    runtime.stage.board_open_x = Number(data.board_open_x)
    runtime.stage.board_open_y = Number(data.board_open_y)
    selectedStageCaptionMaxChars.value = runtime.stage.caption_max_chars
    selectedStageIdleResetSeconds.value = runtime.stage.idle_reset_seconds
    selectedCaptionX.value = runtime.stage.caption_x
    selectedCaptionY.value = runtime.stage.caption_y
    selectedCaptionWidth.value = runtime.stage.caption_width
    selectedBoardStyle.value = runtime.stage.board_style
    selectedBoardWidth.value = runtime.stage.board_width
    selectedBoardHeight.value = runtime.stage.board_height
    selectedBoardTransparency.value = runtime.stage.board_transparency
    selectedBoardX.value = runtime.stage.board_x
    selectedBoardY.value = runtime.stage.board_y
    selectedBoardPreset.value = runtime.stage.board_preset
    selectedBoardPreview.value = runtime.stage.board_preview
    selectedBoardOpenX.value = runtime.stage.board_open_x
    selectedBoardOpenY.value = runtime.stage.board_open_y
    runtime.stage.mic_x = Number(data.mic_x)
    runtime.stage.mic_y = Number(data.mic_y)
    runtime.stage.mic_preset = data.mic_preset
    runtime.stage.welcome_text = String(data.welcome_text ?? selectedWelcomeText.value).trim()
    runtime.stage.welcome_speak = Boolean(data.welcome_speak ?? selectedWelcomeSpeak.value)
    runtime.stage.recommended_prompts = normalizeRecommendedPrompts(data.recommended_prompts ?? selectedRecommendedPrompts.value).slice(0, 4)
    selectedMicX.value = runtime.stage.mic_x
    selectedMicY.value = runtime.stage.mic_y
    selectedMicPreset.value = runtime.stage.mic_preset
    selectedWelcomeText.value = runtime.stage.welcome_text
    selectedWelcomeSpeak.value = runtime.stage.welcome_speak
    selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
    return data
  } catch (error) {
    stageError.value = error.message
    throw error
  } finally {
    applyingStage.value = false
  }
}

const importing = ref(false)
const importJob = ref(null)
const importError = ref('')

async function importCharacter({ file, engine, avatarId, overwrite = false, greenScreen = true }) {
  if (!file) {
    throw new Error('請選擇影片檔案')
  }
  importing.value = true
  importError.value = ''
  importJob.value = { status: 'queued', progress: 0, message: '正在上傳影片' }
  try {
    const form = new FormData()
    form.append('video', file)
    form.append('type', engine)
    form.append('green_screen', engine === 'musetalk' && greenScreen ? 'true' : 'false')
    if (avatarId) form.append('avatar_id', avatarId)
    if (overwrite) form.append('overwrite', 'true')
    form.append('quality', JSON.stringify(mergeQuality(qualityDraft)))

    const started = await parseJson(await fetch('/api/avatars/import', {
      method: 'POST',
      body: form
    }))
    importJob.value = started
    return await pollImportJob(started.id)
  } catch (error) {
    importError.value = error.message
    throw error
  } finally {
    importing.value = false
  }
}

async function loadBackgrounds() {
  backgrounds.loading = true
  backgrounds.error = ''
  try {
    const [activeResponse, archivedResponse] = await Promise.all([
      fetch('/api/backgrounds'),
      fetch('/api/backgrounds/deleted')
    ])
    const [data, archived] = await Promise.all([
      parseJson(activeResponse),
      parseJson(archivedResponse)
    ])
    backgrounds.items = data.items || []
    backgrounds.archivedItems = archived.items || []
    backgrounds.background_id = data.background_id || ''
    return data
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.loading = false
  }
}

async function deleteBackground(backgroundId) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const result = await parseJson(await fetch(`/api/backgrounds/${encodeURIComponent(backgroundId)}`, {
      method: 'DELETE'
    }))
    await loadBackgrounds()
    return result
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function restoreBackground(archiveName) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const result = await parseJson(await fetch(`/api/backgrounds/deleted/${encodeURIComponent(archiveName)}/restore`, {
      method: 'POST'
    }))
    await loadBackgrounds()
    return result
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function uploadBackground(file) {
  if (!file) throw new Error('請先選擇背景檔案')
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const form = new FormData()
    form.append('background', file)
    const item = await parseJson(await fetch('/api/backgrounds', { method: 'POST', body: form }))
    await loadBackgrounds()
    return item
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function selectBackground(backgroundId) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const data = await parseJson(await fetch('/api/background', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ background_id: backgroundId })
    }))
    backgrounds.background_id = data.background_id || ''
    runtime.stage.background_id = backgrounds.background_id
    return data
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function deleteCharacter(avatarId) {
  const data = await parseJson(await fetch(`/api/avatars/${encodeURIComponent(avatarId)}`, { method: 'DELETE' }))
  await loadRuntimeSettings()
  await loadArchivedCharacters()
  return data
}

async function loadArchivedCharacters() {
  const data = await parseJson(await fetch('/api/avatars/deleted'))
  archivedCharacters.items = data.items || []
  return data
}

async function restoreCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}/restore`, {
    method: 'POST'
  }))
  await Promise.all([loadRuntimeSettings(), loadArchivedCharacters()])
  return data
}

async function permanentlyDeleteCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}`, {
    method: 'DELETE'
  }))
  await loadArchivedCharacters()
  return data
}

async function pollImportJob(jobId) {
  const started = Date.now()
  while (Date.now() - started < 30 * 60 * 1000) {
    const data = await parseJson(await fetch(`/api/avatars/import/${jobId}`))
    importJob.value = data
    if (data.status === 'done') {
      return data
    }
    if (data.status === 'failed') {
      throw new Error(data.error || data.message || '製作失敗')
    }
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  throw new Error('製作超時，請檢視後端日誌')
}

async function applyAvatar(engine = selectedEngine.value, avatarId = selectedAvatarId.value) {
  applyingAvatar.value = true
  try {
    const data = await parseJson(await fetch('/api/avatar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: engine, avatar_id: avatarId })
    }))
    runtime.avatar.type = data.type
    runtime.avatar.avatar_id = data.avatar_id
    runtime.model_ready = true
    selectedEngine.value = data.type
    selectedAvatarId.value = data.avatar_id
    return data
  } finally {
    applyingAvatar.value = false
  }
}

function selectCloudPreset(presetId) {
  const preset = cloud.presets.find((item) => item.id === presetId)
  selectedCloudPreset.value = presetId
  if (!preset) return
  cloud.preset = preset.id
  cloud.key_configured = Boolean(preset.key_configured)
  cloud.expected_env_var = preset.env_var || 'NOVA_LLM_API_KEY'
  cloud.key_source = preset.key_source || ''
  if (preset.id !== 'custom') {
    selectedCloudBaseUrl.value = preset.base_url || ''
  } else if (cloud.presets.some((item) => item.id !== 'custom' && normalizeBaseUrl(item.base_url) === normalizeBaseUrl(selectedCloudBaseUrl.value))) {
    selectedCloudBaseUrl.value = ''
  }
  const remote = cloud.remote_models_by_preset[preset.id] || []
  cloud.models = buildPresetCloudModels(preset, remote)
  if (
    runtime.llm.provider === 'openai' &&
    runtime.llm.cloud_preset === preset.id &&
    runtime.llm.model
  ) {
    selectedLlm.value = runtime.llm.model
  } else if (cloud.models.length) {
    selectedLlm.value = cloud.models[0].name
  } else {
    selectedLlm.value = ''
  }
  if (preset.requires_api_key && !preset.key_configured) {
    modelsError.value = `尚未設定 ${preset.label} API 金鑰，請在伺服器端 config/llm.env 設定 ${preset.env_var}`
  } else {
    modelsError.value = preset.error || ''
  }
}

function selectProvider(id) {
  selectedProvider.value = id
  if (id === 'openai') {
    const preset = activeCloudPreset.value || cloud.presets[0] || null
    if (preset) {
      if (!selectedCloudBaseUrl.value && preset.id !== 'custom') {
        selectedCloudBaseUrl.value = preset.base_url || ''
      }
      cloud.models = buildPresetCloudModels(preset, cloud.remote_models_by_preset[preset.id] || [])
      cloud.key_configured = Boolean(preset.key_configured)
      cloud.expected_env_var = preset.env_var || cloud.expected_env_var
      cloud.key_source = preset.key_source || ''
    }
    if (runtime.llm.provider === 'openai' && runtime.llm.model) {
      selectedLlm.value = runtime.llm.model
    } else if (cloud.models.length) {
      selectedLlm.value = cloud.models[0].name
    } else {
      selectedLlm.value = ''
    }
    modelsError.value = cloud.reachable ? '' : (cloud.error || '')
    return
  }
  const models = id === 'llamacpp' ? llamacpp.models : ollama.models
  if (runtime.llm.provider === id && runtime.llm.model) {
    selectedLlm.value = runtime.llm.model
  } else if (models.length) {
    selectedLlm.value = models[0].name
  } else {
    selectedLlm.value = ''
  }
  const active = id === 'llamacpp' ? llamacpp : ollama
  modelsError.value = active.reachable ? '' : (active.error || '')
}

function selectEngine(engineId) {
  const engine = runtime.engines.find((item) => item.id === engineId)
  if (!engine || (!engine.available && !engine.can_import)) return
  selectedEngine.value = engineId
  const stillValid = filteredCharacters.value.some((item) => item.id === selectedAvatarId.value)
  if (!stillValid) {
    const first = filteredCharacters.value[0]
    selectedAvatarId.value = first ? first.id : ''
  }
}

function selectCharacter(avatarId) {
  const character = runtime.characters.find((item) => item.id === avatarId)
  if (!character) return
  selectedEngine.value = character.type
  selectedAvatarId.value = character.id
}

export function useRuntimeSettings() {
  return {
    runtime,
    ollama,
    llamacpp,
    cloud,
    selectedProvider,
    selectedCloudPreset,
    selectedCloudBaseUrl,
    activeCloudPreset,
    selectCloudPreset,
    currentProviderModels,
    loadingSettings,
    loadingModels,
    applyingLlm,
    applyingAvatar,
    applyingStage,
    backgrounds,
    loadBackgrounds,
    uploadBackground,
    selectBackground,
    deleteBackground,
    restoreBackground,
    deleteCharacter,
    archivedCharacters,
    loadArchivedCharacters,
    restoreCharacter,
    permanentlyDeleteCharacter,
    settingsError,
    modelsError,
    stageError,
    selectedEngine,
    selectedAvatarId,
    selectedLlm,
  selectedSystemPrompt,
  selectedRestrictionPrompt,
  selectedAssistantName,
  selectedOutputLocale,
  selectedEnforceOutputLocale,
  selectedForbiddenSelfNames,
    selectedResponseMaxChars,
    selectedBoardMaxItems,
    selectedSemanticWaitSeconds,
    rulesDraft,
    rulesApplied,
    rulesDefaults,
    rulesLimits,
    rulesLoading,
    rulesSaving,
    rulesError,
    rulesNotice,
    rulesDirty,
    loadReplyRules,
    restoreDefaultRules,
    applyReplyRules,
    applyLlmBehavior,
    promptDirty,
    selectedStageCaptionMaxChars,
    selectedStageIdleResetSeconds,
    stageIdleResetError,
    selectedCaptionX,
    selectedCaptionY,
    selectedCaptionWidth,
    selectedBoardStyle,
    selectedBoardWidth,
    selectedBoardHeight,
    selectedBoardTransparency,
    selectedBoardX,
    selectedBoardY,
    selectedBoardPreset,
    selectedBoardPreview,
    isStageConfiguring,
    selectedBoardOpenX,
    selectedBoardOpenY,
    selectedMicX,
    selectedMicY,
    selectedMicPreset,
    selectedWelcomeText,
    selectedWelcomeSpeak,
    selectedRecommendedPrompts,
    stageWelcomeError,
    stageRecommendedPromptsError,
    addRecommendedPrompt,
    removeRecommendedPrompt,
    boardSizeError,
    selectBoardPreset,
    markBoardPositionCustom,
    selectMicPreset,
    markMicPositionCustom,
    responseLengthError,
    boardItemsError,
    stageCaptionLengthError,
    filteredCharacters,
    llmDirty,
    stageDirty,
    composerDraft,
    avatarDirty,
    selectedEngineInfo,
    loadRuntimeSettings,
    loadOllamaModels,
    applyLlmModel,
    applyStageSettings,
    applyAvatar,
    applyMouthQuality,
    selectedOutputHeight,
    outputHeightOptions,
    outputDimensions,
    videoDirty,
    applyingVideo,
    videoError,
    applyVideoSettings,
    qualityDraft,
    qualityDirty,
    applyingQuality,
    qualityError,
    importCharacter,
    importing,
    importJob,
    importError,
    selectProvider,
    selectEngine,
    selectCharacter,
    vad,
    vadDraft,
    vadDirty,
    vadError,
    applyingVad,
    comparingVad,
    selectedVadEngine,
    vadCompareError,
    vadCompareResult,
    loadVadSettings,
    applyVadSettings,
    compareVadEngines,
    speech,
    defaultLocale,
    localeOptions: LOCALE_VOICE_CONFIGS,
    previewingLocale,
    sttDraft,
    ttsDraft,
    sttDirty,
    sttEngineOptions,
    sttModelOptions,
    ttsDirty,
    edgeVoiceOptions,
    edgeEnVoiceOptions,
    googleZhVoiceOptions,
    googleEnVoiceOptions,
    ttsLocaleVoiceRows,
    applyingStt,
    applyingTts,
    refreshingGoogleVoices,
    speechError,
    googleVoicesError,
    loadSpeechSettings,
    applySttSettings,
    applyTtsSettings,
    saveDefaultLocale,
    previewLocaleVoice,
    refreshGoogleTtsVoices
  }
}
