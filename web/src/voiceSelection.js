// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from './composables/useI18n.js'
// Voice choices of an avatar profile: Edge TTS and Google Cloud TTS each name a server-side voice.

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
export const VOICE_SOURCE = { EDGE: 'edge_voice', GOOGLE: 'google_voice' }

export const voiceSourceOf = (engines, type) =>
  (Array.isArray(engines) ? engines : []).find(item => item.id === type)?.voice_source || VOICE_SOURCE.EDGE

// Switch engines without carrying the other engine's voice over.
export function switchTtsEngine(tts, engine, engines) {
  if (tts.type === engine) return
  tts.type = engine
  const source = voiceSourceOf(engines, engine)
  if (source === VOICE_SOURCE.GOOGLE) {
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

// Why ``tts`` cannot be saved yet; '' when it can. ``engines`` is the server's
// engine catalog, which says what the engine's voice comes from.
export function ttsVoiceProblem(tts, engines = []) {
  const source = voiceSourceOf(engines, tts?.type)
  if (source === VOICE_SOURCE.GOOGLE) {
    if (!tts?.ref_file) return t('請選擇 Google Cloud TTS 聲線')
    const rawRate = tts.speaking_rate
    if (rawRate !== undefined && rawRate !== null && rawRate !== '') {
      const rate = Number(rawRate)
      if (typeof rawRate === 'boolean' || !Number.isFinite(rate) || rate < 0.25 || rate > 4.0) {
        return t('語速倍率須介於 0.25 到 4.0 之間')
      }
    }
  }
  return ''
}
