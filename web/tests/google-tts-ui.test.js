// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  classifyGoogleVoiceTier,
  evaluateGoogleQuotaAlert,
  formatGoogleVoiceOptionLabel,
  formatResetTimeLocal,
  shouldRefreshGoogleQuotaOnVoiceEvent,
  validateUpwardUsedOffset,
} from '../src/googleTtsQuota.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { stageErrorGuidance, stageText } from '../src/stageLocale.js'
import { isTurnCommitError } from '../src/consoleTurnCommit.js'

function makeQuotaSnapshot({
  allowOverage = false,
  standardUsed = 0,
  neural2Used = 0,
  wavenetLocked = false,
} = {}) {
  const mkTier = (tier, used, freeLimit, manuallyLocked = false) => {
    const hardStopLimit = Math.floor(freeLimit * 0.95)
    const warningThreshold = Math.floor(freeLimit * 0.8)
    const remaining = freeLimit > 0 ? Math.max(0, freeLimit - used) : 0
    const remainingPct = freeLimit > 0 ? Math.max(0, ((freeLimit - used) / freeLimit) * 100) : 0
    const warningActive = freeLimit > 0 ? used >= warningThreshold : true
    const hardStopActive = freeLimit > 0 ? used >= hardStopLimit : true
    return {
      tier,
      used,
      free_limit: freeLimit,
      remaining,
      remaining_pct: remainingPct,
      used_pct: freeLimit > 0 ? (used / freeLimit) * 100 : 0,
      warning_threshold: warningThreshold,
      hard_stop_limit: hardStopLimit,
      warning_active: warningActive,
      hard_stop_active: hardStopActive,
      manually_locked: manuallyLocked,
      blocked: manuallyLocked || (!allowOverage && hardStopActive),
    }
  }

  return {
    schema_version: 1,
    period: '2026-12',
    timezone: 'America/Los_Angeles',
    allow_overage: allowOverage,
    next_reset_at: {
      pacific: '2027-01-01T00:00:00-08:00',
      utc: '2027-01-01T08:00:00+00:00',
      taipei: '2027-01-01T16:00:00+08:00',
    },
    tiers: {
      standard: mkTier('standard', standardUsed, 4_000_000),
      wavenet: mkTier('wavenet', 0, 4_000_000, wavenetLocked),
      neural2: mkTier('neural2', neural2Used, 1_000_000),
      polyglot: mkTier('polyglot', 0, 1_000_000),
      'chirp3-hd': mkTier('chirp3-hd', 0, 1_000_000),
      studio: mkTier('studio', 0, 1_000_000),
      'instant-custom': mkTier('instant-custom', 0, 0),
      unknown: mkTier('unknown', 0, 1_000_000),
    },
  }
}

test('classifyGoogleVoiceTier 正確辨識模型階級', () => {
  assert.equal(classifyGoogleVoiceTier('cmn-TW-Standard-A'), 'standard')
  assert.equal(classifyGoogleVoiceTier('cmn-TW-Wavenet-B'), 'wavenet')
  assert.equal(classifyGoogleVoiceTier('en-US-Neural2-C'), 'neural2')
  assert.equal(classifyGoogleVoiceTier('en-US-Chirp3-HD-Aoede'), 'chirp3-hd')
  assert.equal(classifyGoogleVoiceTier('en-US-Studio-O'), 'studio')
  assert.equal(classifyGoogleVoiceTier('en-US-Polyglot-1'), 'polyglot')
  assert.equal(classifyGoogleVoiceTier('cmn-TW-Instant-Custom-1'), 'instant-custom')
  assert.equal(classifyGoogleVoiceTier('custom-unknown'), 'instant-custom')
  assert.equal(classifyGoogleVoiceTier('en-US-Experimental-1'), 'unknown')
})

