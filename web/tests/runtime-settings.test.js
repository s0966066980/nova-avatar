// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

function stubFetch(t, answer) {
  const previous = globalThis.fetch, requests = []
  globalThis.fetch = async (url, init = {}) => {
    requests.push({ url, body: init.body && JSON.parse(init.body) })
    const { status = 200, ...body } = answer(url)
    return { ok: status === 200, status, json: async () => body }
  }
  t.after(() => { globalThis.fetch = previous })
  return requests
}

test('讀取目前設定只需要設定快照，不再讀取沒有畫面使用的全域回覆規則', async t => {
  const requests = stubFetch(t, url => url === '/api/settings'
    ? { code: 0, data: { llm: { model: 'local-model' }, stage: { board_x: 40, ask_set: 0, ask_sets: [{ name: '飯店', items: [] }] }, avatar: { type: 'musetalk', avatar_id: 'host' } } }
    : { status: 500, code: -1, msg: '規則檔損毀' })
  const settings = useRuntimeSettings()
  await settings.loadRuntimeSettings()
  assert.deepEqual(requests.map(r => r.url), ['/api/settings'])
  assert.equal(settings.settingsError.value, '')
  assert.equal(settings.selectedBoardX.value, 40)
  assert.equal(settings.askDraft.sets[0].name, '飯店')
  assert.equal(settings.selectedAvatarId.value, 'host')
  assert.equal(settings.runtime.llm.model, 'local-model')
})

test('設定讀取失敗時回報伺服器原因，載入狀態會結束', async t => {
  stubFetch(t, () => ({ status: 500, code: -1, msg: '設定檔無法讀取' }))
  const settings = useRuntimeSettings()
  await assert.rejects(settings.loadRuntimeSettings(), /設定檔無法讀取/)
  assert.equal(settings.settingsError.value, '設定檔無法讀取')
  assert.equal(settings.loadingSettings.value, false)
})

test('套用收音設定只送出畫面上可調的欄位，回應不帶舊欄位也不會變成未儲存', async t => {
  const requests = stubFetch(t, () => ({ code: 0, data: { enabled: true, threshold: 0.6, min_silence_ms: 640 } }))
  const settings = useRuntimeSettings()
  Object.assign(settings.vadDraft, { enabled: true, threshold: 0.6, min_silence_ms: 640 })
  assert.equal(settings.vadDirty.value, true)
  await settings.applyVadSettings()
  assert.deepEqual(requests, [{ url: '/api/vad', body: { enabled: true, type: 'silero', threshold: 0.6, min_silence_ms: 640 } }])
  assert.equal(settings.vadDirty.value, false)
})

test('語音辨識設定不含辨識語言也不算未儲存，套用時不再送出語言', async t => {
  const stt = { type: 'whisper', model_size: 'small', device: 'auto', engines: [{ id: 'whisper', label: 'Whisper', models: ['base', 'small'] }] }
  const requests = stubFetch(t, url => ({ code: 0, data: url === '/api/speech' ? { stt } : { ...stt, model_size: 'base' } }))
  const settings = useRuntimeSettings()
  await settings.loadSpeechSettings()
  assert.equal(settings.sttDirty.value, false)
  settings.sttDraft.model_size = 'base'
  assert.equal(settings.sttDirty.value, true)
  await settings.applySttSettings()
  assert.deepEqual(requests.at(-1), { url: '/api/speech/stt', body: { type: 'whisper', model_size: 'base', device: 'auto' } })
  assert.equal(settings.sttDirty.value, false)
})
