// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, ref } from 'vue'
import { useRecording } from '../src/console/useRecording.js'

function setup(t, { sessionId = 7, respond } = {}) {
  const session = ref(sessionId)
  t.mock.method(console, 'log', () => {})
  t.mock.method(console, 'error', () => {})
  const requests = []
  const messages = []
  const original = globalThis.fetch
  globalThis.fetch = async (url, options) => {
    requests.push({ url, body: JSON.parse(options.body) })
    return respond()
  }
  t.after(() => { globalThis.fetch = original })
  const api = useRecording({
    sessionId: session,
    showNotification: (message, type) => messages.push([message, type]),
    t: (key) => key
  })
  return { api, requests, messages, session }
}

test('沒有 session 時不送出錄影請求並提示先連線', async (t) => {
  const { api, requests, messages } = setup(t, { sessionId: 0, respond: () => { throw new Error('no fetch') } })
  await api.startRecord()
  assert.equal(requests.length, 0)
  assert.deepEqual(messages, [['notifications.connectFirst', 'warning']])
  assert.equal(api.isRecording.value, false)
})

test('開始與停止錄影更新狀態並記住檔案資訊', async (t) => {
  const { api, requests, messages } = setup(t, {
    respond: () => ({ ok: true, json: async () => ({ filename: 'a.mp4', filepath: '/x/a.mp4' }) })
  })
  await api.startRecord()
  assert.equal(api.isRecording.value, true)
  await api.stopRecord()
  assert.equal(api.isRecording.value, false)
  assert.deepEqual(api.lastRecordFile.value, { filename: 'a.mp4', filepath: '/x/a.mp4' })
  assert.deepEqual(requests.map(r => r.body), [
    { type: 'start_record', sessionid: 7 },
    { type: 'end_record', sessionid: 7 }
  ])
  assert.deepEqual(messages.map(m => m[0]), ['notifications.recordStart', 'notifications.recordStop'])
})

test('換成新連線後不再顯示錄影中並提示一次', async (t) => {
  const { api, messages, session } = setup(t, { respond: () => ({ ok: true, json: async () => ({}) }) })
  await api.startRecord()
  session.value = 8
  await nextTick()
  session.value = 9
  await nextTick()
  assert.equal(api.isRecording.value, false)
  assert.deepEqual(messages.slice(1), [['notifications.recordInterrupted', 'warning']])
})

test('開始錄影失敗時保持未錄影並通知狀態碼', async (t) => {
  const { api, messages } = setup(t, { respond: () => ({ ok: false, status: 500, text: async () => 'boom' }) })
  await api.startRecord()
  assert.equal(api.isRecording.value, false)
  assert.deepEqual(messages, [['notifications.recordStartFailed: 500', 'error']])
})

test('沒有錄影檔時下載會警告', async (t) => {
  const { api, messages } = setup(t, { respond: () => { throw new Error('no fetch') } })
  await api.downloadRecord()
  assert.deepEqual(messages, [['notifications.noRecordFile', 'warning']])
})
