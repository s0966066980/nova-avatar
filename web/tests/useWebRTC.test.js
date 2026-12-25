// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

import { useWebRTC } from '../src/composables/useWebRTC.js'

const source = readFileSync(
  new URL('../src/composables/useWebRTC.js', import.meta.url),
  'utf8'
)
const appSource = readFileSync(
  new URL('../src/App.vue', import.meta.url),
  'utf8'
)

test('WebRTC 同時承載麥克風上行與語音事件', () => {
  assert.match(source, /getUserMedia/)
  assert.match(source, /pc\.addTrack\(microphoneStream\.getAudioTracks\(\)\[0\]/)
  assert.match(source, /createDataChannel\('voice-events'/)
})

test('麥克風請求啟用瀏覽器迴音與噪音處理', () => {
  assert.match(source, /echoCancellation:\s*true/)
  assert.match(source, /noiseSuppression:\s*true/)
  assert.match(source, /autoGainControl:\s*true/)
})

test('資料通道失效時會關閉收音並進入重連狀態', () => {
  assert.match(source, /eventChannel\.onclose/)
  assert.match(source, /setCaptureEnabled\(false\)/)
  assert.match(source, /notifyConnection\('reconnecting'\)/)
})

test('控制台連線後維持收音關閉，需由麥克風按鈕手動開啟', () => {
  assert.match(source, /startPlayOnce = async \(initialCapture = false\)/)
  assert.match(source, /await startPlayOnce\(\)/)
  assert.match(appSource, /openSession: startPlay,/)
})

test('重複 startPlay 共用 offer，分開抵達的音畫軌維持同一播放器', async () => {
  const globalNames = [
    'navigator', 'RTCPeerConnection', 'RTCSessionDescription',
    'MediaStream', 'fetch', 'document'
  ]
  const previous = Object.fromEntries(
    globalNames.map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)])
  )
  const setGlobal = (name, value) => {
    Object.defineProperty(globalThis, name, {
      value, configurable: true, writable: true
    })
  }
  let peerCount = 0
  let offerCount = 0
  let peer
  const playbackBindings = []
  const video = { set srcObject(value) { if (value) playbackBindings.push(value) } }
  const microphoneTrack = { enabled: true, stop() {} }
  const microphoneStream = {
    getAudioTracks: () => [microphoneTrack],
    getTracks: () => [microphoneTrack]
  }

  class FakePeerConnection {
    constructor() {
      peerCount += 1
      peer = this
      this.localDescription = null
    }
    createDataChannel() {
      this.channel = { readyState: 'open', send() {}, close() {} }
      return this.channel
    }
    addTrack() {}
    addTransceiver() {}
    async createOffer() {
      offerCount += 1
      return { sdp: 'offer', type: 'offer' }
    }
    async setLocalDescription(offer) {
      this.localDescription = offer
    }
    async setRemoteDescription() {}
    close() {}
  }

  try {
    setGlobal('navigator', {
      mediaDevices: { getUserMedia: async () => microphoneStream }
    })
    setGlobal('RTCPeerConnection', FakePeerConnection)
    setGlobal('RTCSessionDescription', class {
      constructor(value) { Object.assign(this, value) }
    })
    setGlobal('MediaStream', class {
      tracks = []
      getTracks() { return this.tracks }
      addTrack(track) { this.tracks.push(track) }
    })
    setGlobal('fetch', async () => ({
      ok: true,
      json: async () => ({ sessionid: 7, sdp: 'answer', type: 'answer' })
    }))
    setGlobal('document', { getElementById: (id) => id === 'video' ? video : null })

    const { startPlay, stopPlay, setCaptureEnabled } = useWebRTC()
    const first = startPlay()
    const second = startPlay()

    assert.equal(first, second)
    assert.equal(await first, 7)
    assert.equal(peerCount, 1)
    assert.equal(offerCount, 1)
    assert.equal(microphoneTrack.enabled, false)
    const audioTrack = { id: 'remote-audio', kind: 'audio' }
    const videoTrack = { id: 'remote-video', kind: 'video' }
    peer.ontrack({ track: audioTrack })
    peer.ontrack({ track: videoTrack })
    peer.ontrack({ track: audioTrack })
    assert.equal(playbackBindings.length, 1, 'track arrival restarted the media clock')
    assert.deepEqual(playbackBindings[0].getTracks(), [audioTrack, videoTrack])
    setCaptureEnabled(true)
    const roleEvent = (seq, mode) => peer.channel.onmessage({ data: JSON.stringify({
      seq, type: 'role_state', enabled: true, phase: 'ready', mode
    }) })
    roleEvent(1, 'visitor')
    assert.equal(microphoneTrack.enabled, true, 'another page cannot mute console capture')
    roleEvent(2, 'console')
    assert.equal(microphoneTrack.enabled, true, 'restore the existing capture request')
    setCaptureEnabled(false)
    roleEvent(3, 'visitor')
    roleEvent(4, 'console')
    assert.equal(microphoneTrack.enabled, false, 'role events cannot grant microphone consent')
    assert.equal(offerCount, 1)
    stopPlay()
  } finally {
    for (const name of globalNames) {
      if (previous[name]) {
        Object.defineProperty(globalThis, name, previous[name])
      } else {
        delete globalThis[name]
      }
    }
  }
})

