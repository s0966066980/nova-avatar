// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'
import {
  classifyGoogleVoiceTier,
  evaluateGoogleQuotaAlert,
  formatGoogleVoiceOptionLabel,
  formatResetCountdown,
  formatResetTimeLocal,
  googleCredentialsHint,
  shouldRefreshGoogleQuotaOnVoiceEvent,
  validateUpwardUsedOffset,
} from '../src/googleTtsQuota.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { previewVoiceFields } from '../src/settings/speech.js'
import { stageText } from '../src/stage/stageLocale.js'
import { STAGE_TURN_ERROR_MESSAGE, stageErrorMessage } from '../src/stage/stageErrorMessage.js'
import { isTurnCommitError } from '../src/console/consoleTurnCommit.js'
import { consoleSource } from './helpers/consoleSource.js'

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
      warning_threshold: warningThreshold,
      hard_stop_limit: hardStopLimit,
      warning_active: warningActive,
      hard_stop_active: hardStopActive,
      manually_locked: manuallyLocked,
      blocked: manuallyLocked || (!allowOverage && hardStopActive),
      allow_overage: allowOverage,
    }
  }

  return {
    schema_version: 1,
    month: '2026-12',
    timezone: 'America/Los_Angeles',
    warning_ratio: 0.8,
    hard_stop_ratio: 0.95,
    allow_overage: allowOverage,
    next_reset_at: {
      pacific: '2027-01-01T00:00:00-08:00',
      utc: '2027-01-01T08:00:00+00:00',
      taipei: '2027-01-01T16:00:00+08:00',
    },
    updated_at: '2026-12-01T00:00:00+00:00',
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
    google_voices: [{ id: 'cmn-TW-Standard-A', tier: 'standard' }],
    google_english_voices: [{ id: 'en-US-Neural2-C', tier: 'neural2' }],
    google_tts_quota: makeQuotaSnapshot(),
  }

  const healthy = evaluateGoogleQuotaAlert(baseState)
  assert.equal(healthy.visible, false)
  assert.equal(healthy.severity, 'none')

  const warnAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_tts_quota: makeQuotaSnapshot({ standardUsed: 3_200_000 }),
  })
  assert.equal(warnAlert.visible, true)
  assert.equal(warnAlert.severity, 'warning')
  assert.equal(warnAlert.warningTiers.length, 1)
  assert.equal(warnAlert.warningTiers[0].tier, 'standard')

  const blockedAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_tts_quota: makeQuotaSnapshot({ neural2Used: 960_000, wavenetLocked: true }),
  })
  assert.equal(blockedAlert.visible, true)
  assert.equal(blockedAlert.severity, 'danger')
  assert.deepEqual(blockedAlert.blockedTiers.map((t) => t.tier).sort(), ['neural2', 'wavenet'])

  const overageAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    google_tts_quota: makeQuotaSnapshot({ allowOverage: true }),
  })
  assert.equal(overageAlert.visible, true)
  assert.equal(overageAlert.allowOverage, true)
  assert.match(overageAlert.details.join(' '), /GCP|計費/)

  const edgeAlert = evaluateGoogleQuotaAlert({
    ...baseState,
    type: 'edgetts',
    google_tts_quota: makeQuotaSnapshot({ standardUsed: 3_900_000 }),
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

test('formatResetTimeLocal 與 formatResetCountdown 回傳本地重置時間與剩餘倒數', () => {
  const nextResetAt = {
    utc: '2027-01-01T08:00:00+00:00',
    pacific: '2027-01-01T00:00:00-08:00',
  }
  const formatted = formatResetTimeLocal(nextResetAt, 'zh-TW')
  assert.ok(formatted.length > 0)
  assert.match(formatted, /2027/)
  assert.equal(formatResetTimeLocal(null), '')

  assert.equal(formatResetCountdown(nextResetAt, '2026-12-16T04:00:00+00:00'), '剩餘 16 天 4 小時')
  assert.equal(formatResetCountdown(nextResetAt, '2027-01-01T02:30:00+00:00'), '剩餘 5 小時 30 分鐘')
  assert.equal(formatResetCountdown(nextResetAt, '2027-01-01T07:45:00+00:00'), '剩餘 15 分鐘')
  assert.equal(formatResetCountdown(nextResetAt, '2027-01-01T08:00:00+00:00'), '即將重置')
  assert.equal(formatResetCountdown(null), '')
})

test('googleCredentialsHint 顯示就緒狀態但不外洩路徑或金鑰', () => {
  const ready = googleCredentialsHint({ ready: true, source: 'file', reason: 'service account ready' })
  assert.match(ready, /已就緒/)
  assert.doesNotMatch(ready, /\/etc|AIza|private_key/)

  const notReady = googleCredentialsHint({ ready: false, source: 'none', reason: 'missing' })
  assert.match(notReady, /config\/google_tts\.env|NOVA_GOOGLE_TTS_CREDENTIALS/)
})

test('shouldRefreshGoogleQuotaOnVoiceEvent 在 Google TTS 輪次結束／idle／超額時觸發額度更新', () => {
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_committed' }, 'googletts'), true)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_cancelled' }, 'googletts'), true)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'idle' }, 'googletts'), true)
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'error', error: 'google_tts_quota_exceeded' }, 'googletts'),
    true
  )
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_cancelled', reason: 'google_tts_quota_exceeded' }, 'edgetts'),
    true
  )
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent(
      { type: 'turn_cancelled', reason: 'tts_error_before_commit', error_code: 'google_tts_quota_exceeded' },
      'edgetts'
    ),
    true
  )
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent(
      { type: 'turn_cancelled', reason: 'tts_error_after_commit', error_code: 'google_tts_quota_exceeded' },
      'edgetts'
    ),
    true
  )
  assert.equal(
    shouldRefreshGoogleQuotaOnVoiceEvent(
      { type: 'turn_cancelled', reason: 'tts_error_before_commit', error: 'google_tts_quota_exceeded' },
      'edgetts'
    ),
    true
  )
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_committed' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'turn_cancelled' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'idle' }, 'edgetts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'state', state: 'listening' }, 'googletts'), false)
  assert.equal(shouldRefreshGoogleQuotaOnVoiceEvent({ type: 'speaking_start' }, 'googletts'), false)
})

