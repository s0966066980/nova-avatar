// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Speech settings: speech recognition (STT), voice activity detection (VAD) and the
// speech-synthesis catalog a role's voice is chosen from. The store in
// composables/useRuntimeSettings.js composes this with the other settings.

import { computed, reactive, ref, watch } from 'vue'
import { annotateGoogleVoicesWithQuota, evaluateGoogleQuotaAlert } from '../googleTtsQuota.js'
import { parseJson } from './shared.js'

export const SILERO_ENGINE = {
  id: 'silero',
  label: 'Silero VAD',
  available: true,
  install: 'uv pip install "silero-vad>=5.1"'
}

export const vad = reactive({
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
export const vadDraft = reactive({
  enabled: true,
  type: 'silero',
  threshold: 0.5,
  aggressiveness: 2,
  min_silence_ms: 500,
  asr_mode: 'server'
})

export const speech = reactive({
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
  // Catalogs a role profile's voice is chosen from; the default voice is the
  // main role's, so there is no global voice here.
  tts: {
    engines: [],
    edge_voices: [],
    edge_english_voices: [],
    google_voices: [],
    google_english_voices: [],
    google_voices_source: 'fallback',
    google_tts_quota: null,
    google_tts_credentials: null,
    // Matcha voice models with their usage labels, listed by the server.
    voice_models: [],
    notice: ''
  }
})

export const refreshingGoogleVoices = ref(false)
export const updatingGoogleQuota = ref(false)
export const googleQuotaError = ref('')
export const googleVoicesError = ref('')

export const googleZhVoiceOptions = computed(() => (
  annotateGoogleVoicesWithQuota(speech.tts.google_voices, speech.tts.google_tts_quota)
))

export const googleEnVoiceOptions = computed(() => (
  annotateGoogleVoicesWithQuota(speech.tts.google_english_voices, speech.tts.google_tts_quota)
))

export const googleQuotaAlert = computed(() => evaluateGoogleQuotaAlert(speech.tts))

export const sttDraft = reactive({
  type: 'whisper',
  model_size: 'base',
  language: 'zh',
  device: 'auto'
})

export const applyingStt = ref(false)

export const speechError = ref('')

export const applyingVad = ref(false)

export const comparingVad = ref(false)

export const vadError = ref('')

export const vadCompareError = ref('')

export const vadCompareResult = ref(null)

export const vadDirty = computed(() => {
  return (
    vadDraft.enabled !== vad.enabled ||
    vadDraft.type !== vad.type ||
    Number(vadDraft.threshold) !== Number(vad.threshold) ||
    Number(vadDraft.aggressiveness) !== Number(vad.aggressiveness) ||
    Number(vadDraft.min_silence_ms) !== Number(vad.min_silence_ms) ||
    vadDraft.asr_mode !== vad.asr_mode
  )
})

export const sttDirty = computed(() => (
  sttDraft.type !== speech.stt.type ||
  sttDraft.model_size !== speech.stt.model_size ||
  sttDraft.language !== speech.stt.language ||
  sttDraft.device !== speech.stt.device
))

export const STT_ENGINE_FALLBACK = [
  { id: 'whisper', label: 'Whisper' }
]

export const sttEngineOptions = computed(() => {
  const available = Array.isArray(speech.stt.engines) && speech.stt.engines.length
    ? speech.stt.engines
    : STT_ENGINE_FALLBACK
  return available.some((engine) => engine.id === sttDraft.type)
    ? available
    : [{ id: sttDraft.type, label: sttDraft.type }, ...available]
})

// The form follows each engine's server entry (its models), so adding or
// replacing an engine needs no console change.
export const selectedSttEngine = computed(() => sttEngineOptions.value.find((engine) => engine.id === sttDraft.type) || null)

export const sttModelOptions = computed(() => (
  selectedSttEngine.value?.models || speech.stt.models_by_engine?.[sttDraft.type] || []
))

export const selectedVadEngine = computed(() => {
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
    const quota = data.tts.google_tts_quota ?? data.tts.google_quota ?? speech.tts.google_tts_quota
    const credentials = data.tts.google_tts_credentials ?? data.tts.google_credentials ?? speech.tts.google_tts_credentials
    speech.tts.google_tts_quota = quota || null
    speech.tts.google_tts_credentials = credentials || null
    if (Array.isArray(data.tts.google_voices)) {
      speech.tts.google_voices = annotateGoogleVoicesWithQuota(data.tts.google_voices, quota)
    }
    if (Array.isArray(data.tts.google_english_voices)) {
      speech.tts.google_english_voices = annotateGoogleVoicesWithQuota(data.tts.google_english_voices, quota)
    }
  }
}

function applyGoogleQuotaState(data) {
  if (!data) return
  if (data.quota) {
    speech.tts.google_tts_quota = data.quota
    speech.tts.google_voices = annotateGoogleVoicesWithQuota(speech.tts.google_voices, data.quota)
    speech.tts.google_english_voices = annotateGoogleVoicesWithQuota(speech.tts.google_english_voices, data.quota)
  }
  if (data.credentials) {
    speech.tts.google_tts_credentials = data.credentials
  }
}

export async function loadGoogleTtsQuota() {
  googleQuotaError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings/google_tts_quota', { cache: 'no-store' }))
    applyGoogleQuotaState(data)
    return data
  } catch (error) {
    googleQuotaError.value = error.message
    throw error
  }
}

export async function updateGoogleTtsQuota(payload) {
  updatingGoogleQuota.value = true
  googleQuotaError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings/google_tts_quota', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    applyGoogleQuotaState(data)
    return data
  } catch (error) {
    googleQuotaError.value = error.message
    throw error
  } finally {
    updatingGoogleQuota.value = false
  }
}

