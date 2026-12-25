// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { computed, nextTick, ref } from 'vue'
import { useConsoleConnection } from '../src/console/useConsoleConnection.js'

function setup(t, { backendReady = true, modelReady = true, vad = false, open } = {}) {
  t.mock.method(console, 'log', () => {})
  t.mock.method(console, 'error', () => {})
  const messages = []
  const captures = []
  const calls = { stop: 0, interrupt: 0, record: 0 }
  const connectionStatus = ref('disconnected')
  const sessionId = ref(0)
  const voiceState = ref('disconnected')
  const isRecordingVoice = ref(false)
  const handsFreeTalk = ref(vad)
  const roleInputAllowed = ref(true)
  const listeners = new Map()
  globalThis.addEventListener = (name, handler) => listeners.set(name, handler)
  globalThis.removeEventListener = (name) => listeners.delete(name)
  t.after(() => { delete globalThis.addEventListener; delete globalThis.removeEventListener })
  const release = (name = 'mouseup') => listeners.get(name)?.()
  const api = useConsoleConnection({
    webrtc: {
      stopPlay: () => { calls.stop += 1 },
      interruptVoice: () => { calls.interrupt += 1 },
      setCaptureEnabled: (...args) => captures.push(args)
    },
    openSession: open || (async () => 9),
    connectionStatus,
    sessionId,
    voiceState,
    isRecordingVoice,
    handsFreeTalk,
    roleInputAllowed,
    isConnected: computed(() => connectionStatus.value === 'connected'),
    avatarSpeaking: computed(() => voiceState.value === 'avatar_speaking'),
    backendReady: ref(backendReady),
    modelReady: ref(modelReady),
    appSettings: ref({ autoRecord: false }),
    startRecord: () => { calls.record += 1 },
    showNotification: (message, type) => messages.push([message, type]),
    t: (key) => key
  })
  return { api, messages, captures, calls, connectionStatus, sessionId, voiceState, isRecordingVoice, handsFreeTalk, roleInputAllowed, release }
}

test('後端未就緒時不連線並警告', async (t) => {
  const { api, messages, connectionStatus } = setup(t, { backendReady: false })
  await api.handleStartConnection()
  assert.equal(connectionStatus.value, 'disconnected')
  assert.deepEqual(messages, [['notifications.backendNotReady', 'warning']])
})

test('連線成功取得 session 並暫停免持收音', async (t) => {
  const { api, messages, sessionId, connectionStatus } = setup(t)
  await api.handleStartConnection()
  assert.equal(sessionId.value, 9)
  assert.equal(connectionStatus.value, 'connecting')
  assert.equal(api.handsFreePaused.value, true)
  assert.deepEqual(messages, [['notifications.connectSuccess', 'success']])
})

test('連線失敗恢復為未連線並通知', async (t) => {
  const { api, messages, connectionStatus } = setup(t, { open: async () => { throw new Error('x') } })
  await api.handleStartConnection()
  assert.equal(connectionStatus.value, 'disconnected')
  assert.deepEqual(messages, [['notifications.connectFailed', 'error']])
})

test('中斷連線重設狀態並停止播放', async (t) => {
  const { api, calls, sessionId, voiceState, connectionStatus } = setup(t)
  await api.handleStartConnection()
  api.handleStopConnection()
  assert.equal(calls.stop, 1)
  assert.equal(sessionId.value, 0)
  assert.equal(voiceState.value, 'disconnected')
  assert.equal(connectionStatus.value, 'disconnected')
})

test('按住說話在非免持模式開關收音，免持模式則忽略按壓', async (t) => {
  const { api, captures, connectionStatus, isRecordingVoice, voiceState, release } = setup(t)
  connectionStatus.value = 'connected'
  api.handleVoiceButtonPress()
  assert.equal(isRecordingVoice.value, true)
  release()
  assert.equal(voiceState.value, 'paused')
  assert.deepEqual(captures, [[true], [false, { finalize: true }]])
  const hands = setup(t, { vad: true })
  hands.connectionStatus.value = 'connected'
  hands.api.handleVoiceButtonPress()
  assert.deepEqual(hands.captures, [])
})

test('按住期間視窗失焦、角色轉場或重新連線也會關閉麥克風，且只送一次', async (t) => {
  for (const interrupt of ['blur', 'role', 'reconnecting']) {
    const { api, captures, connectionStatus, roleInputAllowed, release } = setup(t)
    connectionStatus.value = 'connected'
    api.handleVoiceButtonPress()
    if (interrupt === 'blur') release('blur')
    else if (interrupt === 'role') roleInputAllowed.value = false
    else connectionStatus.value = 'reconnecting'
    await nextTick()
    release()
    assert.deepEqual(captures, [[true], [false, { finalize: true }]], interrupt)
  }
})

test('觸控在免持模式保留 click 切換收音，在按住說話模式直接收音', (t) => {
  for (const vad of [true, false]) {
    const { api, captures, connectionStatus } = setup(t, { vad })
    connectionStatus.value = 'connected'
    let prevented = false
    api.handleVoiceButtonTouch({ preventDefault: () => { prevented = true } })
    assert.equal(prevented, !vad)
    assert.deepEqual(captures, vad ? [] : [[true]])
  }
})

test('按住說話時若數位人正在說話，先打斷再收音', async (t) => {
  const { api, captures, calls, connectionStatus, isRecordingVoice, voiceState, release } = setup(t)
  connectionStatus.value = 'connected'
  voiceState.value = 'avatar_speaking'
  api.handleVoiceButtonPress()
  assert.equal(calls.interrupt, 1)
  assert.equal(isRecordingVoice.value, true)
  release()
  assert.deepEqual(captures, [[false, { finalize: true }]])
})

test('免持模式點擊切換收音，數位人說話時改為打斷', async (t) => {
  const { api, captures, calls, connectionStatus, voiceState } = setup(t, { vad: true })
  connectionStatus.value = 'connected'
  api.handleVoiceButtonClick()
  assert.equal(api.handsFreePaused.value, true)
  assert.deepEqual(captures, [[false]])
  voiceState.value = 'avatar_speaking'
  api.handleVoiceButtonClick()
  assert.equal(calls.interrupt, 1)
  assert.equal(api.handsFreePaused.value, false)
})

test('切換 VAD 模式不會自動開始收音', async (t) => {
  const { api, captures, connectionStatus, handsFreeTalk } = setup(t)
  connectionStatus.value = 'connected'
  handsFreeTalk.value = true
  await nextTick()
  assert.equal(api.handsFreePaused.value, true)
  assert.deepEqual(captures, [[false]])
})
