// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import zhTW from '../src/locales/zh-TW.js'
import enUS from '../src/locales/en-US.js'

async function withMagpieSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const requests = []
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
            tts: { ...ttsState },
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
    if (url === '/api/speech/tts' && method === 'POST') {
      if (body.preview_only) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            code: 0,
            data: { ...ttsState, preview_audio: '' },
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
          data: { ...ttsState },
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

test('SpeechSettingsTab 僅保留 MagpieTTS 且移除常駐提示、Chatterbox 與自訂參考聲線 UI', () => {
  const panel = readFileSync(new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url), 'utf8')
  const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
  const stageLocale = readFileSync(new URL('../src/stageLocale.js', import.meta.url), 'utf8')

  const mainSelectMatch = panel.match(/<select[^>]*v-model="ttsDraft\.type"[\s\S]*?<\/select>/)
  assert.ok(mainSelectMatch, 'Main TTS engine select must exist')
  assert.match(mainSelectMatch[0], /<option value="magpietts">/)
  assert.match(mainSelectMatch[0], /<option value="googletts">/)
  assert.doesNotMatch(mainSelectMatch[0], /chatterbox|bluemagpie/i)

  // Always-on green MagpieTTS info notice and its i18n keys must be gone.
  assert.doesNotMatch(panel, /magpieTitle|magpieNotice|bi-lightning-charge-fill/)
  assert.equal(zhTW.settings.speech.magpieTitle, undefined)
  assert.equal(zhTW.settings.speech.magpieNotice, undefined)
  assert.equal(enUS.settings.speech.magpieTitle, undefined)
  assert.equal(enUS.settings.speech.magpieNotice, undefined)

  // Readiness warning remains for missing MagpieTTS runtime.
  assert.match(panel, /selectedNeuralReadinessWarning/)

  // Chatterbox, empty locale-override block, and custom reference voices must be gone.
  assert.doesNotMatch(panel, /chatterbox|tts-override-en-us|custom-voice-label|custom-voice-file|btn-upload-custom-voice/i)
  assert.equal(zhTW.settings.speech.overrideChatterboxTurbo, undefined)
  assert.equal(zhTW.settings.speech.customVoicesTitle, undefined)
  assert.equal(enUS.settings.speech.overrideChatterboxTurbo, undefined)
  assert.equal(enUS.settings.speech.customVoicesTitle, undefined)

  assert.doesNotMatch(stageHtml, /\/api\/settings\/tts\/voices|custom-voice-file|customVoice|uploadCustomVoice/i)
  assert.doesNotMatch(stageLocale, /\/api\/settings\/tts\/voices|custom-voice-file|customVoice|uploadCustomVoice/i)
})

test('useRuntimeSettings 支援 MagpieTTS 主引擎、5 位內建固定聲線與套用', async () => {
  await withMagpieSpeechFetch(async ({ settings, requests }) => {
    await settings.loadSpeechSettings()
    const mainIds = settings.mainTtsEngineOptions.value.map((e) => e.id)
    assert.deepEqual(mainIds, ['edgetts', 'googletts', 'melotts', 'magpietts'])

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