async function withGoogleSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const requests = []
  let quota = makeQuotaSnapshot()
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
              engines: [{ id: 'googletts', label: 'Google Cloud TTS', voice_source: 'google_voice' }],
              google_voices: voices.zh,
              google_english_voices: voices.en,
              google_tts_quota: quota,
              google_tts_credentials: { ready: true, source: 'file', reason: 'ok' },
            },
          },
        }),
      }
    }
    if (url === '/api/settings/google_tts_quota' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: { quota, credentials: { ready: true, source: 'file', reason: 'ok' } },
        }),
      }
    }
    if (url === '/api/settings/google_tts_quota' && method === 'POST') {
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
          msg: 'ok',
          data: { quota, credentials: { ready: true, source: 'file', reason: 'ok' } },
        }),
      }
    }
    if (url === '/api/settings/google_tts_voices/refresh' && method === 'POST') {
      const voices = makeVoices(quota)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            voices: { 'zh-TW': voices.zh, 'en-US': voices.en, source: 'api', cached: false },
            credentials: { ready: true, source: 'file', reason: 'ok' },
            quota,
          },
        }),
      }
    }
    throw new Error(`Unexpected request: ${method} ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await run({ settings, requests })
  } finally {
    globalThis.fetch = originalFetch
  }
}

test('useRuntimeSettings 支援 Google TTS 額度查詢、更新 allow_overage／向上校正／手動鎖定與聲線重新載入', async () => {
  await withGoogleSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()
    assert.equal(settings.speech.tts.google_tts_credentials?.ready, true)
    assert.equal(settings.speech.tts.google_voices.length, 2)
    assert.equal(settings.speech.tts.google_english_voices.length, 2)

    await settings.updateGoogleTtsQuota({ tier: 'wavenet', locked: true })
    assert.equal(settings.speech.tts.google_tts_quota.tiers.wavenet.manually_locked, true)
    assert.equal(settings.speech.tts.google_tts_quota.tiers.wavenet.blocked, true)
    assert.equal(
      settings.speech.tts.google_voices.find((v) => v.id === 'cmn-TW-Wavenet-A')?.blocked,
      true
    )

    await settings.updateGoogleTtsQuota({ allow_overage: true })
    assert.equal(settings.speech.tts.google_tts_quota.allow_overage, true)

    await settings.updateGoogleTtsQuota({ tier: 'standard', used_offset: 3_300_000 })
    assert.equal(settings.speech.tts.google_tts_quota.tiers.standard.used, 3_300_000)

    await assert.rejects(
      settings.updateGoogleTtsQuota({ tier: 'standard', used_offset: 100 }),
      /向上調整/
    )

    await settings.refreshGoogleTtsVoices()
    assert.ok(requests.some((r) => r.url === '/api/settings/google_tts_voices/refresh' && r.method === 'POST'))
    assert.equal(settings.speech.tts.google_voices_source, 'api')

    await settings.loadGoogleTtsQuota()
    assert.ok(requests.some((r) => r.url === '/api/settings/google_tts_quota' && r.method === 'GET'))
  })
})

test('previewVoiceFields 對 Google Cloud TTS 保留 speaking_rate', () => {
  assert.deepEqual(
    previewVoiceFields({ type: 'googletts', ref_file: 'cmn-TW-Wavenet-A', speaking_rate: 1.25 }),
    { type: 'googletts', ref_file: 'cmn-TW-Wavenet-A', speaking_rate: 1.25 }
  )
  assert.deepEqual(
    previewVoiceFields({ type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' }),
    { type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' }
  )
})

test('GoogleTtsQuotaCard 支援刷新額度／聲線、切換 allow_overage、單階級鎖定與向上校正驗證', async t => {
  const Card = await loadComponent(new URL('../src/components/GoogleTtsQuotaCard.vue', import.meta.url))
  const events = []
  const quota = makeQuotaSnapshot({ standardUsed: 3_250_000 })
  const futureReset = new Date(Date.now() + (3 * 24 + 5) * 3_600_000 + 60_000).toISOString()
  quota.next_reset_at = { utc: futureReset, pacific: futureReset, taipei: futureReset }
  const view = mount(Card, {
    quota,
    credentials: { ready: true, source: 'file', reason: 'ok' },
    alert: evaluateGoogleQuotaAlert({ type: 'googletts', ref_file: 'cmn-TW-Standard-A', google_tts_quota: quota }),
    onRefresh: () => events.push(['refresh']),
    onRefreshVoices: () => events.push(['refresh-voices']),
    onUpdateQuota: (payload) => events.push(['update-quota', payload]),
  })
  t.after(() => view.unmount())
  await settle()

  const text = textContent(view.root)
  assert.match(text, /2026-12/)
  assert.match(text, /伺服器端憑證已就緒/)
  assert.match(text, /剩餘 3 天 5 小時/)

  button(view.root, '重新整理額度').props.onClick()
  button(view.root, '重新載入聲線').props.onClick()
  await settle()
  assert.deepEqual(events.slice(0, 2), [['refresh'], ['refresh-voices']])

  const checkbox = all(view.root, (n) => n.props.id === 'google-quota-allow-overage')[0]
  checkbox.props.onChange({ target: { checked: true } })
  await settle()
  assert.deepEqual(events[2], ['update-quota', { allow_overage: true }])

  const lockButtons = all(view.root, (n) => n.type === 'button' && textContent(n).includes('手動鎖定階級'))
  assert.ok(lockButtons.length >= 1)
  lockButtons[0].props.onClick()
  await settle()
  assert.deepEqual(events[3], ['update-quota', { tier: 'standard', locked: true }])

  const offsetInput = all(view.root, (n) => n.props.id === 'google-quota-offset-value')[0]
  const form = all(view.root, (n) => n.type === 'form')[0]

  // Downward offset rejected client-side without emitting update-quota
  offsetInput.props['onUpdate:modelValue']('1000')
  form.props.onSubmit({ preventDefault() {} })
  await settle()
  assert.equal(events.length, 4)
  assert.match(textContent(view.root), /僅支援向上調整用量/)

  // Valid upward offset emits update-quota
  offsetInput.props['onUpdate:modelValue']('3500000')
  form.props.onSubmit({ preventDefault() {} })
  await settle()
  assert.deepEqual(events[4], ['update-quota', { tier: 'standard', used_offset: 3_500_000 }])
})

test('GoogleTtsQuotaCard 顯示額度護欄進度、GCP 計費警語、向上校正與手動鎖定，且不提供清零按鈕或金鑰輸入', () => {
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

test('SettingsPanel 掛載 GoogleTtsQuotaCard 並連動額度與聲線刷新', () => {
  const host = readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(host, /<SettingsVoiceAndQuota/)
  const panel = readFileSync(new URL('../src/components/settings/SettingsVoiceAndQuota.vue', import.meta.url), 'utf8')
  assert.match(panel, /<GoogleTtsQuotaCard/)
  assert.match(panel, /loadGoogleTtsQuota/)
  assert.match(panel, /updateGoogleTtsQuota/)
  assert.match(panel, /refreshGoogleTtsVoices/)
  const quotaCardTag = panel.match(/<GoogleTtsQuotaCard[\s\S]*?\/>/)?.[0] || ''
  assert.ok(quotaCardTag, 'SettingsPanel must render <GoogleTtsQuotaCard />')
  assert.doesNotMatch(quotaCardTag, /@notification/)
})

test('stageLocale 與 stageErrorMessage 對 Google TTS 錯誤顯示非計費訪客提示', () => {
  for (const code of ['google_tts_quota_exceeded', 'google_credentials_not_ready']) {
    const zhMsg = stageText(code, 'zh-TW')
    const enMsg = stageText(code, 'en-US')
    assert.match(zhMsg, /管理員|管理人員/)
    assert.match(zhMsg, /語音/)
    assert.doesNotMatch(zhMsg, /GCP|計費|帳單|額度|Google/)

    assert.match(enMsg, /administrator/i)
    assert.match(enMsg, /speech|voice/i)
    assert.doesNotMatch(enMsg, /GCP|billing|quota|Google/i)

    assert.equal(stageErrorMessage({ type: 'state', state: 'error', error: code }), STAGE_TURN_ERROR_MESSAGE)
  }
})

test('locales 與 consoleTurnCommit 映射 Google TTS 錯誤碼', () => {
  assert.equal(isTurnCommitError('google_tts_quota_exceeded'), true)
  assert.equal(
    isTurnCommitError({ type: 'turn_cancelled', reason: 'tts_error_before_commit', error_code: 'google_tts_quota_exceeded' }),
    true
  )
  assert.equal(
    isTurnCommitError({ type: 'state', state: 'error', error: 'google_tts_quota_exceeded' }),
    true
  )
  for (const file of ['../src/locales/zh-TW.js', '../src/locales/en-US.js']) {
    const content = readFileSync(new URL(file, import.meta.url), 'utf8')
    assert.match(content, /googleTtsQuotaExceeded:/)
    assert.match(content, /googleCredentialsNotReady:/)
  }
})

test('App.vue 顯示控制台限定 Google TTS 額度警戒橫幅與錯誤映射，且 stage.html 完全不暴露計費／額度資訊', () => {
  const app = consoleSource
  const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')

  assert.match(app, /googleQuotaAlert/)
  assert.match(app, /id="googleTtsQuotaBanner"/)
  assert.match(app, /google_tts_quota_exceeded:\s*'notifications\.googleTtsQuotaExceeded'/)
  assert.match(app, /google_credentials_not_ready:\s*'notifications\.googleCredentialsNotReady'/)
  assert.match(app, /shouldRefreshGoogleQuotaOnVoiceEvent/)
  assert.match(app, /event\.error_code === 'google_tts_quota_exceeded'/)
  assert.match(app, /loadSpeechSettings/)

  assert.doesNotMatch(stageHtml, /googleQuotaAlert|google_quota|google_tts_quota|allow_overage|googleTtsQuotaBanner|GCP\s*計費/)
})

test('AvatarProfileEditor 選擇 googletts 時顯示雲端語音額度護欄摘要與跳轉入口', () => {
  const editor = readFileSync(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), 'utf8')
  assert.match(editor, /open-google-quota/)
  assert.match(editor, /前往管理額度護欄/)
  assert.match(editor, /雲端語音額度護欄/)
})
