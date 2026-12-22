// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import zhTW from '../src/locales/zh-TW.js'
import enUS from '../src/locales/en-US.js'

async function withNeuralSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const requests = []
  let customVoices = [
    {
      voice_id: 'alice',
      label: 'Alice',
      duration_s: 4.5,
      sample_rate: 24000,
    },
  ]
  let ttsState = {
    type: 'edgetts',
    variant: '',
    locale_overrides: {},
    ref_file: 'zh-TW-HsiaoChenNeural',
    voice_zh_tw: 'zh-TW-HsiaoChenNeural',
    voice_en_us: 'en-US-JennyNeural',
    voice_ja_jp: 'ja-JP-NanamiNeural',
    voice_ko_kr: 'ko-KR-SunHiNeural',
    speaking_rate: 1.0,
    engines: [
      { id: 'edgetts', label: 'Edge TTS', available: true, override_only: false },
      { id: 'googletts', label: 'Google Cloud TTS', available: false, override_only: false },
      { id: 'melotts', label: 'MeloTTS（本機離線）', available: true, override_only: false },
      { id: 'chatterbox', label: 'Chatterbox TTS（本機離線）', available: true, override_only: false },
      { id: 'magpietts', label: 'NVIDIA MagpieTTS（本機超低延遲）', available: true, override_only: false },
    ],
  }

  globalThis.fetch = async (url, options = {}) => {
    const method = (options.method || 'GET').toUpperCase()
    const headers = options.headers || {}
    const isJson = typeof options.body === 'string'
    const body = isJson ? JSON.parse(options.body) : options.body || null
    requests.push({ url, method, headers, body })

    if (url === '/api/speech' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            stt: { type: 'whisper', model_size: 'base', language: 'zh', device: 'auto' },
            tts: { ...ttsState, custom_voices: [...customVoices] },
          },
        }),
      }
    }
    if (url === '/api/conversations' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            defaults: {
              locale: 'zh-TW',
              history_max_messages: 20,
              voice_zh_tw: ttsState.voice_zh_tw,
              voice_en_us: ttsState.voice_en_us,
              voice_ja_jp: ttsState.voice_ja_jp,
              voice_ko_kr: ttsState.voice_ko_kr,
              variant: ttsState.variant,
              locale_overrides: ttsState.locale_overrides,
              custom_voices: [...customVoices],
            },
            voices: {},
            sessions: [],
          },
        }),
      }
    }
    if (url === '/api/conversations/defaults' && method === 'POST') {
      return { ok: true, status: 200, json: async () => ({ code: 0, data: body }) }
    }
    if (url === '/api/settings/tts/voices' && method === 'GET') {
      assert.equal(headers['X-Client-Role'], 'console')
      return { ok: true, status: 200, json: async () => ({ code: 0, data: { voices: [...customVoices] } }) }
    }
    if (url === '/api/settings/tts/voices' && method === 'POST') {
      const formVoiceId = typeof body?.get === 'function' ? String(body.get('voice_id') || '') : ''
      const formLabel = typeof body?.get === 'function' ? String(body.get('label') || '') : ''
      assert.equal(headers['X-Client-Role'], 'console')
      assert.match(formVoiceId, /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/)
      const created = {
        voice_id: formVoiceId,
        label: formLabel || formVoiceId,
        duration_s: 5.0,
        sample_rate: 24000,
      }
      customVoices = [...customVoices.filter((v) => v.voice_id !== formVoiceId), created]
      return { ok: true, status: 200, json: async () => ({ code: 0, data: created }) }
    }
    if (url.startsWith('/api/settings/tts/voices/') && url.endsWith('/audio') && method === 'GET') {
      assert.equal(headers['X-Client-Role'], 'console')
      return {
        ok: true,
        status: 200,
        blob: async () => new Blob([new Uint8Array([82, 73, 70, 70])], { type: 'audio/wav' }),
      }
    }
    if (url.startsWith('/api/settings/tts/voices/') && method === 'DELETE') {
      assert.equal(headers['X-Client-Role'], 'console')
      const voiceId = decodeURIComponent(url.split('/').pop())
      customVoices = customVoices.filter((v) => v.voice_id !== voiceId)
      return { ok: true, status: 200, json: async () => ({ code: 0, data: { voice_id: voiceId, deleted: true } }) }
    }
    if (url === '/api/speech/tts' && method === 'POST') {
      if (body.preview_only) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            code: 0,
            data: { ...ttsState, custom_voices: [...customVoices], preview_audio: '' },
          }),
        }
      }
      ttsState = {
        ...ttsState,
        type: body.type,
        variant: body.variant || '',
        locale_overrides: body.locale_overrides || {},
        ref_file: body.ref_file ?? '',
        voice_zh_tw: body.voice_zh_tw ?? '',
        voice_en_us: body.voice_en_us ?? '',
        voice_ja_jp: body.voice_ja_jp ?? '',
        voice_ko_kr: body.voice_ko_kr ?? '',
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: { ...ttsState, custom_voices: [...customVoices] },
        }),
      }
    }
    throw new Error(`Unexpected request: ${method} ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await run({ settings, requests, getCustomVoices: () => customVoices, setCustomVoices: (next) => { customVoices = next } })
  } finally {
    globalThis.fetch = originalFetch
  }
}

test('useRuntimeSettings 支援 Chatterbox 主引擎（排除 override_only）、語系覆寫與試聽切換', async () => {
  await withNeuralSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()

    const mainIds = settings.mainTtsEngineOptions.value.map((e) => e.id)
    assert.ok(mainIds.includes('chatterbox'))
    assert.ok(!mainIds.includes('bluemagpie'))
    assert.equal(settings.customVoices.value.length, 1)
    assert.equal(settings.ttsDirty.value, false)

    // Enable en-US Chatterbox Turbo override while main is edgetts.
    settings.setLocaleOverride('en-US', 'chatterbox', 'turbo')
    assert.equal(settings.ttsDirty.value, true)

    const zhRow = settings.ttsLocaleVoiceRows.value.find((r) => r.code === 'zh-TW')
    const enRow = settings.ttsLocaleVoiceRows.value.find((r) => r.code === 'en-US')
    const jaRow = settings.ttsLocaleVoiceRows.value.find((r) => r.code === 'ja-JP')
    assert.ok(zhRow.options.some((o) => o.id === 'zh-TW-HsiaoChenNeural'))
    assert.deepEqual(enRow.options.map((o) => o.id), ['', 'alice'])
    assert.ok(jaRow.options.some((o) => o.id === 'ja-JP-NanamiNeural'))

    // Preview default voice ('') on en-US override should still send POST /api/speech/tts.
    settings.ttsDraft.ref_file = ''
    await settings.previewLocaleVoice('en-US')
    const previewReq = requests.find((r) => r.url === '/api/speech/tts' && r.body?.preview_only)
    assert.ok(previewReq)
    assert.equal(previewReq.body.preview_locale, 'en-US')
    assert.deepEqual(previewReq.body.locale_overrides['en-US'], { type: 'chatterbox', variant: 'turbo' })

    // Switch main engine to chatterbox and apply.
    settings.ttsDraft.type = 'chatterbox'
    await Promise.resolve()
    assert.equal(settings.ttsDraft.variant, 'multilingual')
    settings.ttsDraft.voice_ja_jp = 'alice'
    await settings.applyTtsSettings()

    const applyReq = requests.find((r) => r.url === '/api/speech/tts' && !r.body?.preview_only)
    assert.equal(applyReq.body.type, 'chatterbox')
    assert.equal(applyReq.body.variant, 'multilingual')
    assert.deepEqual(applyReq.body.locale_overrides, {
      'en-US': { type: 'chatterbox', variant: 'turbo' },
    })
    assert.equal(settings.ttsDirty.value, false)
  })
})

test('useRuntimeSettings 支援控制台自訂參考聲線上傳、試聽與刪除且同步清除引用', async () => {
  await withNeuralSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()
    settings.ttsDraft.type = 'chatterbox'
    await Promise.resolve()

    const fakeWav = new Blob([new Uint8Array([82, 73, 70, 70])], { type: 'audio/wav' })
    const uploaded = await settings.uploadCustomVoice({
      label: '導覽員小明',
      file: fakeWav,
      filename: '導覽.wav',
    })
    assert.ok(uploaded.voice_id)
    assert.equal(uploaded.label, '導覽員小明')
    assert.ok(settings.customVoices.value.some((v) => v.voice_id === uploaded.voice_id))

    settings.ttsDraft.ref_file = uploaded.voice_id
    settings.ttsDraft.voice_zh_tw = uploaded.voice_id

    const audioUrl = await settings.fetchCustomVoiceAudioUrl(uploaded.voice_id)
    assert.ok(typeof audioUrl === 'string' && audioUrl.length > 0)
    assert.ok(requests.some((r) => r.url === `/api/settings/tts/voices/${encodeURIComponent(uploaded.voice_id)}/audio` && r.method === 'GET'))

    await settings.deleteCustomVoice(uploaded.voice_id)
    assert.ok(!settings.customVoices.value.some((v) => v.voice_id === uploaded.voice_id))
    assert.equal(settings.ttsDraft.ref_file, '')
    assert.equal(settings.ttsDraft.voice_zh_tw, '')
  })
})

test('SpeechSettingsTab 提供 Chatterbox 主引擎、語系語音覆寫與控制台限定自訂參考聲線管理，且舞台端不含上傳控制項', () => {
  const panel = readFileSync(new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url), 'utf8')
  const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
  const stageLocale = readFileSync(new URL('../src/stageLocale.js', import.meta.url), 'utf8')

  const mainSelectMatch = panel.match(/<select[^>]*v-model="ttsDraft\.type"[\s\S]*?<\/select>/)
  assert.ok(mainSelectMatch, 'Main TTS engine select must exist')
  assert.match(mainSelectMatch[0], /<option value="chatterbox">/)
  assert.match(mainSelectMatch[0], /<option value="magpietts">/)
  assert.match(mainSelectMatch[0], /<option value="googletts">/)
  assert.doesNotMatch(mainSelectMatch[0], /bluemagpie/)

  assert.match(panel, /語系語音覆寫/)
  assert.doesNotMatch(panel, /id="tts-override-zh-tw"/)
  assert.doesNotMatch(panel, /bluemagpie/i)
  assert.match(panel, /id="tts-override-en-us"/)
  assert.match(panel, /chatterbox:turbo/)

  assert.match(panel, /自訂參考聲線/)
  assert.match(panel, /id="custom-voice-label"/)
  assert.match(panel, /id="custom-voice-file"/)
  assert.match(panel, /accept="\.wav,audio\/wav"/)
  assert.match(panel, /handleUploadCustomVoice/)
  assert.match(panel, /handlePreviewCustomVoice/)
  assert.match(panel, /handleDeleteCustomVoice/)

  for (const key of [
    'localeOverridesTitle',
    'overrideEnUsLabel',
    'overrideEnUsHint',
    'overrideChatterboxTurbo',
    'customVoicesTitle',
    'customVoiceUpload',
    'customVoicesEmpty',
    'unifiedNeuralVoiceLabel',
    'unifiedNeuralVoiceHint',
    'syncNeuralVoicesLabel',
    'unifiedNeuralVoiceMixed',
    'customVoiceApplyAll',
    'customVoiceAppliedAllTitle',
    'magpieTitle',
    'magpieNotice',
  ]) {
    assert.ok(zhTW.settings.speech[key], `Missing zh-TW i18n key: ${key}`)
    assert.ok(enUS.settings.speech[key], `Missing en-US i18n key: ${key}`)
  }

  assert.match(panel, /id="tts-chatterbox-unified-voice"/)
  assert.match(panel, /id="tts-sync-neural-voices"/)
  assert.match(panel, /handleApplyCustomVoiceToAllLocales/)
  assert.match(panel, /ttsDraft\.type === 'chatterbox'/)
  assert.match(panel, /t\('settings\.speech\.overrideEnUsLabel'\)/)
  assert.match(panel, /t\('settings\.speech\.customVoicesEmpty'\)/)
  assert.doesNotMatch(panel, /美式英語覆寫|尚未上傳自訂參考聲線/)

  assert.doesNotMatch(stageHtml, /\/api\/settings\/tts\/voices|custom-voice-file|customVoice|uploadCustomVoice/i)
  assert.doesNotMatch(stageLocale, /\/api\/settings\/tts\/voices|custom-voice-file|customVoice|uploadCustomVoice/i)
})

test('useRuntimeSettings 支援跨語系一鍵套用聲線與獨立語系切換開關', async () => {
  await withNeuralSpeechFetch(async ({ settings }) => {
    await settings.loadSpeechSettings()
    settings.ttsDraft.type = 'chatterbox'
    await Promise.resolve()

    // Default syncNeuralVoicesAcrossLocales = true: picking one locale updates all 4 neural locales
    settings.syncNeuralVoicesAcrossLocales.value = true
    settings.selectLocaleVoice('zh-TW', 'alice')
    assert.equal(settings.ttsDraft.ref_file, 'alice')
    assert.equal(settings.ttsDraft.voice_zh_tw, 'alice')
    assert.equal(settings.ttsDraft.voice_en_us, 'alice')
    assert.equal(settings.ttsDraft.voice_ja_jp, 'alice')
    assert.equal(settings.ttsDraft.voice_ko_kr, 'alice')

    // Disabling sync allows changing just one locale independently
    settings.syncNeuralVoicesAcrossLocales.value = false
    settings.selectLocaleVoice('en-US', '')
    assert.equal(settings.ttsDraft.voice_zh_tw, 'alice')
    assert.equal(settings.ttsDraft.voice_en_us, '')
    assert.equal(settings.ttsDraft.voice_ja_jp, 'alice')
    assert.equal(settings.ttsDraft.voice_ko_kr, 'alice')

    // applyVoiceToAllNeuralLocales restores consistency across all 4 locales
    const updated = settings.applyVoiceToAllNeuralLocales('alice')
    assert.deepEqual(updated, ['zh-TW', 'en-US', 'ja-JP', 'ko-KR'])
    assert.equal(settings.ttsDraft.voice_en_us, 'alice')
  })
})

test('useRuntimeSettings 支援 MagpieTTS 主引擎、5 位內建固定聲線與套用', async () => {
  await withNeuralSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()
    const mainIds = settings.mainTtsEngineOptions.value.map((e) => e.id)
    assert.ok(mainIds.includes('magpietts'))

    settings.ttsDraft.type = 'magpietts'
    await Promise.resolve()
    assert.equal(settings.ttsDraft.variant, '')

    const zhRow = settings.ttsLocaleVoiceRows.value.find((r) => r.code === 'zh-TW')
    assert.deepEqual(zhRow.options.map((o) => o.id), ['Aria', 'Sofia', 'Jason', 'John', 'Leo'])
    assert.equal(settings.ttsDraft.voice_zh_tw, 'Aria')

    settings.ttsDraft.ref_file = 'Sofia'
    settings.ttsDraft.voice_zh_tw = 'Sofia'
    await settings.previewLocaleVoice('zh-TW')
    const previewReq = requests.find((r) => r.url === '/api/speech/tts' && r.body?.preview_only)
    assert.equal(previewReq.body.type, 'magpietts')
    assert.equal(previewReq.body.ref_file, 'Sofia')

    await settings.applyTtsSettings()
    const applyReq = requests.find((r) => r.url === '/api/speech/tts' && !r.body?.preview_only)
    assert.equal(applyReq.body.type, 'magpietts')
    assert.equal(applyReq.body.voice_zh_tw, 'Sofia')
    assert.equal(settings.ttsDirty.value, false)
  })
})
