// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from './composables/useI18n.js'
// Voice choices of an avatar profile: every engine names a server-side voice.

export const DEFAULT_EDGE_VOICE = 'zh-TW-HsiaoChenNeural'
export const DEFAULT_GOOGLE_VOICE = 'cmn-TW-Wavenet-A'
// The voices of the conversation languages other than Chinese (``ref_file``).
export const FOREIGN_VOICES = [
  { locale: 'en-US', field: 'voice_en_us', edge: 'en-US-JennyNeural', google: 'en-US-Neural2-F',
    label: '英文聲音', choose: '請選擇英文聲音', preview: '試聽英文聲音' },
  { locale: 'ja-JP', field: 'voice_ja_jp', edge: 'ja-JP-NanamiNeural', google: 'ja-JP-Standard-A',
    label: '日文聲音', choose: '請選擇日文聲音', preview: '試聽日文聲音' },
  { locale: 'ko-KR', field: 'voice_ko_kr', edge: 'ko-KR-SunHiNeural', google: 'ko-KR-Standard-A',
    label: '韓文聲音', choose: '請選擇韓文聲音', preview: '試聽韓文聲音' }
]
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
// What an engine's voice is chosen from, as the server's engine catalog declares
// it (``speech.tts.engines[].voice_source``); the console never names an engine.
export const VOICE_SOURCE = { EDGE: 'edge_voice', GOOGLE: 'google_voice', MAGPIE: 'magpie_voice' }

// The source a saved voice name belongs to.
const sourceOfVoice = id => /-Magpie-/.test(id) ? VOICE_SOURCE.MAGPIE
  : /Neural$/i.test(id) ? VOICE_SOURCE.EDGE : VOICE_SOURCE.GOOGLE
const magpieDefault = locale => `${locale}-Magpie-Aria`

export const voiceSourceOf = (engines, type) =>
  (Array.isArray(engines) ? engines : []).find(item => item.id === type)?.voice_source || VOICE_SOURCE.EDGE

// Switch engines without carrying the other engine's voices over.
export function switchTtsEngine(tts, engine, engines) {
  if (tts.type === engine) return
  tts.type = engine
  const source = voiceSourceOf(engines, engine)
  const google = source === VOICE_SOURCE.GOOGLE
  const magpie = source === VOICE_SOURCE.MAGPIE
  tts.ref_file = google ? DEFAULT_GOOGLE_VOICE : magpie ? magpieDefault('zh-TW') : DEFAULT_EDGE_VOICE
  for (const voice of FOREIGN_VOICES) {
    const current = String(tts[voice.field] || '').trim()
    if (!current.startsWith(voice.locale.slice(0, 3)) || sourceOfVoice(current) !== source) {
      tts[voice.field] = google ? voice.google : magpie ? magpieDefault(voice.locale) : voice.edge
    }
  }
  if (google && (tts.speaking_rate === undefined || tts.speaking_rate === null || !Number.isFinite(Number(tts.speaking_rate)))) {
    tts.speaking_rate = 1.0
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