function fakeBrowser(t, fetchOffer) {
  const track = { enabled: true, stop() {} }
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] }
  const peers = []
  const values = {
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    RTCPeerConnection: class {
      constructor() { peers.push(this) }
      createDataChannel() {
        this.channel = { readyState: 'open', send() {}, close() {} }
        return this.channel
      }
      addTrack() {}
      addTransceiver() {}
      async createOffer() { return { sdp: 'offer', type: 'offer' } }
      async setLocalDescription(value) { this.localDescription = value }
      async setRemoteDescription() {}
      close() {}
    },
    RTCSessionDescription: class { constructor(value) { Object.assign(this, value) } },
    MediaStream: class { getTracks() { return [] } addTrack() {} },
    fetch: fetchOffer,
    document: { getElementById: () => null }
  }
  for (const [name, value] of Object.entries(values)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true })
    t.after(() => previous ? Object.defineProperty(globalThis, name, previous) : delete globalThis[name])
  }
  return peers
}

const settle = () => new Promise(resolve => setImmediate(resolve))

test('斷線後以漸增間隔持續重連，後端恢復即連上，且只通知一次失敗', async (t) => {
  let online = true
  let offers = 0
  const peers = fakeBrowser(t, async () => {
    offers += 1
    if (!online) throw new Error('offline')
    return { ok: true, json: async () => ({ sessionid: 7, sdp: 'answer', type: 'answer' }) }
  })
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const states = []
  const notices = []
  const rtc = useWebRTC({ onConnectionState: s => states.push(s), onNotification: m => notices.push(m) })
  await rtc.startPlay()
  online = false
  peers.at(-1).channel.onclose()
  for (const delay of [500, 1000, 2000]) {
    assert.equal(states.at(-1), 'reconnecting', 'the page stays connectable between retries')
    const before = offers
    t.mock.timers.tick(delay - 1)
    await settle()
    assert.equal(offers, before)
    t.mock.timers.tick(1)
    await settle()
    assert.equal(offers, before + 1)
  }
  assert.equal(notices.length, 1)
  online = true
  t.mock.timers.tick(4000)
  await settle()
  assert.equal(offers, 5)
  assert.equal(states.at(-1), 'preparing')
  rtc.stopPlay()
})

test('手動中斷或手動連線失敗後不再自動重連', async (t) => {
  let offers = 0
  let online = true
  const peers = fakeBrowser(t, async () => {
    offers += 1
    if (!online) throw new Error('offline')
    return { ok: true, json: async () => ({ sessionid: 7, sdp: 'answer', type: 'answer' }) }
  })
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const rtc = useWebRTC()
  await rtc.startPlay()
  online = false
  peers.at(-1).channel.onclose()
  rtc.stopPlay()
  t.mock.timers.tick(60000)
  await settle()
  assert.equal(offers, 1)
  await assert.rejects(rtc.startPlay(), /offline/)
  t.mock.timers.tick(60000)
  await settle()
  assert.equal(offers, 2)
})

test('瀏覽器擋下有聲播放時回報 blocked，點擊後恢復；並回報目前的收音請求', async (t) => {
  const peers = fakeBrowser(t, async () => (
    { ok: true, json: async () => ({ sessionid: 7, sdp: 'answer', type: 'answer' }) }
  ))
  let allowed = false
  const video = { play: async () => {
    if (!allowed) throw Object.assign(new Error('gesture'), { name: 'NotAllowedError' })
  } }
  globalThis.document.getElementById = id => id === 'video' ? video : null
  const states = []
  const rtc = useWebRTC({ onPlaybackState: state => states.push(state) })
  await rtc.startPlay()
  peers[0].ontrack({ track: { id: 'audio' } })
  await settle()
  assert.equal(states.at(-1), 'blocked')
  allowed = true
  await rtc.resumePlayback()
  assert.equal(states.at(-1), 'playing')
  assert.equal(rtc.getCaptureRequested(), false)
  rtc.setCaptureEnabled(true)
  assert.equal(rtc.getCaptureRequested(), true)
  rtc.stopPlay()
  assert.equal(states.at(-1), 'idle')
})

test('App 只取用 useWebRTC 有提供的方法', () => {
  const used = appSource.match(/const \{([^}]*)\} = webrtc\n/)[1].split(',').map(name => name.trim()).filter(Boolean)
  const offered = useWebRTC()
  assert.deepEqual(used.filter(name => typeof offered[name] !== 'function'), [])
})
