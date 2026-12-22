// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { computed, reactive, ref, watch } from 'vue'
import {
  deleteCustomVoiceAsset,
  fetchCustomVoiceAudioBlob,
  listCustomVoiceAssets,
  parseJson,
  uploadCustomVoiceAsset
} from './settingsApi.js'

const SILERO_ENGINE = {
  id: 'silero',
  label: 'Silero VAD',
  available: true,
  install: 'uv pip install "silero-vad>=5.1"'
}

const STT_ENGINE_FALLBACK = [
  { id: 'whisper', label: 'Whisper' }
]

const MAIN_TTS_ENGINE_FALLBACK = [
  { id: 'edgetts', label: 'Edge-TTS (雲端免顯存 · 低延遲)', available: true, override_only: false },
  { id: 'googletts', label: 'Google Cloud TTS (四語雲端)', available: true, override_only: false },
  { id: 'melotts', label: 'MeloTTS (本機離線 · 四語 MIT)', available: true, override_only: false },
  { id: 'chatterbox', label: 'Chatterbox TTS (本機離線 · Multilingual 四語)', available: true, override_only: false },
  { id: 'magpietts', label: 'NVIDIA MagpieTTS 357M (本機超低延遲 · 四語)', available: true, override_only: false }
]

function normalizeLocaleOverrides(raw) {
  if (!raw || typeof raw !== 'object') return {}
  const next = {}
  for (const cfg of LOCALE_VOICE_CONFIGS) {
    const entry = raw[cfg.code]
    if (!entry || typeof entry !== 'object' || !entry.type) continue
    const normalized = {
      type: String(entry.type).trim().toLowerCase()
    }
    if (entry.variant) normalized.variant = String(entry.variant).trim().toLowerCase()
    const refFile = String(entry.ref_file || entry.voice || '').trim()
    if (refFile) normalized.ref_file = refFile
    next[cfg.code] = normalized
  }
  return next
}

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

const MAGPIETTS_SPEAKERS_FALLBACK = [
  { id: 'Aria', name: 'Aria', label: 'Aria（女聲 · 多語）', gender: 'female' },
  { id: 'Sofia', name: 'Sofia', label: 'Sofia（女聲 · 多語）', gender: 'female' },
  { id: 'Jason', name: 'Jason', label: 'Jason（男聲 · 多語）', gender: 'male' },
  { id: 'John', name: 'John', label: 'John（男聲 · 多語）', gender: 'male' },
  { id: 'Leo', name: 'Leo', label: 'Leo（男聲 · 多語）', gender: 'male' }
]
const MAGPIETTS_VOICES_FALLBACK = {
  'zh-TW': MAGPIETTS_SPEAKERS_FALLBACK.map((s) => ({ ...s, locale: 'zh-TW' })),
  'en-US': MAGPIETTS_SPEAKERS_FALLBACK.map((s) => ({ ...s, locale: 'en-US' })),
  'ja-JP': MAGPIETTS_SPEAKERS_FALLBACK.map((s) => ({ ...s, locale: 'ja-JP' })),
  'ko-KR': MAGPIETTS_SPEAKERS_FALLBACK.map((s) => ({ ...s, locale: 'ko-KR' }))
}

