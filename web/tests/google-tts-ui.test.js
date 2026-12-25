// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { classifyGoogleVoiceTier, formatGoogleVoiceOptionLabel } from '../src/googleVoices.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { previewVoiceFields } from '../src/settings/speech.js'
import { stageText } from '../src/stage/stageLocale.js'
import { STAGE_TURN_ERROR_MESSAGE, stageErrorMessage } from '../src/stage/stageErrorMessage.js'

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

test('formatGoogleVoiceOptionLabel 標註性別與模型階級', () => {
  assert.equal(
    formatGoogleVoiceOptionLabel({ id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', tier: 'standard' }),
    'cmn-TW-Standard-A（女聲 · standard）'
  )
  assert.equal(formatGoogleVoiceOptionLabel({ id: 'en-US-Neural2-C' }), 'en-US-Neural2-C（中性 · neural2）')
})

test('useRuntimeSettings 重新載入 Google TTS 聲線與憑證狀態', async () => {
  const originalFetch = globalThis.fetch
  const requests = []
  globalThis.fetch = async (url, options = {}) => {
    requests.push([options.method, url])
    return {
      ok: true,
      status: 200,
      json: async () => ({
        code: 0,
        data: {
          voices: {
            'zh-TW': [{ id: 'cmn-TW-Standard-A', tier: 'standard' }],
            'en-US': [{ id: 'en-US-Neural2-C', tier: 'neural2' }],
            source: 'api',
          },
          credentials: { ready: true, source: 'file', reason: 'ok' },
        },
      }),
    }
  }
  try {
    const settings = useRuntimeSettings()
    await settings.refreshGoogleTtsVoices()
    assert.deepEqual(requests, [['POST', '/api/settings/google_tts_voices/refresh']])
    assert.equal(settings.speech.tts.google_voices[0].id, 'cmn-TW-Standard-A')
    assert.equal(settings.speech.tts.google_english_voices[0].id, 'en-US-Neural2-C')
    assert.equal(settings.speech.tts.google_voices_source, 'api')
    assert.equal(settings.speech.tts.google_tts_credentials.ready, true)
    assert.equal(settings.refreshingGoogleVoices.value, false)
  } finally {
    globalThis.fetch = originalFetch
  }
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

test('Google TTS 憑證未就緒時，舞台只顯示不提計費的訪客提示，控制台有對應訊息', () => {
  const code = 'google_credentials_not_ready'
  const zhMsg = stageText(code, 'zh-TW')
  const enMsg = stageText(code, 'en-US')
  assert.match(zhMsg, /語音.*管理員/)
  assert.doesNotMatch(zhMsg, /GCP|計費|帳單|Google/)
  assert.match(enMsg, /voice.*administrator/i)
  assert.doesNotMatch(enMsg, /GCP|billing|Google/i)
  assert.equal(stageErrorMessage({ type: 'state', state: 'error', error: code }), STAGE_TURN_ERROR_MESSAGE)
  for (const file of ['../src/locales/zh-TW.js', '../src/locales/en-US.js']) {
    assert.match(readFileSync(new URL(file, import.meta.url), 'utf8'), /googleCredentialsNotReady:/)
  }
})