test('evaluateGoogleQuotaAlert 忽略未使用的 instant-custom 並正確偵測 20% 警戒、5% 停用與超過開關', () => {
  const baseState = {
    type: 'googletts',
    ref_file: 'cmn-TW-Standard-A',
    voice_zh_tw: 'cmn-TW-Standard-A',
    voice_en_us: 'en-US-Neural2-C',
    google_voices_zh_tw: [{ id: 'cmn-TW-Standard-A', tier: 'standard' }],
    google_voices_en_us: [{ id: 'en-US-Neural2-C', tier: 'neural2' }],
    google_quota: makeQuotaSnapshot(),
  }

  // Healthy state: no false alarm from unused instant-custom (free_limit = 0)
  const healthy = evaluateGoogleQuotaAlert(baseState)
  assert.equal(healthy.visible, false)
  assert.equal(healthy.severity, 'none')

  // Active tier at <= 20% remaining triggers warning
  const warnAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_quota: makeQuotaSnapshot({ standardUsed: 3_200_000 }),
  })
  assert.equal(warnAlert.visible, true)
  assert.equal(warnAlert.severity, 'warning')
  assert.equal(warnAlert.warningTiers.length, 1)
  assert.equal(warnAlert.warningTiers[0].tier, 'standard')

  // Active or restricted tier at <= 5% remaining or manually locked triggers danger
  const blockedAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_quota: makeQuotaSnapshot({ neural2Used: 960_000, wavenetLocked: true }),
  })
  assert.equal(blockedAlert.visible, true)
  assert.equal(blockedAlert.severity, 'danger')
  assert.deepEqual(blockedAlert.blockedTiers.map((t) => t.tier).sort(), ['neural2', 'wavenet'])

  // allow_overage enabled triggers persistent GCP billing alert
  const overageAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_quota: makeQuotaSnapshot({ allowOverage: true }),
  })
  assert.equal(overageAlert.visible, true)
  assert.equal(overageAlert.allowOverage, true)
  assert.match(overageAlert.details.join(' '), /GCP|計費/)

  // Non-googletts engine does not trigger console google quota banner
  const edgeAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    type: 'edgetts',
    google_quota: makeQuotaSnapshot({ standardUsed: 3_900_000 }),
  })
  assert.equal(edgeAlert.visible, false)
})

test('formatGoogleVoiceOptionLabel 標註模型階級、剩餘百分比與停用狀態', () => {
  const normalLabel = formatGoogleVoiceOptionLabel({
    id: 'cmn-TW-Standard-A',
    name: 'cmn-TW-Standard-A',
    gender: 'female',
    tier: 'standard',
    remaining_pct: 84.5,
    blocked: false,
  })
  assert.match(normalLabel, /cmn-TW-Standard-A/)
  assert.match(normalLabel, /standard/i)
  assert.match(normalLabel, /84\.5%/)
  assert.doesNotMatch(normalLabel, /停用|鎖定/)

  const blockedLabel = formatGoogleVoiceOptionLabel({
    id: 'en-US-Neural2-C',
    name: 'en-US-Neural2-C',
    gender: 'female',
    tier: 'neural2',
    remaining_pct: 3.2,
    blocked: true,
  })
  assert.match(blockedLabel, /neural2/i)
  assert.match(blockedLabel, /3\.2%/)
  assert.match(blockedLabel, /停用|鎖定/)
})

test('validateUpwardUsedOffset 僅允許大於目前用量的正整數', () => {
  assert.equal(validateUpwardUsedOffset(100, 100).valid, false)
  assert.equal(validateUpwardUsedOffset(99, 100).valid, false)
  assert.equal(validateUpwardUsedOffset(0, 0).valid, false)
  assert.equal(validateUpwardUsedOffset(-5, 0).valid, false)
  assert.equal(validateUpwardUsedOffset(12.5, 0).valid, false)
  assert.equal(validateUpwardUsedOffset('abc', 0).valid, false)

  const ok = validateUpwardUsedOffset('250', 100)
  assert.equal(ok.valid, true)
  assert.equal(ok.value, 250)
})