export const LOCALE_VOICE_CONFIGS = [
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
    variant: '',
    locale_overrides: {},
    custom_voices: [],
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
    melotts_voices_by_locale: {},
    magpietts_voices_by_locale: {},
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
  variant: '',
  locale_overrides: {},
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
const uploadingCustomVoice = ref(false)
const deletingCustomVoiceId = ref('')
const customVoiceError = ref('')
const syncNeuralVoicesAcrossLocales = ref(true)
const applyingVad = ref(false)
const comparingVad = ref(false)
const vadError = ref('')
const vadCompareError = ref('')
const vadCompareResult = ref(null)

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
  String(ttsDraft.variant || '') !== String(speech.tts.variant || '') ||
  JSON.stringify(normalizeLocaleOverrides(ttsDraft.locale_overrides)) !== JSON.stringify(normalizeLocaleOverrides(speech.tts.locale_overrides)) ||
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

const customVoices = computed(() => (
  Array.isArray(speech.tts.custom_voices) ? speech.tts.custom_voices : []
))

const mainTtsEngineOptions = computed(() => {
  const source = Array.isArray(speech.tts.engines) && speech.tts.engines.length
    ? speech.tts.engines
    : MAIN_TTS_ENGINE_FALLBACK
  return source.filter((engine) => !engine.override_only)
})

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

const magpieOptionsByLocale = computed(() => Object.fromEntries(
  LOCALE_VOICE_CONFIGS.map((cfg) => [
    cfg.code,
    (speech.tts.magpietts_voices_by_locale?.[cfg.code]?.length
      ? speech.tts.magpietts_voices_by_locale[cfg.code]
      : MAGPIETTS_VOICES_FALLBACK[cfg.code] || [])
  ])
))

const edgeVoiceOptions = computed(() => edgeOptionsByLocale.value['zh-TW'])
const edgeEnVoiceOptions = computed(() => edgeOptionsByLocale.value['en-US'])
const googleZhVoiceOptions = computed(() => googleOptionsByLocale.value['zh-TW'])
const googleEnVoiceOptions = computed(() => googleOptionsByLocale.value['en-US'])

function buildNeuralVoiceOptions(engineId, locale) {
  const defaultLabel = 'Chatterbox 預設參考聲線'
  const customOptions = customVoices.value.map((voice) => ({
    id: voice.voice_id,
    name: voice.label || voice.voice_id,
    label: `${voice.label || voice.voice_id}（自訂參考聲線）`,
    locale,
    custom: true
  }))
  return [
    { id: '', name: defaultLabel, label: defaultLabel, locale, custom: false },
    ...customOptions
  ]
}

function effectiveEngineForLocale(locale) {
  const override = ttsDraft.locale_overrides?.[locale]
  return override?.type ? String(override.type).trim().toLowerCase() : ttsDraft.type
}

function applyVoiceToAllNeuralLocales(voiceId = '') {
  const cleanId = String(voiceId || '').trim()
  const updated = []
  const nextOverrides = normalizeLocaleOverrides(ttsDraft.locale_overrides)
  let overridesChanged = false
  for (const cfg of LOCALE_VOICE_CONFIGS) {
    const eff = effectiveEngineForLocale(cfg.code)
    if (eff !== 'chatterbox') continue
    ttsDraft[cfg.draftModelField] = cleanId
    ttsDraft[cfg.voiceField] = cleanId
    if (nextOverrides[cfg.code]) {
      const entry = { ...nextOverrides[cfg.code] }
      if (cleanId) {
        entry.ref_file = cleanId
      } else {
        delete entry.ref_file
      }
      nextOverrides[cfg.code] = entry
      overridesChanged = true
    }
    updated.push(cfg.code)
  }
  if (overridesChanged) {
    ttsDraft.locale_overrides = nextOverrides
  }
  if (updated.length > 0 && (effectiveEngineForLocale('zh-TW') === 'chatterbox' || ttsDraft.type === 'chatterbox')) {
    ttsDraft.ref_file = cleanId
  }
  return updated
}

function selectLocaleVoice(locale, voiceId) {
  const cfg = LOCALE_VOICE_CONFIGS.find((item) => item.code === locale)
  if (!cfg) return
  const cleanId = String(voiceId || '').trim()
  const eff = effectiveEngineForLocale(cfg.code)
  if (syncNeuralVoicesAcrossLocales.value && eff === 'chatterbox') {
    applyVoiceToAllNeuralLocales(cleanId)
    return
  }
  ttsDraft[cfg.draftModelField] = cleanId
  ttsDraft[cfg.voiceField] = cleanId
}

const ttsLocaleVoiceRows = computed(() => {
  return LOCALE_VOICE_CONFIGS.map((cfg) => {
    const effEngine = effectiveEngineForLocale(cfg.code)
    const isGoogle = effEngine === 'googletts'
    const isMelo = effEngine === 'melotts'
    const isMagpie = effEngine === 'magpietts'
    const isNeural = effEngine === 'chatterbox'
    const options = isNeural
      ? buildNeuralVoiceOptions(effEngine, cfg.code)
      : (isGoogle
          ? googleOptionsByLocale.value[cfg.code]
          : (isMelo
              ? meloOptionsByLocale.value[cfg.code]
              : (isMagpie ? magpieOptionsByLocale.value[cfg.code] : edgeOptionsByLocale.value[cfg.code]))) || []
    let label = cfg.edgeLabel
    let hint = cfg.edgeHint
    if (isGoogle) {
      label = cfg.googleLabel
      hint = cfg.googleHint
    } else if (isMelo) {
      label = cfg.meloLabel
      hint = cfg.meloHint
    } else if (isMagpie) {
      label = `${cfg.label} 聲線 (MagpieTTS 357M)`
      hint = 'NVIDIA 本機串流神經語音（5 位固定跨語系聲線，~50 ms 首音延遲）'
    } else if (effEngine === 'chatterbox') {
      const ovVariant = ttsDraft.locale_overrides?.[cfg.code]?.variant || ttsDraft.variant || 'multilingual'
      label = `${cfg.label} 聲線 (Chatterbox ${ovVariant})`
      hint = '本機神經語音（可選預設或自訂參考聲線）'
    }
    return {
      code: cfg.code,
      effectiveEngine: effEngine,
      label,
      hint,
      voiceField: cfg.voiceField,
      draftModelField: cfg.draftModelField,
      options,
      isPrimaryRefresh: isGoogle && cfg.code === 'zh-TW'
    }
  })
})

watch(() => sttDraft.type, () => {
  if (sttModelOptions.value.length && !sttModelOptions.value.includes(sttDraft.model_size)) {
    sttDraft.model_size = sttModelOptions.value[0]
  }
})

function pickDefaultVoice(options) {
  return options[0]?.id || ''
}

function resetLocaleVoiceForEngine(cfg, engineId) {
  if (engineId === 'chatterbox') {
    const validCustom = customVoices.value.some((v) => v.voice_id === ttsDraft[cfg.draftModelField])
    if (!validCustom) {
      ttsDraft[cfg.draftModelField] = ''
      ttsDraft[cfg.voiceField] = ''
    }
    return
  }
  const isGoogle = engineId === 'googletts'
  const isMelo = engineId === 'melotts'
  const isMagpie = engineId === 'magpietts'
  const list = (isGoogle
    ? googleOptionsByLocale.value[cfg.code]
    : (isMelo
        ? meloOptionsByLocale.value[cfg.code]
        : (isMagpie ? magpieOptionsByLocale.value[cfg.code] : edgeOptionsByLocale.value[cfg.code]))) || []
  const current = ttsDraft[cfg.draftModelField]
  if (isMelo || isMagpie) {
    if (list.length && !list.some((voice) => voice.id === current)) {
      const picked = pickDefaultVoice(list)
      ttsDraft[cfg.draftModelField] = picked
      ttsDraft[cfg.voiceField] = picked
    }
    return
  }
  const prefix = isGoogle ? cfg.googlePrefix : cfg.edgePrefix
  if (list.length && !list.some((voice) => voice.id === current && String(voice.id).startsWith(prefix))) {
    const picked = pickDefaultVoice(list)
    ttsDraft[cfg.draftModelField] = picked
    ttsDraft[cfg.voiceField] = picked
  }
}

function setLocaleOverride(locale, engineType = '', variant = '', refFile = undefined) {
  const cfg = LOCALE_VOICE_CONFIGS.find((item) => item.code === locale)
  if (!cfg) return
  const next = normalizeLocaleOverrides(ttsDraft.locale_overrides)
  const cleanEngine = String(engineType || '').trim().toLowerCase()
  if (!cleanEngine) {
    delete next[locale]
    ttsDraft.locale_overrides = next
    resetLocaleVoiceForEngine(cfg, ttsDraft.type)
    return
  }
  const entry = { type: cleanEngine }
  const cleanVariant = String(variant || '').trim().toLowerCase()
  if (cleanVariant) entry.variant = cleanVariant
  const explicitRef = refFile !== undefined ? String(refFile || '').trim() : ''
  if (explicitRef) entry.ref_file = explicitRef
  next[locale] = entry
  ttsDraft.locale_overrides = next
  if (refFile !== undefined) {
    ttsDraft[cfg.draftModelField] = explicitRef
    ttsDraft[cfg.voiceField] = explicitRef
  } else {
    resetLocaleVoiceForEngine(cfg, cleanEngine)
  }
}

watch(() => ttsDraft.type, (type) => {
  ttsDraft.variant = type === 'chatterbox' ? 'multilingual' : ''
  if (type === speech.tts.type && ttsDraft.ref_file === speech.tts.ref_file) {
    return
  }
  if (type !== 'edgetts' && type !== 'googletts' && type !== 'melotts' && type !== 'chatterbox' && type !== 'magpietts') return
  for (const cfg of LOCALE_VOICE_CONFIGS) {
    if (ttsDraft.locale_overrides?.[cfg.code]?.type) continue
    resetLocaleVoiceForEngine(cfg, type)
  }
})

const selectedVadEngine = computed(() => {
  return vad.engines.find((item) => item.id === vadDraft.type) || null
})

export function applyVadSnapshot(data) {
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

export function applySpeechSnapshot(data) {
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
    const incomingOverrides = normalizeLocaleOverrides(data.tts.locale_overrides)
    Object.assign(speech.tts, data.tts)
    speech.tts.variant = String(data.tts.variant || '').trim().toLowerCase()
    speech.tts.locale_overrides = incomingOverrides
    if (Array.isArray(data.tts.custom_voices)) {
      speech.tts.custom_voices = data.tts.custom_voices
    }
    const customIds = new Set(customVoices.value.map((v) => v.voice_id))
    const resolvedVoices = {}
    for (const cfg of LOCALE_VOICE_CONFIGS) {
      const ovEntry = incomingOverrides[cfg.code]
      const effEngine = ovEntry?.type || data.tts.type
      const isGoogle = effEngine === 'googletts'
      const isMelo = effEngine === 'melotts'
      const isMagpie = effEngine === 'magpietts'
      const isNeural = effEngine === 'chatterbox'
      if (isNeural) {
        const rawCandidate = String(ovEntry?.ref_file || data.tts[cfg.voiceField] || '').trim()
        const voice = customIds.has(rawCandidate) ? rawCandidate : ''
        resolvedVoices[cfg.voiceField] = voice
        speech.tts[cfg.voiceField] = voice
      } else if (isMagpie) {
        const validIds = new Set(MAGPIETTS_SPEAKERS_FALLBACK.map((s) => s.id))
        const rawCandidate = String(ovEntry?.ref_file || data.tts[cfg.voiceField] || data.tts.ref_file || '').trim()
        const voice = validIds.has(rawCandidate) ? rawCandidate : 'Aria'
        resolvedVoices[cfg.voiceField] = voice
        speech.tts[cfg.voiceField] = voice
      } else {
        const prefix = isGoogle ? cfg.googlePrefix : cfg.edgePrefix
        const fallback = isGoogle ? cfg.defaultGoogleVoice : (isMelo ? cfg.defaultMeloVoice : cfg.defaultEdgeVoice)
        const fromData = data.tts[cfg.voiceField]
        const fromRef = !isMelo && String(data.tts.ref_file || '').startsWith(prefix) ? data.tts.ref_file : ''
        const fromPrev = !isMelo && String(speech.tts[cfg.voiceField] || '').startsWith(prefix) ? speech.tts[cfg.voiceField] : ''
        const voice = fromData || fromRef || fromPrev || fallback
        resolvedVoices[cfg.voiceField] = voice
        speech.tts[cfg.voiceField] = voice
      }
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
    const zhEffective = incomingOverrides['zh-TW']?.type || data.tts.type
    Object.assign(ttsDraft, {
      type: data.tts.type,
      variant: speech.tts.variant,
      locale_overrides: normalizeLocaleOverrides(incomingOverrides),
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
    if (zhEffective === 'chatterbox') {
      ttsDraft.ref_file = resolvedVoices.voice_zh_tw
    }
    if (data.tts.type === 'googletts' && !incomingOverrides['zh-TW']) {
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

export async function syncConversationVoiceDefaults() {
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
        if (val === undefined || val === null) continue
        const effEngine = effectiveEngineForLocale(cfg.code)
        const isNeural = effEngine === 'chatterbox'
        if (!val && !isNeural) continue
        speech.tts[cfg.voiceField] = val
        ttsDraft[cfg.voiceField] = val
        if (cfg.code === 'zh-TW' && (ttsDraft.type === 'edgetts' || ttsDraft.type === 'googletts' || ttsDraft.type === 'melotts' || ttsDraft.type === 'chatterbox' || ttsDraft.type === 'magpietts')) {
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

function buildOverridesPayload() {
  const next = normalizeLocaleOverrides(ttsDraft.locale_overrides)
  for (const cfg of LOCALE_VOICE_CONFIGS) {
    if (!next[cfg.code]) continue
    const selected = String(ttsDraft[cfg.draftModelField] || '').trim()
    if (selected) {
      next[cfg.code].ref_file = selected
    } else {
      delete next[cfg.code].ref_file
    }
  }
  return next
}

async function previewLocaleVoice(locale) {
  const cfg = LOCALE_VOICE_CONFIGS.find((item) => item.code === locale)
  if (!cfg) return null
  const effEngine = effectiveEngineForLocale(locale)
  const isNeural = effEngine === 'chatterbox'
  const voiceId = String(ttsDraft[cfg.draftModelField] || ttsDraft[cfg.voiceField] || '').trim()
  if (!voiceId && !isNeural) return null
  previewingLocale.value = locale
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        type: ttsDraft.type,
        variant: ttsDraft.variant,
        locale_overrides: buildOverridesPayload(),
        preview_locale: locale,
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

function deriveCustomVoiceId(voiceId, label, filename) {
  const explicit = String(voiceId || '').trim()
  if (explicit) return explicit
  const baseName = String(filename || '').replace(/\.[^.]+$/, '')
  const raw = String(label || baseName || '').trim()
  const slug = raw.replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^[_-]+|[_-]+$/g, '').slice(0, 48)
  if (/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(slug)) {
    return slug
  }
  return `voice_${Date.now().toString(36)}`
}

async function loadCustomVoices() {
  customVoiceError.value = ''
  try {
    const voices = await listCustomVoiceAssets()
    speech.tts.custom_voices = voices
    return voices
  } catch (error) {
    customVoiceError.value = error.message
    throw error
  }
}

async function uploadCustomVoice({ voiceId = '', label = '', file, filename = '', overwrite = false } = {}) {
  if (!file) {
    throw new Error('請選擇要上傳的參考 WAV 檔案')
  }
  uploadingCustomVoice.value = true
  customVoiceError.value = ''
  try {
    const resolvedId = deriveCustomVoiceId(voiceId, label, filename || file.name)
    const form = new FormData()
    form.append('voice_id', resolvedId)
    if (String(label || '').trim()) {
      form.append('label', String(label).trim())
    }
    if (overwrite) {
      form.append('overwrite', 'true')
    }
    form.append('file', file, filename || file.name || `${resolvedId}.wav`)
    const saved = await uploadCustomVoiceAsset(form)
    speech.tts.custom_voices = [
      ...customVoices.value.filter((item) => item.voice_id !== saved.voice_id),
      saved
    ].sort((a, b) => String(a.voice_id).localeCompare(String(b.voice_id)))
    return saved
  } catch (error) {
    customVoiceError.value = error.message
    throw error
  } finally {
    uploadingCustomVoice.value = false
  }
}

async function fetchCustomVoiceAudioUrl(voiceId) {
  customVoiceError.value = ''
  try {
    const blob = await fetchCustomVoiceAudioBlob(voiceId)
    if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      return URL.createObjectURL(blob)
    }
    return `/api/settings/tts/voices/${encodeURIComponent(voiceId)}/audio`
  } catch (error) {
    customVoiceError.value = error.message
    throw error
  }
}

async function previewCustomVoice(voiceId) {
  const audioUrl = await fetchCustomVoiceAudioUrl(voiceId)
  if (typeof Audio !== 'undefined') {
    const audio = new Audio(audioUrl)
    if (audioUrl.startsWith('blob:') && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      const cleanup = () => URL.revokeObjectURL(audioUrl)
      audio.addEventListener?.('ended', cleanup, { once: true })
      audio.addEventListener?.('error', cleanup, { once: true })
    }
    await audio.play()
  }
  return audioUrl
}

async function deleteCustomVoice(voiceId) {
  deletingCustomVoiceId.value = voiceId
  customVoiceError.value = ''
  try {
    const result = await deleteCustomVoiceAsset(voiceId)
    speech.tts.custom_voices = customVoices.value.filter((item) => item.voice_id !== voiceId)
    if (ttsDraft.ref_file === voiceId) ttsDraft.ref_file = ''
    if (speech.tts.ref_file === voiceId) speech.tts.ref_file = ''
    for (const cfg of LOCALE_VOICE_CONFIGS) {
      if (ttsDraft[cfg.voiceField] === voiceId) ttsDraft[cfg.voiceField] = ''
      if (speech.tts[cfg.voiceField] === voiceId) speech.tts[cfg.voiceField] = ''
      if (ttsDraft.locale_overrides?.[cfg.code]?.ref_file === voiceId) {
        delete ttsDraft.locale_overrides[cfg.code].ref_file
      }
      if (speech.tts.locale_overrides?.[cfg.code]?.ref_file === voiceId) {
        delete speech.tts.locale_overrides[cfg.code].ref_file
      }
    }
    return result
  } catch (error) {
    customVoiceError.value = error.message
    throw error
  } finally {
    deletingCustomVoiceId.value = ''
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
    if (ttsDraft.type === 'magpietts' && MAGPIETTS_SPEAKERS_FALLBACK.some((v) => v.id === ttsDraft.ref_file)) {
      ttsDraft.voice_zh_tw = ttsDraft.ref_file
    }
    if (effectiveEngineForLocale('zh-TW') === 'chatterbox') {
      ttsDraft.voice_zh_tw = ttsDraft.ref_file
    }
    const overridesPayload = buildOverridesPayload()
    const payload = {
      ...ttsDraft,
      variant: ttsDraft.type === 'chatterbox' ? (ttsDraft.variant || 'multilingual') : '',
      locale_overrides: overridesPayload
    }
    const data = await parseJson(await fetch('/api/speech/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    const voicePayload = {
      voice_zh_tw: ttsDraft.voice_zh_tw ?? ttsDraft.ref_file,
      voice_en_us: ttsDraft.voice_en_us,
      voice_ja_jp: ttsDraft.voice_ja_jp,
      voice_ko_kr: ttsDraft.voice_ko_kr
    }
    if (['edgetts', 'googletts', 'melotts', 'chatterbox', 'magpietts'].includes(ttsDraft.type)) {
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

export function useSpeechSettings() {
  return {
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
    mainTtsEngineOptions,
    customVoices,
    edgeVoiceOptions,
    edgeEnVoiceOptions,
    googleZhVoiceOptions,
    googleEnVoiceOptions,
    ttsLocaleVoiceRows,
    applyingStt,
    applyingTts,
    refreshingGoogleVoices,
    uploadingCustomVoice,
    deletingCustomVoiceId,
    syncNeuralVoicesAcrossLocales,
    speechError,
    googleVoicesError,
    customVoiceError,
    loadSpeechSettings,
    applySttSettings,
    applyTtsSettings,
    saveDefaultLocale,
    setLocaleOverride,
    applyVoiceToAllNeuralLocales,
    selectLocaleVoice,
    previewLocaleVoice,
    refreshGoogleTtsVoices,
    loadCustomVoices,
    uploadCustomVoice,
    fetchCustomVoiceAudioUrl,
    previewCustomVoice,
    deleteCustomVoice
  }
}
