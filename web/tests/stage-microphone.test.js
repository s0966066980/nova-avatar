// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import {
  kioskReconnectDelayMs,
  KIOSK_UNAVAILABLE_TITLE,
  KIOSK_UNAVAILABLE_TEXT
} from '../src/stage/stageKiosk.js'
import { flush, stageHarness } from './helpers/stageHarness.js'

test('啟用文字附件的舞台進入後也會自動收音，不必再點麥克風', async () => {
  const stage = stageHarness({ composerEnabled: true })
  await stage.connect()
  assert.equal(stage.microphoneRequests.length, 1)
  assert.equal(stage.offers[0].has_microphone, true)
  assert.equal(stage.track.enabled, true)
  assert.deepEqual(stage.sent.filter(message => message.type === 'capture').at(-1), {
    type: 'capture', enabled: true, finalize: false, manual_pause: false
  })
})

test('舞台拒絕麥克風權限時仍可連線使用文字附件', async () => {
  const stage = stageHarness({ composerEnabled: true, microphoneDenied: true })
  await stage.connect()
  assert.equal(stage.microphoneRequests.length, 1)
  assert.equal(stage.offers[0].has_microphone, false)
  assert.equal(stage.track.enabled, false)
  assert.equal(stage.sent.some(message => message.type === 'capture' && message.enabled), false)
  assert.equal(stage.element('veil').hidden, true)
})

test('自動收音時點麥克風立刻有反應，但不會關閉收音', async () => {
  const stage = stageHarness()
  await stage.connect()
  const captures = () => stage.sent.filter(message => message.type === 'capture').length
  const before = captures()
  stage.element('mic').dispatch('pointerdown')
  assert.equal(stage.element('stage').dataset.view, 'hearing')
  stage.element('mic').dispatch('pointerup')
  assert.equal(stage.track.enabled, true)
  assert.equal(captures(), before)
  await stage.elapse(2500)
  assert.equal(stage.element('stage').dataset.view, 'idle')
})

test('舞台插話的按下與鬆開不會在多輪後關閉收音', async () => {
  const stage = stageHarness()
  await stage.connect()
  const mic = stage.element('mic')

  for (let turn = 1; turn <= 3; turn += 1) {
    stage.event({ seq: turn * 2 - 1, type: 'speaking_start', turn_id: `turn-${turn}` })
    mic.dispatch('pointerdown')
    assert.deepEqual(stage.sent.at(-1), { type: 'interrupt' })
    stage.event({ seq: turn * 2, type: 'turn_cancelled', turn_id: `turn-${turn}` })
    mic.dispatch('pointerup')
    assert.equal(stage.track.enabled, true, `插話第 ${turn} 輪後音軌仍需收音`)
    assert.notEqual(stage.sent.at(-1)?.enabled, false, `插話第 ${turn} 輪後伺服器仍需收音`)
  }
})

test('一般開啟舞台時維持點擊進入，不會自動連線', async () => {
  const stage = stageHarness()
  await flush()
  assert.equal(stage.fetchCalls.includes('/offer'), false)
})

test('kiosk 標記開啟舞台時不需點擊就自動連線', async () => {
  const stage = stageHarness({ search: '?kiosk=1' })
  await flush()
  assert.equal(stage.fetchCalls.includes('/offer'), true)
})

test('kiosk 連線中斷時顯示簡短提示並自動重連', async () => {
  const stage = stageHarness({ search: '?kiosk=1' })
  await flush()
  stage.peerState('failed')

  assert.equal(stage.element('veilTitle').textContent, KIOSK_UNAVAILABLE_TITLE)
  assert.equal(stage.element('veilText').textContent, KIOSK_UNAVAILABLE_TEXT)
  const retry = stage.timers.at(-1)
  assert.equal(retry.ms, kioskReconnectDelayMs(0))

  const offers = () => stage.fetchCalls.filter((url) => url === '/offer').length
  const before = offers()
  retry.fn()
  await flush()
  assert.equal(offers(), before + 1)
})