test('formatResetTimeLocal 回傳有效的本地重置時間字串', () => {
  const formatted = formatResetTimeLocal({
    utc: '2027-01-01T08:00:00+00:00',
    pacific: '2027-01-01T00:00:00-08:00',
  }, 'zh-TW')
  assert.ok(formatted.length > 0)
  assert.match(formatted, /2027/)
  assert.equal(formatResetTimeLocal(null), '')
})

async function withGoogleSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const requests = []
  let quota = makeQuotaSnapshot()
  let convDefaults = {
    locale: 'zh-TW',
    history_max_messages: 20,
    voice_zh_tw: 'cmn-TW-Standard-A',
    voice_en_us: 'en-US-Neural2-C',
  }
  const makeVoices = (q) => ({
    zh: [
      {
        id: 'cmn-TW-Standard-A',
        name: 'cmn-TW-Standard-A',
        gender: 'female',
        tier: 'standard',
        remaining_pct: q.tiers.standard.remaining_pct,
        blocked: q.tiers.standard.blocked,
      },
      {
        id: 'cmn-TW-Wavenet-A',
        name: 'cmn-TW-Wavenet-A',
        gender: 'female',
        tier: 'wavenet',
        remaining_pct: q.tiers.wavenet.remaining_pct,
        blocked: q.tiers.wavenet.blocked,
      },
    ],
    en: [
      {
        id: 'en-US-Standard-C',
        name: 'en-US-Standard-C',
        gender: 'female',
        tier: 'standard',
        remaining_pct: q.tiers.standard.remaining_pct,
        blocked: q.tiers.standard.blocked,
      },
      {
        id: 'en-US-Neural2-C',
        name: 'en-US-Neural2-C',
        gender: 'female',
        tier: 'neural2',
        remaining_pct: q.tiers.neural2.remaining_pct,
        blocked: q.tiers.neural2.blocked,
      },
    ],
  })

  globalThis.fetch = async (url, options = {}) => {
    const method = (options.method || 'GET').toUpperCase()
    const body = options.body ? JSON.parse(options.body) : null
    requests.push({ url, method, body })

    if (url === '/api/speech' && method === 'GET') {
      const voices = makeVoices(quota)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            stt: { type: 'whisper', model_size: 'base', language: 'zh', device: 'auto' },
            tts: {
              type: 'googletts',
              ref_file: convDefaults.voice_zh_tw,
              voice_zh_tw: convDefaults.voice_zh_tw,
              voice_en_us: convDefaults.voice_en_us,
              speaking_rate: 1.15,
              google_credentials_ready: true,
              google_credentials_hint: '已就緒（來源：config/google_tts.env）',
              google_voices_zh_tw: voices.zh,
              google_voices_en_us: voices.en,
              google_voices_source: 'api',
              google_quota: quota,
            },
          },
        }),
      }
    }
    if (url === '/api/conversations' && method === 'GET') {
      const voices = makeVoices(quota)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            defaults: convDefaults,
            voices: { 'zh-TW': voices.zh, 'en-US': voices.en },
            sessions: [],
          },
        }),
      }
    }
    if (url === '/api/conversations/defaults' && method === 'POST') {
      convDefaults = { ...convDefaults, ...body }
      return { ok: true, status: 200, json: async () => ({ code: 0, data: convDefaults }) }
    }
    if (url === '/api/speech/tts' && method === 'POST') {
      const voices = makeVoices(quota)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            type: body.type,
            ref_file: body.ref_file,
            voice_zh_tw: body.voice_zh_tw,
            voice_en_us: body.voice_en_us,
            speaking_rate: body.speaking_rate,
            google_credentials_ready: true,
            google_credentials_hint: '已就緒（來源：config/google_tts.env）',
            google_voices_zh_tw: voices.zh,
            google_voices_en_us: voices.en,
            google_quota: quota,
          },
        }),
      }
    }
    if (url === '/api/tts/google/quota' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: { quota, credentials: { ready: true } },
        }),
      }
    }
    if (url === '/api/tts/google/quota' && method === 'POST') {
      if (body.used_offset !== undefined && body.used_offset <= (quota.tiers[body.tier]?.used || 0)) {
        return {
          ok: false,
          status: 400,
          json: async () => ({ code: -1, msg: '僅支援向上調整用量' }),
        }
      }
      quota = makeQuotaSnapshot({
        allowOverage: body.allow_overage ?? quota.allow_overage,
        standardUsed: body.tier === 'standard' && body.used_offset ? body.used_offset : quota.tiers.standard.used,
        neural2Used: body.tier === 'neural2' && body.used_offset ? body.used_offset : quota.tiers.neural2.used,
        wavenetLocked: body.tier === 'wavenet' && typeof body.locked === 'boolean' ? body.locked : quota.tiers.wavenet.manually_locked,
      })
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: { quota, credentials: { ready: true } },
        }),
      }
    }
    if (url === '/api/tts/google/voices/refresh' && method === 'POST') {
      const voices = makeVoices(quota)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            zh_tw: voices.zh,
            en_us: voices.en,
            voices: { 'zh-TW': voices.zh, 'en-US': voices.en },
            source: 'api',
            cached: false,
            credentials: { ready: true },
            quota,
          },
        }),
      }
    }
    throw new Error(`Unexpected request: ${method} ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await run({ settings, requests, setQuota: (next) => { quota = next } })
  } finally {
    globalThis.fetch = originalFetch
  }
}

test('useRuntimeSettings 載入與套用 Google Cloud TTS 雙語聲線、語速與額度護欄狀態', async () => {
  await withGoogleSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()
    assert.equal(settings.speech.tts.type, 'googletts')
    assert.equal(settings.speech.tts.speaking_rate, 1.15)
    assert.equal(settings.ttsDraft.speaking_rate, 1.15)
    assert.equal(settings.speech.tts.google_credentials_ready, true)
    assert.equal(settings.googleZhVoiceOptions.value.length, 2)
    assert.equal(settings.googleEnVoiceOptions.value.length, 2)
    assert.equal(settings.ttsDirty.value, false)

    settings.ttsDraft.speaking_rate = 1.35
    settings.ttsDraft.ref_file = 'cmn-TW-Wavenet-A'
    assert.equal(settings.ttsDirty.value, true)

    await settings.applyTtsSettings()
    const ttsPost = requests.find((r) => r.url === '/api/speech/tts' && r.method === 'POST')
    assert.equal(ttsPost.body.speaking_rate, 1.35)
    assert.equal(ttsPost.body.voice_zh_tw, 'cmn-TW-Wavenet-A')
    const convPost = requests.find((r) => r.url === '/api/conversations/defaults' && r.method === 'POST')
    assert.ok(convPost, 'googletts should also sync /api/conversations/defaults')
    assert.equal(convPost.body.voice_zh_tw, 'cmn-TW-Wavenet-A')
    assert.equal(convPost.body.voice_en_us, 'en-US-Neural2-C')
  })
})

test('useRuntimeSettings 支援額度查詢、更新 allow_overage／向上校正／手動鎖定與聲線重新載入', async () => {
  await withGoogleSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()

    await settings.updateGoogleTtsQuota({ tier: 'wavenet', locked: true })
    assert.equal(settings.speech.tts.google_quota.tiers.wavenet.manually_locked, true)
    assert.equal(settings.speech.tts.google_quota.tiers.wavenet.blocked, true)
    assert.equal(
      settings.googleZhVoiceOptions.value.find((v) => v.id === 'cmn-TW-Wavenet-A')?.blocked,
      true
    )
    assert.equal(settings.googleQuotaAlert.value.visible, true)
    assert.equal(settings.googleQuotaAlert.value.severity, 'danger')

    await settings.updateGoogleTtsQuota({ allow_overage: true })
    assert.equal(settings.speech.tts.google_quota.allow_overage, true)
    assert.equal(settings.googleQuotaAlert.value.allowOverage, true)

    await settings.updateGoogleTtsQuota({ tier: 'standard', used_offset: 3_300_000 })
    assert.equal(settings.speech.tts.google_quota.tiers.standard.used, 3_300_000)

    await assert.rejects(
      settings.updateGoogleTtsQuota({ tier: 'standard', used_offset: 100 }),
      /向上調整/
    )

    await settings.refreshGoogleTtsVoices()
    assert.ok(requests.some((r) => r.url === '/api/tts/google/voices/refresh' && r.method === 'POST'))

    await settings.loadGoogleTtsQuota()
    assert.ok(requests.some((r) => r.url === '/api/tts/google/quota' && r.method === 'GET'))
  })
})

test('stageLocale 對 google_tts_quota_exceeded 顯示非計費訪客提示並引導聯絡管理員檢查語音設定', () => {
  const zhMsg = stageText('google_tts_quota_exceeded', 'zh-TW')
  const enMsg = stageText('google_tts_quota_exceeded', 'en-US')
  assert.match(zhMsg, /管理員|管理人員/)
  assert.match(zhMsg, /語音/)
  assert.doesNotMatch(zhMsg, /GCP|計費|帳單|額度|Google/)

  assert.match(enMsg, /administrator/i)
  assert.match(enMsg, /speech|voice/i)
  assert.doesNotMatch(enMsg, /GCP|billing|quota|Google/i)

  const guide = stageErrorGuidance('google_tts_quota_exceeded', 'zh-TW')
  assert.equal(guide.message, zhMsg)
  assert.equal(guide.actionKind, 'dismiss')
})

test('locales 與 consoleTurnCommit 映射 google_tts_quota_exceeded', () => {
  assert.equal(isTurnCommitError('google_tts_quota_exceeded'), true)
  for (const file of ['../src/locales/zh-TW.js', '../src/locales/en-US.js', '../src/locales/zh-CN.js']) {
    const content = readFileSync(new URL(file, import.meta.url), 'utf8')
    assert.match(content, /googleTtsQuotaExceeded:/)
  }
})

test('SettingsPanel 整合 Google Cloud TTS 引擎選項、伺服器端憑證狀態、雙語聲線與語速控制，且無瀏覽器金鑰輸入', () => {
  const panel = readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(panel, /<option value="googletts">/)
  assert.match(panel, /ttsDraft\.type === 'googletts'/)
  assert.match(panel, /google_credentials_ready/)
  assert.match(panel, /google_credentials_hint/)
  assert.match(panel, /config\/google_tts\.env/)
  assert.match(panel, /googleZhVoiceOptions/)
  assert.match(panel, /googleEnVoiceOptions/)
  assert.match(panel, /formatGoogleVoiceOptionLabel/)
  assert.match(panel, /:disabled="Boolean\(voice\.blocked\)"/)
  assert.match(panel, /重新載入聲線/)
  assert.match(panel, /refreshGoogleTtsVoices/)
  assert.match(panel, /id="tts-google-speaking-rate"[\s\S]*min="0\.25"[\s\S]*max="4\.0"[\s\S]*v-model\.number="ttsDraft\.speaking_rate"/)
  assert.match(panel, /GoogleTtsQuotaCard/)

  // Security: no browser-side API key or service-account JSON input/upload
  assert.doesNotMatch(panel, /google.*api[_-]?key|service[_-]?account.*json/i)
  assert.doesNotMatch(panel, /type="file"[^>]*google/i)
  const quotaCardTag = panel.match(/<GoogleTtsQuotaCard[\s\S]*?\/>/)?.[0] || ''
  assert.ok(quotaCardTag, 'SettingsPanel must render <GoogleTtsQuotaCard />')
  assert.doesNotMatch(quotaCardTag, /@notification/)
})

test('GoogleTtsQuotaCard 顯示額度護欄進度、GCP 計費警語、向上校正與手動鎖定，且不提供清零按鈕', () => {
  const card = readFileSync(new URL('../src/components/GoogleTtsQuotaCard.vue', import.meta.url), 'utf8')
  assert.match(card, /role="progressbar"/)
  assert.match(card, /hard_stop_limit/)
  assert.match(card, /free_limit/)
  assert.match(card, /remaining_pct/)
  assert.match(card, /formatResetTimeLocal/)
  assert.match(card, /allow_overage/)
  assert.match(card, /GCP|計費/)
  assert.match(card, /每月\s*1\s*日.*Pacific|US Pacific/)
  assert.match(card, /validateUpwardUsedOffset/)
  assert.match(card, /used_offset/)
  assert.match(card, /manually_locked/)

  assert.doesNotMatch(card, /defineEmits\(\[[^\]]*'notification'/)
  assert.doesNotMatch(card, /一鍵清零|歸零額度|resetQuota|used_offset:\s*0/)
  assert.doesNotMatch(card, /type="password"|type="file"|api[_-]?key/i)
})

test('App.vue 顯示控制台限定 Google TTS 額度警戒橫幅與錯誤映射，且 stage.html 完全不暴露計費／額度資訊', () => {
  const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
  const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')

  assert.match(app, /googleQuotaAlert/)
  assert.match(app, /id="googleTtsQuotaBanner"/)
  assert.match(app, /google_tts_quota_exceeded:\s*'notifications\.googleTtsQuotaExceeded'/)
  assert.match(app, /speech\?\.tts\?\.type/)
  assert.match(app, /shouldRefreshGoogleQuotaOnVoiceEvent/)

  assert.doesNotMatch(stageHtml, /googleQuotaAlert|google_quota|allow_overage|googleTtsQuotaBanner|GCP\s*計費/)
})

test('shouldRefreshGoogleQuotaOnVoiceEvent 在 Google TTS 輪次結束／idle／超額時觸發額度更新', () => {
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_committed' }, 'googletts'), true)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_cancelled' }, 'googletts'), true)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'idle' }, 'googletts'), true)
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'error', error: 'google_tts_quota_exceeded' }, 'googletts'),
    true
  )
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_committed' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_cancelled' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'idle' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'listening' }, 'googletts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'speaking_start' }, 'googletts'), false)
})

test('useRuntimeSettings 載入 en-US Google TTS 與預設 language="Chinese" 時 ttsDirty 保持 false', async () => {
  await withGoogleSpeechFetch(async ({ settings }) => {
    const innerFetch = globalThis.fetch
    globalThis.fetch = async (url, options = {}) => {
      if (url === '/api/speech') {
        const res = await innerFetch(url, options)
        const json = await res.json()
        json.data.tts.ref_file = 'en-US-Neural2-C'
        json.data.tts.language = 'Chinese'
        return { ok: true, status: 200, json: async () => json }
      }
      if (url === '/api/conversations') {
        return { ok: true, status: 200, json: async () => ({ code: 0, data: {} }) }
      }
      return innerFetch(url, options)
    }

    await settings.loadSpeechSettings()
    await Promise.resolve()

    assert.equal(settings.speech.tts.type, 'googletts')
    assert.equal(settings.speech.tts.ref_file, 'en-US-Neural2-C')
    assert.equal(settings.ttsDraft.ref_file, 'en-US-Neural2-C')
    assert.equal(settings.speech.tts.language, 'Chinese')
    assert.equal(settings.ttsDraft.language, 'Chinese')
    assert.equal(settings.ttsDirty.value, false)
  })
})
