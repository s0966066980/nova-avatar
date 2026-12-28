// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from './composables/useI18n.js'
/** Pure helpers for Google Cloud TTS voice labels and credentials hints. */

const TIER_PATTERNS = [
  ['instant-custom', /(?:^|[-_\s:])(?:instant[-_\s]*)?custom(?:$|[-_\s:])/],
  ['chirp3-hd', /(?:^|[-_\s:])chirp(?:\s*3)?[-_\s:]*hd(?:$|[-_\s:])/],
  ['standard', /(?:^|[-_\s:])standard(?:$|[-_\s:])/],
  ['wavenet', /(?:^|[-_\s:])wavenet(?:$|[-_\s:])/],
  ['neural2', /(?:^|[-_\s:])neural2(?:$|[-_\s:])/],
  ['polyglot', /(?:^|[-_\s:])polyglot(?:$|[-_\s:])/],
  ['studio', /(?:^|[-_\s:])studio(?:$|[-_\s:])/],
]

export const GOOGLE_CREDENTIALS_HINT = '請於伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）或環境變數 NOVA_GOOGLE_TTS_CREDENTIALS。'

export function classifyGoogleVoiceTier(voiceName) {
  if (typeof voiceName !== 'string') return 'unknown'
  const normalized = voiceName.trim().toLowerCase()
  if (!normalized) return 'unknown'
  for (const [tier, pattern] of TIER_PATTERNS) {
    if (pattern.test(normalized)) return tier
  }
  return 'unknown'
}

export function formatGoogleVoiceOptionLabel(voice) {
  if (!voice) return ''
  const name = voice.name || voice.id || ''
  const genderLabel = voice.gender === 'female' ? t('女聲') : voice.gender === 'male' ? t('男聲') : t('中性')
  const tier = voice.tier || classifyGoogleVoiceTier(voice.id || name)
  return t('{0}（{1} · {2}）', name, genderLabel, tier)
}