test('一般舞台連線中斷也自動重連，不必再點', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.peerState('failed')

  assert.equal(stage.element('veilTitle').textContent, '連線中斷')
  assert.equal(stage.pending(kioskReconnectDelayMs(0)).length, 1)
})

test('對話重置事件清除舞台字幕、看板與使用者字句，但不斷線也不關收音', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'user_transcript', text: '上一位訪客的問題' })
  assert.equal(stage.element('said').textContent, '上一位訪客的問題')

  stage.event({ seq: 2, type: 'conversation_reset' })

  assert.equal(stage.element('said').textContent, '')
  assert.equal(stage.element('hint').textContent, '直接說話')
  assert.equal(stage.track.enabled, true)
  assert.equal(stage.element('veil').hidden, true)
})

test('舞台忽略舊同步展示事件並保持自己的收音及問答', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'role_state', enabled: true, phase: 'ready' })
  stage.event({ seq: 2, type: 'user_transcript', turn_id: 'console-turn', text: '控制台的問題', mirrored: true })
  stage.event({ seq: 3, type: 'assistant_fragment', turn_id: 'console-turn', text: '控制台回答', mirrored: true })
  assert.equal(stage.element('said').textContent, '')
  assert.equal(stage.element('reply').textContent, '')
  assert.equal(stage.track.enabled, true)
  assert.equal(stage.element('mic').disabled, false)
  stage.event({ seq: 4, type: 'user_transcript', turn_id: 'stage-turn', text: '舞台問題' })
  stage.event({ seq: 5, type: 'assistant_fragment', turn_id: 'stage-turn', text: '舞台回答' })
  assert.equal(stage.element('said').textContent, '舞台問題')
  assert.equal(stage.element('reply').textContent, '舞台回答')
})

test('只有此場角色轉場才暫停舞台收音，恢復時不重建連線', async () => {
  const stage = stageHarness()
  await stage.connect()
  const offers = stage.fetchCalls.filter(url => url === '/offer').length
  stage.event({ seq: 1, type: 'role_state', enabled: true, phase: 'ready', mode: 'console' })
  assert.equal(stage.track.enabled, true)
  assert.equal(stage.element('mic').disabled, false)
  stage.event({ seq: 2, type: 'role_state', enabled: true, phase: 'transition', mode: 'visitor' })
  assert.equal(stage.track.enabled, false)
  stage.event({ seq: 3, type: 'role_state', enabled: true, phase: 'ready', mode: 'visitor', can_return: true })
  assert.equal(stage.track.enabled, true)
  assert.equal(stage.element('mic').disabled, false)
  assert.equal(stage.element('roleReturn').hidden, false)
  stage.element('roleReturn').dispatch('click')
  assert.deepEqual(stage.sent.at(-1), { type: 'role_return' })
  assert.equal(stage.fetchCalls.filter(url => url === '/offer').length, offers)
})

test('轉場清畫面後保留連線，返回主角色時隱藏返回按鈕', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'user_transcript', text: '明天的天氣' })
  stage.event({ seq: 2, type: 'role_clear' })
  assert.equal(stage.element('said').textContent, '')
  assert.equal(stage.element('veil').hidden, true)
  stage.event({ seq: 3, type: 'role_state', enabled: true, phase: 'ready', mode: 'visitor', can_return: false })
  assert.equal(stage.element('roleReturn').hidden, true)
})


test('招呼就緒回報要求有聲播放與麥克風，斷線立即撤銷', async () => {
  const stage = stageHarness()
  await stage.connect()
  const ready = () => stage.sent.filter(message => message.type === 'stage_ready').at(-1)
  assert.equal(ready().audible, true)
  assert.equal(ready().microphone, true)
  assert.equal(ready().interaction, true)
  stage.element('video').muted = true
  stage.element('video').dispatch('volumechange')
  assert.equal(ready().audible, false)
  stage.element('video').muted = false
  stage.element('video').dispatch('playing')
  stage.track.readyState = 'ended'
  stage.element('video').dispatch('playing')
  assert.equal(ready().microphone, false)
  stage.peerState('disconnected')
  assert.equal(ready().audible, false)
})

