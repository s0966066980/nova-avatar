// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

async function withGoogleSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const requests = []
  let convDefaults = {
    locale: 'zh-TW',
    history_max_messages: 20,
    voice_zh_tw: 'cmn-TW-Standard-A',
    voice_en_us: 'en-US-Neural2-C',
  }
  const voices = {
    zh: [
      { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', label: 'cmn-TW-Standard-A（女聲 · standard）', gender: 'female', tier: 'standard' },
      { id: 'cmn-TW-Wavenet-A', name: 'cmn-TW-Wavenet-A', label: 'cmn-TW-Wavenet-A（女聲 · wavenet）', gender: 'female', tier: 'wavenet' },
    ],
    en: [
      { id: 'en-US-Standard-C', name: 'en-US-Standard-C', label: 'en-US-Standard-C（女聲 · standard）', gender: 'female', tier: 'standard' },
      { id: 'en-US-Neural2-C', name: 'en-US-Neural2-C', label: 'en-US-Neural2-C（女聲 · neural2）', gender: 'female', tier: 'neural2' },
    ],
  }

  globalThis.fetch = async (url, options = {}) => {
    const method = (options.method || 'GET').toUpperCase()
    const body = options.body ? JSON.parse(options.body) : null
    requests.push({ url, method, body })

    if (url === '/api/speech' && method === 'GET') {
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
            },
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
          },
        }),
      }
    }
    if (url === '/api/tts/google/voices/refresh' && method === 'POST') {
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

test('useRuntimeSettings 載入與套用 Google Cloud TTS 雙語聲線、語速與聲線重新載入', async () => {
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

    await settings.refreshGoogleTtsVoices()
    assert.ok(requests.some((r) => r.url === '/api/tts/google/voices/refresh' && r.method === 'POST'))
  })
})

test('SettingsPanel 整合 Google Cloud TTS 引擎選項、伺服器端憑證狀態、雙語聲線與語速控制，且無額度護欄卡片或瀏覽器金鑰輸入', () => {
  const panel = [
    readFileSync(new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url), 'utf8'),
    readFileSync(new URL('../src/composables/settings/useSpeechSettings.js', import.meta.url), 'utf8')
  ].join('\n')
  const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
  assert.match(panel, /<option value="googletts">/)
  assert.match(panel, /ttsDraft\.type === 'googletts'/)
  assert.match(panel, /google_credentials_ready/)
  assert.match(panel, /google_credentials_hint/)
  assert.match(panel, /config\/google_tts\.env/)
  assert.match(panel, /googleZhVoiceOptions/)
  assert.match(panel, /googleEnVoiceOptions/)
  assert.match(panel, /重新載入聲線/)
  assert.match(panel, /refreshGoogleTtsVoices/)
  assert.match(panel, /id="tts-google-speaking-rate"[\s\S]*min="0\.25"[\s\S]*max="4\.0"[\s\S]*v-model\.number="ttsDraft\.speaking_rate"/)

  assert.doesNotMatch(panel, /GoogleTtsQuotaCard|google_quota|googleQuotaAlert/)
  assert.doesNotMatch(app, /googleTtsQuotaBanner|googleQuotaAlert/)
  assert.doesNotMatch(panel, /google.*api[_-]?key|service[_-]?account.*json/i)
  assert.doesNotMatch(panel, /type="file"[^>]*google/i)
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
