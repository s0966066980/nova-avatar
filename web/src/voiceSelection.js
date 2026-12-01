// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Voice choices of an avatar profile. Edge TTS names a server-side voice;
// Matcha names a voice model listed by the server.

export const DEFAULT_EDGE_VOICE = 'zh-TW-HsiaoChenNeural'
export const DEFAULT_EDGE_ENGLISH_VOICE = 'en-US-JennyNeural'
export const DEFAULT_GOOGLE_VOICE = 'cmn-TW-Wavenet-A'
export const DEFAULT_GOOGLE_ENGLISH_VOICE = 'en-US-Neural2-F'
export const EDGE_VOICES = [
  { id: DEFAULT_EDGE_VOICE, name: 'HsiaoChen', isDefault: true },
  { id: 'zh-TW-HsiaoYuNeural', name: 'HsiaoYu', isDefault: false },
  { id: 'zh-TW-YunJheNeural', name: 'YunJhe', isDefault: false }
]
export const GOOGLE_VOICES = [
  { id: DEFAULT_GOOGLE_VOICE, name: 'cmn-TW-Wavenet-A', gender: 'female', label: '台灣華語 WaveNet A（女聲）' },
  { id: 'cmn-TW-Wavenet-B', name: 'cmn-TW-Wavenet-B', gender: 'male', label: '台灣華語 WaveNet B（男聲）' },
  { id: 'cmn-TW-Wavenet-C', name: 'cmn-TW-Wavenet-C', gender: 'male', label: '台灣華語 WaveNet C（男聲）' },
  { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', label: '台灣華語 Standard A（女聲）' },
  { id: 'cmn-TW-Standard-B', name: 'cmn-TW-Standard-B', gender: 'male', label: '台灣華語 Standard B（男聲）' },
  { id: 'cmn-TW-Standard-C', name: 'cmn-TW-Standard-C', gender: 'male', label: '台灣華語 Standard C（男聲）' }
]
export const GOOGLE_ENGLISH_VOICES = [
  { id: DEFAULT_GOOGLE_ENGLISH_VOICE, name: 'en-US-Neural2-F', gender: 'female', label: 'Neural2 F（美式女聲）' },
  { id: 'en-US-Neural2-D', name: 'en-US-Neural2-D', gender: 'male', label: 'Neural2 D（美式男聲）' },
  { id: 'en-US-Wavenet-F', name: 'en-US-Wavenet-F', gender: 'female', label: 'WaveNet F（美式女聲）' },
  { id: 'en-US-Wavenet-D', name: 'en-US-Wavenet-D', gender: 'male', label: 'WaveNet D（美式男聲）' }
]
// What an engine's voice is chosen from, as the server's engine catalog declares
// it (``speech.tts.engines[].voice_source``); the console never names an engine.
export const VOICE_SOURCE = { EDGE: 'edge_voice', MODEL: 'voice_model', GOOGLE: 'google_voice' }

export const voiceSourceOf = (engines, type) =>
  (Array.isArray(engines) ? engines : []).find(item => item.id === type)?.voice_source || VOICE_SOURCE.EDGE

// Switch engines without carrying the other engine's voice over: an Edge voice
// name is not a voice-model ID, and an engine that uses a voice model gets none
// picked for it.
export function switchTtsEngine(tts, engine, engines) {
  if (tts.type === engine) return
  tts.type = engine
  const source = voiceSourceOf(engines, engine)
  if (source === VOICE_SOURCE.MODEL) {
    tts.ref_file = ''
  } else if (source === VOICE_SOURCE.GOOGLE) {
    tts.ref_file = DEFAULT_GOOGLE_VOICE
    const enVoice = String(tts.voice_en_us || '').trim()
    if (!enVoice || /Neural$/i.test(enVoice) || !enVoice.startsWith('en-US-')) {
      tts.voice_en_us = DEFAULT_GOOGLE_ENGLISH_VOICE
    }
    if (tts.speaking_rate === undefined || tts.speaking_rate === null || !Number.isFinite(Number(tts.speaking_rate))) {
      tts.speaking_rate = 1.0
    }
  } else {
    tts.ref_file = DEFAULT_EDGE_VOICE
    const enVoice = String(tts.voice_en_us || '').trim()
    if (!enVoice || !/^en-.*Neural$/i.test(enVoice)) {
      tts.voice_en_us = DEFAULT_EDGE_ENGLISH_VOICE
    }
  }
}

// A voice model's name followed by its usage label, e.g. "Development only".
export const voiceModelLabel = model => `${model.name} · ${model.usage}`
// A saved choice whose voice model is no longer listed stays chosen until the admin changes it.
export const missingVoiceModelLabel = id => `${id}（未安裝的聲線模型）`

// Quality measured in the 2026-11-23 bake-off (git show b2b610b:.scratch/matcha-voice/spec.md):
// 500 sentences, CPU with 4 threads, MuseTalk not loaded.
const MEASURED_VOICE_MODELS = {
  'zh-tw-hsiaochen-edge': { cer: '13.2%', wer: '5.6%', firstAudio: '0.05' }
}

// ``t`` is useI18n's translate; '' for a voice model that was never measured.
export function voiceModelMeasurement(t, id) {
  const measured = MEASURED_VOICE_MODELS[id]
  if (!measured) return ''
  return Object.entries(measured).reduce((text, [key, value]) => text.replace(`{${key}}`, value), t('settings.voiceModels.measured'))
}

// Why ``tts`` cannot be saved yet; '' when it can. ``voiceModels`` are the listed
// voice models; ``engines`` is the server's engine catalog, which says what the
// engine's voice comes from.
export function ttsVoiceProblem(tts, voiceModels = [], engines = []) {
  const source = voiceSourceOf(engines, tts?.type)
  if (source === VOICE_SOURCE.MODEL) {
    return voiceModelProblem(tts.ref_file, voiceModels)
  }
  if (source === VOICE_SOURCE.GOOGLE) {
    if (!tts?.ref_file) return '請選擇 Google Cloud TTS 聲線'
    const rawRate = tts.speaking_rate
    if (rawRate !== undefined && rawRate !== null && rawRate !== '') {
      const rate = Number(rawRate)
      if (typeof rawRate === 'boolean' || !Number.isFinite(rate) || rate < 0.25 || rate > 4.0) {
        return '語速倍率須介於 0.25 到 4.0 之間'
      }
    }
  }
  return ''
}

function voiceModelProblem(id, voiceModels) {
  if (!id) return '請選擇聲線模型'
  if ((Array.isArray(voiceModels) ? voiceModels : []).some(model => model.id === id)) return ''
  return '所選聲線模型不在已安裝的聲線模型中；請重新選擇，或把附使用限制標示的聲線模型複製到 models/tts'
}