const captures = stage => stage.sent.filter(message => message.type === 'capture').map(message => message.enabled)

for (const permissionBeforeRelease of [true, false]) {
  test(`點麥克風補上權限（${permissionBeforeRelease ? '放開前' : '放開後'}取得）後開始收音，之後再點不會關閉`, async () => {
    let calls = 0, grant
    const stage = stageHarness({ getUserMedia: stream => {
      if (calls++ === 0) throw new Error('denied')
      return new Promise(resolve => { grant = () => resolve(stream) })
    } })
    await stage.connect()
    const mic = stage.element('mic')
    assert.equal(stage.element('stage').dataset.view, 'nomic')
    mic.dispatch('pointerdown')
    if (permissionBeforeRelease) { grant(); await flush() }
    mic.dispatch('pointerup')
    if (!permissionBeforeRelease) { grant(); await flush() }
    assert.equal(captures(stage).at(-1), true)
    assert.equal(stage.element('stage').dataset.view, 'idle')
    mic.dispatch('pointerdown'); mic.dispatch('pointerup')
    assert.equal(captures(stage).at(-1), true)
  })
}

test('沒有麥克風的訪客也能按停止鈕', async () => {
  const stage = stageHarness({ microphoneDenied: true })
  await stage.connect()
  stage.event({ seq: 1, type: 'speaking_start', turn_id: 'a' })
  stage.element('mic').dispatch('pointerdown')
  assert.deepEqual(stage.sent.at(-1), { type: 'interrupt' })
  assert.equal(stage.microphoneRequests.length, 1)
})

test('麥克風被拔掉時顯示出來，插回後自動恢復收音', async () => {
  let plugged = true
  const stage = stageHarness({ getUserMedia: stream => { if (!plugged) throw new Error('NotFoundError'); return stream } })
  await stage.connect()
  plugged = false
  stage.track.onended()
  await flush()
  assert.equal(stage.element('stage').dataset.view, 'nomic')
  plugged = true
  stage.deviceEvent('devicechange')
  await flush()
  assert.equal(stage.replaced.length, 1)
  assert.equal(stage.element('stage').dataset.view, 'idle')
  assert.equal(captures(stage).at(-1), true)
})

// The stage reads the talk mode from the console every five seconds.
const talkMode = (vad, extra) => stageHarness({ ...extra, respond: url => url === '/api/vad'
  ? { ok: true, status: 200, json: async () => ({ data: { enabled: vad.enabled } }) } : null })

test('數位人說話途中打開自動收音時，說完後仍會收音', async () => {
  const vad = { enabled: false }
  const stage = talkMode(vad)
  await stage.connect()
  assert.equal(captures(stage).at(-1), false)
  stage.event({ seq: 1, type: 'speaking_start', turn_id: 'a' })
  vad.enabled = true
  await stage.poll()
  assert.equal(captures(stage).at(-1), true)
  assert.equal(stage.track.enabled, true)
})

for (const [name, leave] of [
  ['角色轉場', stage => stage.event({ seq: 1, type: 'role_state', enabled: true, phase: 'transition' })],
  ['視窗失去焦點', stage => stage.windowEvent('blur')]
]) {
  test(`按住說話時${name}，不會留下開著的麥克風`, async () => {
    const stage = talkMode({ enabled: false })
    await stage.connect()
    stage.element('mic').dispatch('pointerdown')
    assert.equal(stage.track.enabled, true)
    leave(stage)
    assert.equal(captures(stage).at(-1), false)
    stage.event({ seq: 2, type: 'role_state', enabled: true, phase: 'ready' })
    assert.equal(stage.track.enabled, false)
  })
}

test('長按選單、拖曳與丟入檔案都不會離開舞台', () => {
  const stage = stageHarness()
  for (const type of ['contextmenu', 'dragstart', 'dragover', 'drop']) {
    let prevented = false
    stage.windowEvent(type, { preventDefault() { prevented = true } })
    assert.equal(prevented, true, type)
  }
})
