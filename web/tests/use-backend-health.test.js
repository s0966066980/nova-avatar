// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'

import { useBackendHealth } from '../src/console/useBackendHealth.js'

function setup(t, health) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] })
  t.mock.method(console, 'log', () => {})
  const calls = []
  const messages = []
  const original = globalThis.fetch
  globalThis.fetch = async (url) => {
    calls.push(url)
    return { ok: true, json: async () => health.current }
  }
  t.after(() => { globalThis.fetch = original })
  const api = useBackendHealth({
    showNotification: (message, type) => messages.push([message, type]),
    t: (key) => key
  })
  return { api, calls, messages }
}

test('後端就緒後停止 2 秒輪詢，改為 30 秒更新並通知一次', async (t) => {
  const health = { current: { ready: false } }
  const { api, calls, messages } = setup(t, health)
  api.start()

  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(api.backendReady.value, false)

  health.current = { ready: true, model_ready: true, llm_full_gpu: false }
  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(api.backendReady.value, true)
  assert.equal(api.modelReady.value, true)
  assert.equal(api.llmPartialGpu.value, true)
  assert.deepEqual(messages, [['notifications.backendReady', 'success']])

  const before = calls.length
  t.mock.timers.tick(4000)
  assert.equal(calls.length, before)
  t.mock.timers.tick(26000)
  assert.equal(calls.length, before + 1)
  api.stop()
})

test('逾時仍未就緒時通知逾時', async (t) => {
  const { api, messages } = setup(t, { current: { ready: false } })
  api.start()
  t.mock.timers.tick(60000)
  assert.deepEqual(messages, [['notifications.backendTimeout', 'error']])
  api.stop()
})

test('stop 會清除輪詢與逾時計時器（卸載後不再請求）', async (t) => {
  const { api, calls, messages } = setup(t, { current: { ready: false } })
  api.start()
  api.stop()
  t.mock.timers.tick(120000)
  assert.equal(calls.length, 0)
  assert.deepEqual(messages, [])
})

test('就緒後 stop 也會清除 30 秒更新計時器', async (t) => {
  const { api, calls } = setup(t, { current: { ready: true, model_ready: false } })
  api.start()
  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
  const before = calls.length
  api.stop()
  t.mock.timers.tick(120000)
  assert.equal(calls.length, before)
})

// fetch whose responses are released manually, to model slow overlapping checks.
function setupDeferred(t) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] })
  t.mock.method(console, 'log', () => {})
  const pending = []
  const messages = []
  const original = globalThis.fetch
  globalThis.fetch = () => new Promise((resolve) => { pending.push(resolve) })
  t.after(() => { globalThis.fetch = original })
  const api = useBackendHealth({
    showNotification: (message, type) => messages.push([message, type]),
    t: (key) => key
  })
  const release = async (index) => {
    pending[index]({ ok: true, json: async () => ({ ready: true, model_ready: true }) })
    await new Promise(resolve => setImmediate(resolve))
  }
  return { api, pending, messages, release }
}

test('逾時後才回來的就緒結果仍通知並啟動 30 秒更新', async (t) => {
  const { api, pending, messages, release } = setupDeferred(t)
  api.start()
  t.mock.timers.tick(2000)
  t.mock.timers.tick(58000)
  assert.deepEqual(messages, [['notifications.backendTimeout', 'error']])
  await release(0)
  assert.equal(api.backendReady.value, true)
  assert.deepEqual(messages, [
    ['notifications.backendTimeout', 'error'],
    ['notifications.backendReady', 'success']
  ])
  const before = pending.length
  t.mock.timers.tick(30000)
  assert.equal(pending.length, before + 1)
  api.stop()
})

test('兩個重疊的就緒結果只啟動一個 30 秒更新並通知一次', async (t) => {
  const { api, pending, messages, release } = setupDeferred(t)
  api.start()
  t.mock.timers.tick(2000)
  t.mock.timers.tick(2000)
  assert.equal(pending.length, 2)
  await release(0)
  await release(1)
  assert.deepEqual(messages, [['notifications.backendReady', 'success']])
  const before = pending.length
  t.mock.timers.tick(30000)
  assert.equal(pending.length, before + 1)
  api.stop()
})

test('stop 之後才回來的就緒結果不啟動任何東西', async (t) => {
  const { api, pending, messages, release } = setupDeferred(t)
  api.start()
  t.mock.timers.tick(2000)
  api.stop()
  await release(0)
  assert.deepEqual(messages, [])
  const before = pending.length
  t.mock.timers.tick(120000)
  assert.equal(pending.length, before)
})

test('後端失去就緒狀態、離線或 HTTP 失敗時清除過期狀態，恢復時可再連線', async t => {
  const health = { current: { ready: true, model_ready: true, llm_full_gpu: false } }
  const { api } = setup(t, health)
  const online = globalThis.fetch
  for (const offline of [
    async () => ({ ok: true, json: async () => ({ ready: false, model_ready: true }) }),
    async () => ({ ok: false }),
    async () => { throw Error('offline') }
  ]) {
    globalThis.fetch = online
    assert.equal(await api.checkBackendReady(), true)
    globalThis.fetch = offline
    assert.equal(await api.checkBackendReady(), false)
    assert.equal(api.backendReady.value, false)
    assert.equal(api.modelReady.value, false)
    assert.equal(api.llmPartialGpu.value, false)
  }
})

test('過期的就緒回應不得蓋掉後來的離線狀態', async t => {
  const { api, pending, release } = setupDeferred(t)
  const first = api.checkBackendReady()
  const second = api.checkBackendReady()
  pending[1]({ ok: false })
  await second
  await release(0)
  await first
  assert.equal(api.backendReady.value, false)
})
