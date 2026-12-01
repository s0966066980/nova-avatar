// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

/** Pure helpers for Google Cloud TTS voice tier annotation, quota alerts, credentials hints, and validation. */

export const GOOGLE_QUOTA_TIER_ORDER = [
  'standard',
  'wavenet',
  'neural2',
  'polyglot',
  'chirp3-hd',
  'studio',
  'instant-custom',
  'unknown',
]

export const TIER_DISPLAY_LABELS = {
  standard: 'Standard',
  wavenet: 'WaveNet',
  neural2: 'Neural2',
  polyglot: 'Polyglot',
  'chirp3-hd': 'Chirp 3: HD',
  studio: 'Studio',
  'instant-custom': 'Instant Custom Voice',
  unknown: '其他未分類階級',
}

const TIER_PATTERNS = [
  ['instant-custom', /(?:^|[-_\s:])(?:instant[-_\s]*)?custom(?:$|[-_\s:])/],
  ['chirp3-hd', /(?:^|[-_\s:])chirp(?:\s*3)?[-_\s:]*hd(?:$|[-_\s:])/],
  ['standard', /(?:^|[-_\s:])standard(?:$|[-_\s:])/],
  ['wavenet', /(?:^|[-_\s:])wavenet(?:$|[-_\s:])/],
  ['neural2', /(?:^|[-_\s:])neural2(?:$|[-_\s:])/],
  ['polyglot', /(?:^|[-_\s:])polyglot(?:$|[-_\s:])/],
  ['studio', /(?:^|[-_\s:])studio(?:$|[-_\s:])/],
]

const CREDENTIAL_SOURCE_LABELS = {
  env: '環境變數 Service Account JSON',
  file: 'config/google_tts.env（Service Account JSON）',
  api_key: 'API 金鑰（備援模式）',
  adc: 'Google Cloud ADC',
}

export function classifyGoogleVoiceTier(voiceName) {
  if (typeof voiceName !== 'string') return 'unknown'
  const normalized = voiceName.trim().toLowerCase()
  if (!normalized) return 'unknown'
  for (const [tier, pattern] of TIER_PATTERNS) {
    if (pattern.test(normalized)) return tier
  }
  return 'unknown'
}

export function formatTierDisplayName(tier) {
  return TIER_DISPLAY_LABELS[tier] || String(tier || 'unknown')
}

export function formatRemainingPct(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '0.0%'
  return `${Math.max(0, Math.min(100, num)).toFixed(1)}%`
}

export function formatGoogleVoiceOptionLabel(voice) {
  if (!voice) return ''
  const name = voice.name || voice.id || ''
  const genderLabel = voice.gender === 'female' ? '女聲' : voice.gender === 'male' ? '男聲' : '中性'
  const tier = voice.tier || classifyGoogleVoiceTier(voice.id || name)
  const pct = Number.isFinite(Number(voice.remaining_pct))
    ? `剩餘 ${formatRemainingPct(voice.remaining_pct)}`
    : ''
  const statusTag = voice.blocked ? ' · 已停用' : ''
  const meta = [genderLabel, tier, pct].filter(Boolean).join(' · ')
  return `${name}（${meta}${statusTag}）`
}

export function formatResetTimeLocal(nextResetAt, locale = 'zh-TW') {
  if (!nextResetAt || typeof nextResetAt !== 'object') return ''
  const iso = nextResetAt.utc || nextResetAt.pacific || nextResetAt.taipei
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return String(iso)
  try {
    return new Intl.DateTimeFormat(locale || undefined, {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZoneName: 'short',
    }).format(date)
  } catch {
    return date.toLocaleString()
  }
}