export async function refreshGoogleTtsVoices() {
  refreshingGoogleVoices.value = true
  googleVoicesError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings/google_tts_voices/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    }))
    const quota = data?.quota || speech.tts.google_tts_quota
    const zhList = data?.voices?.['zh-TW'] ?? data?.zh_tw
    const enList = data?.voices?.['en-US'] ?? data?.en_us
    const source = data?.voices?.source ?? data?.source
    if (Array.isArray(zhList)) {
      speech.tts.google_voices = annotateGoogleVoicesWithQuota(zhList, quota)
    }
    if (Array.isArray(enList)) {
      speech.tts.google_english_voices = annotateGoogleVoicesWithQuota(enList, quota)
    }
    if (source) speech.tts.google_voices_source = source
    applyGoogleQuotaState(data)
    return data
  } catch (error) {
    googleVoicesError.value = error.message
    throw error
  } finally {
    refreshingGoogleVoices.value = false
  }
}

export async function loadSpeechSettings() {
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech'))
    applySpeechSnapshot(data)
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  }
}

export async function applySttSettings() {
  applyingStt.value = true
  speechError.value = ''
  try {
    const data = await parseJson(await fetch('/api/speech/stt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(sttDraft)
    }))
    if (data.pending) return data
    applySpeechSnapshot({ stt: data })
    return data
  } catch (error) {
    speechError.value = error.message
    throw error
  } finally {
    applyingStt.value = false
  }
}

// The voice fields a preview sends; the server resolves them as a voice-model ID or an Edge/Google voice name.
export function previewVoiceFields(tts) {
  const fields = { type: tts.type, ref_file: tts.ref_file || '' }
  if (tts.speaking_rate !== undefined && tts.speaking_rate !== null) {
    fields.speaking_rate = Number(tts.speaking_rate)
  }
  return fields
}

// Synthesize a short sentence with a profile's unsaved voice; resolves to a WAV data URI.
export async function previewProfileVoice(tts) {
  try {
    const data = await parseJson(await fetch('/api/speech/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tts: previewVoiceFields(tts) })
    }))
    return data.audio
  } catch (error) {
    if (error.status === 429 || error.payload?.reason === 'google_tts_quota_exceeded') {
      void loadGoogleTtsQuota().catch(() => {})
    }
    throw error
  }
}

export async function loadVadSettings() {
  vadError.value = ''
  try {
    const data = await parseJson(await fetch('/api/vad'))
    if (data.pending) return data
    applyVadSnapshot(data)
    return data
  } catch (error) {
    vadError.value = error.message
    throw error
  }
}

export async function compareVadEngines(file) {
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

export async function applyVadSettings() {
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
    if (data.pending) return data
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
