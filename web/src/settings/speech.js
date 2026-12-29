// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Speech settings: speech recognition (STT), voice activity detection (VAD) and the
// speech-synthesis catalog a role's voice is chosen from. The store in
// composables/useRuntimeSettings.js composes this with the other settings.

import { computed, reactive, ref } from 'vue'
import { t } from '../composables/useI18n.js'
import { parseJson } from './shared.js'

export const vad = reactive({
  enabled: true,
  threshold: 0.5,
  min_silence_ms: 500
})

// 面板上正在編輯的值；啟用開關會立刻提交
export const vadDraft = reactive({
  enabled: true,
  threshold: 0.5,
  min_silence_ms: 500
})

export const speech = reactive({
  stt: {
    type: 'whisper',
    model_size: 'base',
    device: 'auto',
    engines: [],
    models_by_engine: {
      whisper: ['tiny', 'base', 'small', 'medium', 'large-v3']
    }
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
    google_tts_credentials: null,
    pronunciations: [],
    notice: ''
  }
})

export const refreshingGoogleVoices = ref(false)

export const sttDraft = reactive({
  type: 'whisper',
  model_size: 'base',
  device: 'auto'
})

export const applyingStt = ref(false)

// Rules every role shares: a misread word and the spelling its voice gets instead.
export const pronunciationDraft = ref([])
const trimmedPronunciations = computed(() => pronunciationDraft.value.map(rule => ({
  source: rule.source.trim(), spoken: rule.spoken.trim()
})))

export const pronunciationDirty = computed(() => (
  JSON.stringify(trimmedPronunciations.value) !== JSON.stringify(speech.tts.pronunciations)
))

// The same checks as the server's validate_pronunciations.
export const pronunciationError = computed(() => {
  const rules = trimmedPronunciations.value
  if (rules.length > 200) return t('發音替換最多 {0} 筆', 200)
  const seen = new Set()
  for (const { source, spoken } of rules) {
    if (![source, spoken].every(text => /[\p{L}\p{N}]/u.test(text))) return t('發音替換的原文與替代寫法都要填寫可唸的文字')
    if (Math.max([...source].length, [...spoken].length) > 50) return t('發音替換每欄最多 {0} 字', 50)
    if (source === spoken) return t('發音替換的原文與替代寫法不能相同：{0}', source)
    if (seen.has(source.toLowerCase())) return t('發音替換的原文重複：{0}', source)
    seen.add(source.toLowerCase())
  }
  return ''
})

function adoptPronunciations(rules) {
  speech.tts.pronunciations = rules.map(({ source, spoken }) => ({ source, spoken }))
  pronunciationDraft.value = rules.map(({ source, spoken }) => ({ source, spoken }))
}

export async function applyPronunciations() {
  const data = await parseJson(await fetch('/api/speech/pronunciations', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pronunciations: trimmedPronunciations.value })
  }))
  adoptPronunciations(data.pronunciations)
  return data
}

export const vadDirty = computed(() => {
  return (
    vadDraft.enabled !== vad.enabled ||
    Number(vadDraft.threshold) !== Number(vad.threshold) ||
    Number(vadDraft.min_silence_ms) !== Number(vad.min_silence_ms)
  )
})

export const sttDirty = computed(() => (
  sttDraft.type !== speech.stt.type ||
  sttDraft.model_size !== speech.stt.model_size ||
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

export function applyVadSnapshot(data) {
  if (!data) return
  Object.assign(vad, data)
  vadDraft.enabled = Boolean(data.enabled)
  vadDraft.threshold = Number(data.threshold ?? 0.5)
  vadDraft.min_silence_ms = Number(data.min_silence_ms ?? 500)
}

export function applySpeechSnapshot(data) {
  if (!data) return
  if (data.stt) {
    Object.assign(speech.stt, data.stt)
    Object.assign(sttDraft, {
      type: data.stt.type,
      model_size: data.stt.model_size,
      device: data.stt.device
    })
  }
  if (data.tts) {
    Object.assign(speech.tts, data.tts)
    const credentials = data.tts.google_tts_credentials ?? data.tts.google_credentials ?? speech.tts.google_tts_credentials
    speech.tts.google_tts_credentials = credentials || null
    if (data.tts.pronunciations) adoptPronunciations(data.tts.pronunciations)
  }
}

export async function refreshGoogleTtsVoices() {
  refreshingGoogleVoices.value = true
  try {
    const data = await parseJson(await fetch('/api/settings/google_tts_voices/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' }
    }))
    const zhList = data?.voices?.['zh-TW'] ?? data?.zh_tw
    const enList = data?.voices?.['en-US'] ?? data?.en_us
    const source = data?.voices?.source ?? data?.source
    if (Array.isArray(zhList)) {
      speech.tts.google_voices = zhList
    }
    if (Array.isArray(enList)) {
      speech.tts.google_english_voices = enList
    }
    if (source) speech.tts.google_voices_source = source
    if (data?.credentials) speech.tts.google_tts_credentials = data.credentials
    return data
  } finally {
    refreshingGoogleVoices.value = false
  }
}

export async function loadSpeechSettings() {
  const data = await parseJson(await fetch('/api/speech'))
  applySpeechSnapshot(data)
  return data
}

export async function applySttSettings() {
  applyingStt.value = true
  try {
    const data = await parseJson(await fetch('/api/speech/stt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(sttDraft)
    }))
    if (data.pending) return data
    applySpeechSnapshot({ stt: data })
    return data
  } finally {
    applyingStt.value = false
  }
}

// The voice fields a preview sends; the server resolves them as an Edge/Google voice name.
export function previewVoiceFields(tts) {
  const fields = { type: tts.type, ref_file: tts.ref_file || '' }
  if (tts.speaking_rate !== undefined && tts.speaking_rate !== null) {
    fields.speaking_rate = Number(tts.speaking_rate)
  }
  return fields
}

// Synthesize a short sentence with a profile's unsaved voice; resolves to a WAV data URI.
// A word is spoken in a fixed sentence exactly as written, without the pronunciation rules.
export async function previewProfileVoice(tts, word) {
  const data = await parseJson(await fetch('/api/speech/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tts: previewVoiceFields(tts), word })
  }))
  return data.audio
}

export async function loadVadSettings() {
  const data = await parseJson(await fetch('/api/vad'))
  if (data.pending) return data
  applyVadSnapshot(data)
  return data
}

export async function applyVadSettings() {
  const data = await parseJson(await fetch('/api/vad', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      enabled: vadDraft.enabled,
      type: 'silero',
      threshold: Number(vadDraft.threshold),
      min_silence_ms: Number(vadDraft.min_silence_ms)
    })
  }))
  if (data.pending) return data
  applyVadSnapshot(data)
  return data
}