export function formatResetCountdown(nextResetAt, now = Date.now()) {
  if (!nextResetAt || typeof nextResetAt !== 'object') return ''
  const iso = nextResetAt.utc || nextResetAt.pacific || nextResetAt.taipei
  if (!iso) return ''
  const targetMs = new Date(iso).getTime()
  const nowMs = now instanceof Date ? now.getTime() : new Date(now).getTime()
  if (!Number.isFinite(targetMs) || !Number.isFinite(nowMs)) return ''
  const diffMs = targetMs - nowMs
  if (diffMs <= 0) return '即將重置'
  const totalMinutes = Math.floor(diffMs / 60_000)
  if (totalMinutes <= 0) return '即將重置'
  const days = Math.floor(totalMinutes / (24 * 60))
  const hours = Math.floor((totalMinutes % (24 * 60)) / 60)
  const minutes = totalMinutes % 60
  if (days > 0) return `剩餘 ${days} 天 ${hours} 小時`
  if (hours > 0) return `剩餘 ${hours} 小時 ${minutes} 分鐘`
  return `剩餘 ${minutes} 分鐘`
}

export function googleCredentialsHint(credentials) {
  if (!credentials || typeof credentials !== 'object' || !credentials.ready) {
    return '請於伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）或環境變數 NOVA_GOOGLE_TTS_CREDENTIALS。'
  }
  const sourceLabel = CREDENTIAL_SOURCE_LABELS[credentials.source]
  return sourceLabel ? `伺服器端憑證已就緒（來源：${sourceLabel}）。` : '伺服器端憑證已就緒。'
}

export function validateUpwardUsedOffset(rawValue, currentUsed = 0) {
  const current = Math.max(0, Number(currentUsed) || 0)
  if (typeof rawValue === 'boolean' || rawValue === '' || rawValue === null || rawValue === undefined) {
    return { valid: false, value: null, error: '請輸入大於目前用量的正整數' }
  }
  const parsed = Number(rawValue)
  if (!Number.isInteger(parsed) || parsed <= 0) {
    return { valid: false, value: null, error: '已用字元校正值必須為正整數' }
  }
  if (parsed <= current) {
    return { valid: false, value: null, error: `僅支援向上調整用量（須大於目前 ${current.toLocaleString()}）` }
  }
  return { valid: true, value: parsed, error: '' }
}

function resolveVoiceTier(voiceId, catalogs) {
  const id = String(voiceId || '').trim()
  if (!id) return null
  for (const list of catalogs) {
    const match = Array.isArray(list) ? list.find((item) => item?.id === id || item?.name === id) : null
    if (match?.tier) return match.tier
  }
  return classifyGoogleVoiceTier(id)
}

export function annotateGoogleVoicesWithQuota(voices, quota) {
  if (!Array.isArray(voices)) return []
  const tiers = quota?.tiers || {}
  const allowOverage = Boolean(quota?.allow_overage)
  return voices.map((voice) => {
    const tier = voice.tier || classifyGoogleVoiceTier(voice.id || voice.name)
    const info = tiers[tier]
    if (!info) return voice
    return {
      ...voice,
      tier,
      free_limit: Number(info.free_limit ?? voice.free_limit ?? 0),
      used: Number(info.used ?? voice.used ?? 0),
      remaining: Number(info.remaining ?? voice.remaining ?? 0),
      remaining_pct: Number(info.remaining_pct ?? voice.remaining_pct ?? 0),
      warning_active: Boolean(info.warning_active),
      hard_stop_active: Boolean(info.hard_stop_active),
      manually_locked: Boolean(info.manually_locked),
      blocked: Boolean(info.blocked),
      allow_overage: allowOverage,
    }
  })
}

