// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Voice choices of an avatar profile. Edge TTS names a server-side voice;
// Matcha names a voice model listed by the server.

export const DEFAULT_EDGE_VOICE = 'zh-TW-HsiaoChenNeural'
export const EDGE_VOICES = [
  { id: DEFAULT_EDGE_VOICE, name: 'HsiaoChen', isDefault: true },
  { id: 'zh-TW-HsiaoYuNeural', name: 'HsiaoYu', isDefault: false },
  { id: 'zh-TW-YunJheNeural', name: 'YunJhe', isDefault: false }
]
// What an engine's voice is chosen from, as the server's engine catalog declares
// it (``speech.tts.engines[].voice_source``); the console never names an engine.
export const VOICE_SOURCE = { EDGE: 'edge_voice', MODEL: 'voice_model' }

export const voiceSourceOf = (engines, type) =>
  (Array.isArray(engines) ? engines : []).find(item => item.id === type)?.voice_source || VOICE_SOURCE.EDGE

// Switch engines without carrying the other engine's voice over: an Edge voice
// name is not a voice-model ID, and an engine that uses a voice model gets none
// picked for it.
export function switchTtsEngine(tts, engine, engines) {
  if (tts.type === engine) return
  tts.type = engine
  tts.ref_file = voiceSourceOf(engines, engine) === VOICE_SOURCE.MODEL ? '' : DEFAULT_EDGE_VOICE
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
  if (voiceSourceOf(engines, tts?.type) !== VOICE_SOURCE.MODEL) return ''
  return voiceModelProblem(tts.ref_file, voiceModels)
}

function voiceModelProblem(id, voiceModels) {
  if (!id) return '請選擇聲線模型'
  if ((Array.isArray(voiceModels) ? voiceModels : []).some(model => model.id === id)) return ''
  return '所選聲線模型不在已安裝的聲線模型中；請重新選擇，或把附使用限制標示的聲線模型複製到 models/tts'
}