export function evaluateGoogleQuotaAlert(ttsState) {
  const empty = {
    visible: false,
    severity: 'none',
    allowOverage: false,
    activeTiers: [],
    warningTiers: [],
    blockedTiers: [],
    headline: '',
    details: [],
  }
  if (!ttsState || String(ttsState.type || '').trim().toLowerCase() !== 'googletts') {
    return empty
  }
  const quota = ttsState.google_tts_quota || ttsState.google_quota
  if (!quota || typeof quota !== 'object') {
    return empty
  }

  const catalogs = [
    ttsState.google_voices || ttsState.google_voices_zh_tw,
    ttsState.google_english_voices || ttsState.google_voices_en_us,
  ]
  const candidateVoices = [
    ttsState.voice_zh_tw,
    ttsState.voice_en_us,
    ttsState.ref_file,
    ...(Array.isArray(ttsState.activeVoices) ? ttsState.activeVoices : []),
  ]
  const activeTierSet = new Set(
    candidateVoices
      .filter((voice) => {
        const v = String(voice || '').trim()
        return v.startsWith('cmn-TW-') || v.startsWith('en-US-')
      })
      .map((voice) => resolveVoiceTier(voice, catalogs))
      .filter(Boolean)
  )

  const tiersMap = quota.tiers || {}
  const allowOverage = Boolean(quota.allow_overage)
  const warningTiers = []
  const blockedTiers = []

  for (const tierKey of GOOGLE_QUOTA_TIER_ORDER) {
    const info = tiersMap[tierKey]
    if (!info) continue
    const isActive = activeTierSet.has(tierKey)
    const hasFreeQuota = Number(info.free_limit || 0) > 0
    const hasActivityOrLock = Number(info.used || 0) > 0 || Boolean(info.manually_locked)
    if (!isActive && !hasFreeQuota && !hasActivityOrLock) {
      continue
    }

    const isBlocked = Boolean(info.blocked || info.manually_locked || (!allowOverage && info.hard_stop_active))
    if (isBlocked) {
      blockedTiers.push(info)
    } else if (info.warning_active || info.hard_stop_active) {
      warningTiers.push(info)
    }
  }

  const visible = allowOverage || blockedTiers.length > 0 || warningTiers.length > 0
  if (!visible) return empty

  const severity = blockedTiers.length > 0 ? 'danger' : 'warning'
  const details = []
  if (allowOverage) {
    details.push('已開啟「允許超過免費額度」：超出每月免費額度將產生 GCP 計費（下月 1 日 US Pacific 重置時自動關閉）')
  }
  if (blockedTiers.length > 0) {
    const labels = blockedTiers.map((t) => `${formatTierDisplayName(t.tier)}（${t.manually_locked ? '手動鎖定' : `剩餘 ${formatRemainingPct(t.remaining_pct)}`}）`)
    details.push(`已停用階級（≤5% 或鎖定）：${labels.join('、')}`)
  }
  if (warningTiers.length > 0) {
    const labels = warningTiers.map((t) => `${formatTierDisplayName(t.tier)}（剩餘 ${formatRemainingPct(t.remaining_pct)}）`)
    details.push(`接近免費上限（≤20%）：${labels.join('、')}`)
  }

  const headline = blockedTiers.length > 0
    ? 'Google Cloud TTS 部分聲線階級已達 5% 停用門檻或手動鎖定'
    : allowOverage
      ? 'Google Cloud TTS 已開啟超過免費額度（可能產生 GCP 計費）'
      : 'Google Cloud TTS 免費額度剩餘不足 20%'

  return {
    visible,
    severity,
    allowOverage,
    activeTiers: Array.from(activeTierSet),
    warningTiers,
    blockedTiers,
    headline,
    details,
  }
}

function isGoogleQuotaExceededEvent(event) {
  return (
    event.error_code === 'google_tts_quota_exceeded'
    || event.error === 'google_tts_quota_exceeded'
    || event.reason === 'google_tts_quota_exceeded'
  )
}

export function shouldRefreshGoogleQuotaOnVoiceEvent(event, ttsType) {
  if (!event || typeof event !== 'object') return false
  if (event.type === 'state' && event.state === 'error' && isGoogleQuotaExceededEvent(event)) {
    return true
  }
  if (event.type === 'turn_cancelled' && isGoogleQuotaExceededEvent(event)) {
    return true
  }
  if (event.type === 'conversation_settings_error' && isGoogleQuotaExceededEvent(event)) {
    return true
  }
  if (String(ttsType || '').trim().toLowerCase() !== 'googletts') {
    return false
  }
  if (event.type === 'turn_committed' || event.type === 'turn_cancelled') {
    return true
  }
  return event.type === 'state' && event.state === 'idle'
}
