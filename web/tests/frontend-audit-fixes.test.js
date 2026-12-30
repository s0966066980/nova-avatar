// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { setImmediate } from 'node:timers/promises'
import vm from 'node:vm'
import test from 'node:test'
import { computed, effectScope, nextTick, reactive, ref, watch } from 'vue'

import * as attachments from '../src/conversationAttachments.js'
import { useWebRTC } from '../src/composables/useWebRTC.js'
import { applyStageSnapshot, useStageSettings } from '../src/composables/settings/useStageSettings.js'
import { stageText, normalizeStageLocale, stageItemCount, stageExportProgress } from '../src/stageLocale.js'
import { boardReopenPresentation } from '../src/stageBoardLayout.js'
import { configureReplyPlayout } from '../src/replyPlayout.js'
import enUS from '../src/locales/en-US.js'
import zhTW from '../src/locales/zh-TW.js'

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8')

function lookupKey(obj, keyPath) {
  return keyPath.split('.').reduce((acc, part) => (acc && part in acc ? acc[part] : undefined), obj)
}

function stageAuditHarness({ offerHandler, getUserMediaHandler, avatarIsReadyHandler, proximityEnabled = true } = {}) {
  const html = read('../stage.html')
  const script = html.match(/<script type="module">([\s\S]*?)<\/script>/)?.[1]
  const elements = new Map()
  const makeNode = (id, tagName = 'div') => {
    const handlers = new Map()
    return {
      id,
      tagName,
      hidden: false,
      disabled: id === 'mic',
      value: id === 'stageLocale' ? 'zh-TW' : '',
      dataset: {},
      style: { setProperty() {} },
      classList: { add() {}, remove() {}, toggle() {} },
      className: '',
      children: [],
      _text: '',
      get textContent() { return this._text },
      set textContent(value) {
        this._text = String(value ?? '')
        if (this._text === '') this.children = []
      },
      appendChild(child) { this.children.push(child); return child },
      clientWidth: 360,
      clientHeight: 640,
      addEventListener(type, handler) { handlers.set(type, handler) },
      dispatch(type) { handlers.get(type)?.({ preventDefault() {} }) },
      setAttribute() {},
      async play() {},
    }
  }
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, makeNode(id))
    return elements.get(id)
  }
  const offers = [], scheduledTimeouts = [], transceivers = [], sent = []
  let channel, peer, timerSeq = 0, rafQueue = []
  class Peer {
    constructor() { this.connectionState = 'new'; this._transceivers = []; peer = this }
    createDataChannel() {
      channel = { readyState: 'open', send(raw) { sent.push(JSON.parse(raw)) }, close() {} }
      return channel
    }
    addTrack(track) {
      const tr = { kind: track.kind || 'audio', direction: 'sendrecv', currentDirection: 'sendrecv', receiver: { track: { kind: track.kind || 'audio' } }, sender: { async replaceTrack() {} } }
      this._transceivers.push(tr)
      transceivers.push(tr)
    }
    addTransceiver(kind, init = {}) {
      const tr = { kind, init, direction: init.direction || 'recvonly', currentDirection: init.direction || 'recvonly', receiver: { track: { kind } }, sender: { async replaceTrack() {} } }
      this._transceivers.push(tr)
      transceivers.push(tr)
      return tr
    }
    getTransceivers() { return this._transceivers }
    async createOffer() { return { sdp: 'offer', type: 'offer' } }
    async setLocalDescription(value) { this.localDescription = value }
    async setRemoteDescription() {}
    close() { this.connectionState = 'closed' }
  }
  const context = {
    normalizeStageLocale, stageText, stageItemCount, stageExportProgress,
    newClientId: () => 'stage-audit-1',
    releaseSession: async () => {},
    avatarIsReady: avatarIsReadyHandler || (async () => true),
    downloadMedia: async () => {},
    configureReplyPlayout,
    document: {
      documentElement: { setAttribute() {} },
      getElementById: (id) => id === 'scene-record-controls' ? elements.get(id) || null : element(id),
      createElement: (tag) => makeNode('', tag),
    },
    window: { ResizeObserver: null },
    navigator: {
      mediaDevices: {
        getUserMedia: getUserMediaHandler || (async () => {
          const track = { kind: 'audio', enabled: false, stop() {} }
          return { getAudioTracks: () => [track], getTracks: () => [track] }
        })
      }
    },
    RTCPeerConnection: Peer,
    RTCSessionDescription: class { constructor(value) { Object.assign(this, value) } },
    MediaStream: class { getTracks() { return [] } addTrack() {} },
    StageCaptionWindow: class {},
    StageCaptionView: class {
      constructor({ container }) { this.container = container }
      append(text) { this.container.textContent += text }
      clear() { this.container.textContent = '' }
      destroy() {}
    },
    DEFAULT_STAGE_CAPTION_MAX_CHARS: 200,
    reactive: value => value,
    createApp: () => ({ mount() {} }),
    h: () => null,
    composerSettings: values => ({ composer_enabled: false, ...values }),
    shouldFadeStageReply: () => false,
    boardReopenPresentation,
    captionStyle: () => ({}),
    placeStageCaption: () => ({}),
    previewScale: () => 1,
    STAGE_CAPTION_RATIO: 0.2,
    STAGE_BOARD_PREVIEW_ITEMS: [],
    STAGE_BOARD_PREVIEW_TITLE: '',
    placeStageBoard: () => ({ width: 200, height: 200, left: 0, top: 0 }),
    fetch: async (url, options = {}) => {
      if (url === '/api/vad') return { ok: true, json: async () => ({ data: { enabled: true } }) }
      if (url === '/api/stage') return { ok: true, json: async () => ({ data: {} }) }
      if (url === '/api/proximity') return { ok: true, json: async () => ({ data: { enabled: proximityEnabled } }) }
      if (url === '/offer') {
        const body = JSON.parse(options.body)
        offers.push(body)
        if (offerHandler) return offerHandler(body)
        return { ok: true, status: 200, json: async () => ({ sessionid: 7, sdp: 'answer', type: 'answer' }) }
      }
      return { ok: true, status: 200, json: async () => ({}) }
    },
    setTimeout: (fn, delay) => {
      const id = ++timerSeq
      scheduledTimeouts.push({ id, delay, fn })
      return id
    },
    clearTimeout() {},
    setInterval() {},
    requestAnimationFrame: (fn) => { rafQueue.push(fn); return rafQueue.length },
    addEventListener() {},
  }
  const body = script.replace(/^import[\s\S]*?from '[^']+';\s*/gm, '')
  vm.runInNewContext(body, context)
  return {
    offers,
    scheduledTimeouts,
    transceivers,
    sent,
    element,
    get peer() { return peer },
    get channel() { return channel },
    flushRaf() { const list = rafQueue; rafQueue = []; list.forEach(fn => fn()) },
    async enter() { await element('veilBtn').onclick() },
    markConnected() {
      peer.connectionState = 'connected'
      peer.onconnectionstatechange()
      channel.onopen()
    },
    event(data) { channel.onmessage({ data: JSON.stringify(data) }) },
  }
}

test('AvatarSettingsTab binds musetalk.bbox_shift/extra_margin, cubic/linear options, and valid videoOutput i18n keys', () => {
  const src = read('../src/components/settings/AvatarSettingsTab.vue')
  assert.match(src, /v-model\.number="qualityDraft\.musetalk\.bbox_shift"/)
  assert.match(src, /v-model\.number="qualityDraft\.musetalk\.extra_margin"/)
  assert.match(src, /value="cubic"/)
  assert.match(src, /value="linear"/)
  assert.doesNotMatch(src, /value="bicubic"|value="bilinear"/)
  assert.doesNotMatch(src, /qualityDraft\.bbox_shift|qualityDraft\.extra_margin/)
  const keys = [...src.matchAll(/t\('(settings\.videoOutput\.[^']+)'\)/g)].map(m => m[1])
  assert.ok(keys.length > 0)
  for (const key of keys) {
    assert.notEqual(lookupKey(zhTW, key), undefined, `Missing zh-TW key: ${key}`)
    assert.notEqual(lookupKey(enUS, key), undefined, `Missing en-US key: ${key}`)
  }
})

test('SpeechSettingsTab binds vadDraft.min_silence_ms', () => {
  const src = read('../src/components/settings/SpeechSettingsTab.vue')
  assert.match(src, /v-model\.number="vadDraft\.min_silence_ms"/)
  assert.doesNotMatch(src, /min_silence_duration_ms/)
})

test('StageSettingsTab uses existing posTl..posBr i18n keys', () => {
  const src = read('../src/components/settings/StageSettingsTab.vue')
  assert.doesNotMatch(src, /presetTopLeft|presetTopCenter|presetTopRight|presetMidLeft|presetMidCenter|presetMidRight|presetBottomLeft|presetBottomCenter|presetBottomRight/)
  for (const k of ['posTl', 'posTc', 'posTr', 'posMl', 'posMc', 'posMr', 'posBl', 'posBc', 'posBr']) {
    const key = `settings.stage.${k}`
    assert.ok(src.includes(key), `Expected StageSettingsTab to reference ${key}`)
    assert.notEqual(lookupKey(zhTW, key), undefined, `Missing zh-TW key: ${key}`)
    assert.notEqual(lookupKey(enUS, key), undefined, `Missing en-US key: ${key}`)
  }
})

test('useStageSettings stageDirty is false after saving board_x: 0, board_transparency: 0', () => {
  applyStageSnapshot({
    stage: {
      board_x: 0,
      board_y: 0,
      board_transparency: 0,
      board_width: 252,
      board_height: 300,
      caption_max_chars: 120,
      idle_reset_seconds: 10,
    }
  })
  const { stageDirty } = useStageSettings()
  assert.equal(stageDirty.value, false)
})

test('stageLocale provides translations for proximity waiting prompt in all locales', () => {
  const key = '請靠近螢幕開始互動'
  for (const locale of ['en-US', 'ja-JP', 'ko-KR']) {
    assert.notEqual(stageText(key, locale), key, `Missing ${locale} translation for ${key}`)
  }
})

test('stage.html does not reschedule reconnect after 409 stage_occupied from reconnect loop', async () => {
  let attempt = 0
  const stage = stageAuditHarness({
    offerHandler: () => {
      attempt += 1
      if (attempt === 1) {
        return { ok: true, status: 200, json: async () => ({ sessionid: 1, sdp: 'a', type: 'answer' }) }
      }
      return { ok: false, status: 409, json: async () => ({ code: 'stage_occupied', msg: 'occupied' }) }
    }
  })
  await stage.enter()
  stage.markConnected()
  // Trigger a disconnect to enter scheduleStageReconnect()
  stage.peer.connectionState = 'disconnected'
  stage.peer.onconnectionstatechange()
  const retryTimers = stage.scheduledTimeouts.filter(t => t.delay === 1000)
  assert.equal(retryTimers.length, 1)
  // Run the reconnect timer; /offer returns 409 stage_occupied
  await retryTimers[0].fn()
  const afterTimers = stage.scheduledTimeouts.filter(t => t.delay === 1000)
  assert.equal(afterTimers.length, 1, 'Must NOT schedule another reconnect after 409 stage_occupied')
})

test('stage.html clears rail attention on speech_detected, re-enables language chips in teardown, and supports reopen-board button', async () => {
  const stage = stageAuditHarness()
  const langChips = ['zh-TW', 'en-US'].map((locale) => ({ dataset: { locale }, disabled: false, setAttribute() {} }))
  stage.element('stageLanguageRail').querySelectorAll = (sel) => (sel === '[data-locale]' ? langChips : [])
  await stage.enter()
  stage.markConnected()

  // Proximity greet lights up 1-Tap language rail attention without modal blocking; speech clears it
  stage.event({ seq: 1, type: 'proximity_greet', text: 'Hi' })
  assert.equal(stage.element('stageLanguageRail').dataset.attention, 'true')
  stage.event({ seq: 2, type: 'state', state: 'speech_detected' })
  assert.equal(stage.element('stageLanguageRail').dataset.attention, 'false')

  // Board reopen button appears when live board is closed
  stage.event({
    seq: 3,
    type: 'assistant_board',
    turn_id: 't1',
    board_id: 't1',
    board: { title: 'Test', items: [{ title: 'A', body: 'B' }] }
  })
  stage.flushRaf()
  assert.equal(stage.element('board').hidden, false)
  assert.equal(stage.element('openBoard').hidden, true)
  stage.element('hideBoard').dispatch('click')
  assert.equal(stage.element('board').hidden, true)
  assert.equal(stage.element('openBoard').hidden, false)
  stage.element('openBoard').dispatch('click')
  assert.equal(stage.element('board').hidden, false)
  assert.equal(stage.element('openBoard').hidden, true)

  // Language chips re-enabled on teardown & displayedBoardReceipts cleared
  stage.event({ seq: 4, type: 'conversation_settings_pending' })
  assert.equal(stage.element('stageLocale').disabled, true)
  assert.equal(stage.element('stageLanguageRail').dataset.switching, 'true')
  stage.peer.connectionState = 'disconnected'
  stage.peer.onconnectionstatechange()
  const retryTimer = stage.scheduledTimeouts.find(t => t.delay === 1000)
  assert.ok(retryTimer, 'expected reconnect timer')
  await retryTimer.fn()
  await setImmediate()
  assert.equal(stage.element('stageLocale').disabled, false)
  assert.equal(stage.element('stageLanguageRail').dataset.switching, 'false')
  // After teardown, board_displayed receipt for same turn_id/board_id/index should be re-sent
  const sentBefore = stage.sent.filter(m => m.type === 'board_displayed').length
  stage.markConnected()
  stage.event({
    seq: 1,
    type: 'assistant_board',
    turn_id: 't1',
    board_id: 't1',
    board: { title: 'Test', items: [{ title: 'A', body: 'B' }] }
  })
  stage.flushRaf()
  const sentAfter = stage.sent.filter(m => m.type === 'board_displayed').length
  assert.equal(sentAfter, sentBefore + 1, 'displayedBoardReceipts should have been cleared in teardown')
})

test('stage.html lights up 1-Tap language rail on auto-entry without auto-clear and sends proximity_locale_select on pick', async () => {
  const stage = stageAuditHarness()
  const { readFileSync } = await import('node:fs')
  const vm = await import('node:vm')
  const html = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
  const script = html.match(/<script type="module">([\s\S]*)<\/script>/)[1]
  const nodes = new Map()
  const scheduled = []
  const sent = []
  let peer = null
  let channel = null
  const mkNode = (id) => {
    const listeners = {}
    const node = {
      id, hidden: id === 'veil' || id === 'board', disabled: false,
      value: id === 'stageLocale' ? 'zh-TW' : '', textContent: '', dataset: {}, style: { setProperty() {} },
      classList: { add() {}, remove() {}, toggle() {}, contains() { return false } },
      attributes: {},
      setAttribute(k, v) { this.attributes[k] = String(v) },
      getAttribute(k) { return this.attributes[k] },
      addEventListener(type, fn) { (listeners[type] ||= []).push(fn) },
      dispatch(type, ev = { preventDefault() {}, stopPropagation() {} }) { (listeners[type] || []).forEach(fn => fn(ev)) },
      querySelectorAll() { return [] },
      appendChild() {},
      contains() { return false },
      clientWidth: 400, clientHeight: 700, offsetHeight: 60, scrollHeight: 60,
    }
    nodes.set(id, node)
    return node
  }
  const element = (id) => nodes.get(id) || mkNode(id)
  const langButtons = ['zh-TW', 'en-US'].map((locale) => ({ dataset: { locale }, onclick: null, disabled: false, setAttribute() {} }))
  element('stageLanguageRail').querySelectorAll = (sel) => (sel === '[data-locale]' ? langButtons : [])

  const body = script.replace(/^import[\s\S]*?from '[^']+';\s*/gm, '')
  vm.runInNewContext(body, {
    console, URL, Promise, Set, Map, JSON, Number, String, Boolean, Math, Date, Array, Object, Error, DOMException,
    window: { RTCPeerConnection: function MockPC() {}, location: { protocol: 'https:', hostname: 'localhost' }, isSecureContext: true },
    document: {
      getElementById: element,
      addEventListener() {},
      createElement: () => mkNode(`dyn-${nodes.size}`),
      documentElement: { setAttribute() {} },
      title: ''
    },
    navigator: { mediaDevices: { getUserMedia: async () => ({ getAudioTracks: () => [{ enabled: true, stop() {} }], getTracks: () => [{ stop() {} }] }) } },
    RTCPeerConnection: function MockPC() {
      peer = {
        connectionState: 'new',
        localDescription: { sdp: 'offer', type: 'offer' },
        ontrack: null, onconnectionstatechange: null,
        createDataChannel() {
          channel = { readyState: 'open', onopen: null, onmessage: null, onclose: null, onerror: null, send: (m) => sent.push(JSON.parse(m)), close() {} }
          return channel
        },
        addTransceiver() {}, addTrack() {}, getTransceivers: () => [],
        createOffer: async () => ({ sdp: 'offer', type: 'offer' }),
        setLocalDescription: async () => {}, setRemoteDescription: async () => {}, close() {}
      }
      return peer
    },
    RTCSessionDescription: function (x) { return x },
    MediaStream: function () { return { getTracks: () => [], addTrack() {} } },
    PointerEvent: function (t) { this.type = t },
    AudioContext: function () { return { state: 'running', resume: async () => {} } },
    requestAnimationFrame: (fn) => fn(),
    createApp: () => ({ mount() {} }), h: () => null, reactive: (o) => o,
    composerSettings: (v) => ({ composer_enabled: false, ...v }),
    normalizeStageLocale: (l) => l || 'zh-TW',
    stageText: (s) => s, stageItemCount: (n) => `${n} 項`, stageErrorGuidance: (k) => ({ message: k, actionKind: 'dismiss', actionLabel: 'ok' }),
    DEFAULT_STAGE_CAPTION_MAX_CHARS: 120,
    StageCaptionWindow: class { push() {} clear() {} },
    StageCaptionView: class { constructor({ container }) { this.container = container } append(text) { this.container.textContent += text } clear() { this.container.textContent = '' } destroy() {} },
    shouldFadeStageReply: () => false, configureReplyPlayout() {},
    newClientId: () => 'stage-test', releaseSession: async () => {}, avatarIsReady: async () => true,
    boardReopenPresentation: () => ({ style: {}, edge: 'top', icon: '▣' }),
    placeStageCaption: () => ({}), previewScale: () => 1,
    STAGE_CAPTION_RATIO: 0.9, STAGE_BOARD_PREVIEW_ITEMS: [], STAGE_BOARD_PREVIEW_TITLE: '',
    placeStageBoard: () => ({ width: 200, height: 200, left: 0, top: 0 }),
    fetch: async (url) => ({ ok: true, json: async () => {
      if (url === '/api/vad') return { data: { enabled: true } }
      if (url === '/api/stage') return { data: { composer_enabled: false, welcome_text: '歡迎！', welcome_speak: true } }
      if (url === '/api/proximity') return { data: { enabled: false } }
      return { sessionid: 9, sdp: 'answer', type: 'answer' }
    } }),
    setTimeout: (fn, delay) => { scheduled.push({ fn, delay }); return scheduled.length },
    clearTimeout() {}, setInterval() {}, addEventListener() {},
  })

  await new Promise((r) => setTimeout(r, 10))
  assert.ok(peer, 'expected RTCPeerConnection created on auto-entry')
  peer.connectionState = 'connected'
  peer.onconnectionstatechange()
  channel.onopen()

  // Initial auto-entry highlights 1-Tap rail without auto-clear timer
  assert.equal(element('stageLanguageRail').dataset.attention, 'true')
  assert.equal(scheduled.filter(t => t.delay === 20000).length, 0)

  // Picking a language clears attention and sends proximity_locale_select
  langButtons[1].onclick()
  assert.equal(element('stageLanguageRail').dataset.attention, 'false')
  assert.deepEqual(sent.filter(m => m.type === 'proximity_locale_select'), [{ type: 'proximity_locale_select', locale: 'en-US' }])

  // Receiving proximity_greet re-highlights 1-Tap rail with 20s auto-clear
  channel.onmessage({ data: JSON.stringify({ seq: 1, type: 'proximity_greet', text: '您好，歡迎蒞臨，請選擇使用語言' }) })
  assert.equal(element('stageLanguageRail').dataset.attention, 'true')
  assert.equal(scheduled.filter(t => t.delay === 20000).length, 1)

  void stage
})

test('stage.html reconnects when retrying mic on a recvonly audio transceiver and reuses acquired stream', async () => {
  let micCalls = 0
  let stopped = 0
  const stage = stageAuditHarness({
    proximityEnabled: false,
    getUserMediaHandler: async () => {
      micCalls += 1
      if (micCalls === 1) throw Object.assign(new Error('denied'), { name: 'NotAllowedError' })
      const track = { kind: 'audio', enabled: false, stop() { stopped += 1 } }
      return { getAudioTracks: () => [track], getTracks: () => [track] }
    }
  })
  await stage.enter()
  stage.markConnected()
  assert.equal(stage.offers.length, 1)
  assert.equal(stage.peer.getTransceivers()[0].direction, 'recvonly')
  assert.equal(micCalls, 1)

  // User taps mic to retry; should reconnect/renegotiate with the acquired stream attached (no extra getUserMedia, no premature stop)
  stage.element('mic').dispatch('pointerdown')
  await new Promise(r => setTimeout(r, 20))
  assert.ok(stage.offers.length >= 2, 'Should have reconnected when retrying mic on recvonly transceiver')
  assert.equal(micCalls, 2, 'Must reuse the acquired mic stream instead of calling getUserMedia again')
  assert.equal(stopped, 0, 'Must not stop the handed-off mic stream during teardown/connect')
  assert.equal(stage.peer.getTransceivers()[0].direction, 'sendrecv', 'Reconnected audio transceiver must be sendrecv')
})

test('conversationAttachments.attachmentRequest preserves plain-text error codes on 409/404', async () => {
  const prevFetch = globalThis.fetch
  try {
    globalThis.fetch = async () => ({
      ok: false,
      status: 409,
      async text() { return 'session_reset' },
      async json() { throw new SyntaxError('Unexpected token') },
    })
    await assert.rejects(() => attachments.attachmentRequest('/api/test'), /session_reset/)
  } finally {
    globalThis.fetch = prevFetch
  }
})

test('ConversationComposer mounts safely when crypto.randomUUID is undefined', async (t) => {
  const src = read('../src/components/ConversationComposer.vue')
  const setup = src.match(/<script setup>([\s\S]*?)<\/script>/)[1].replace(/^import .*$/gm, '')
  const props = reactive({
    sessionId: 1, clientId: 'c1', connected: false, enabled: true, stage: false,
    locale: 'zh-TW', settings: { ...attachments.composerDefaults }, modelValue: ''
  })
  const scope = effectScope()
  const context = {
    ...attachments, computed, nextTick, ref, watch,
    defineProps: () => props,
    defineEmits: () => () => {},
    defineExpose() {}, onMounted() {}, onBeforeUnmount() {},
    crypto: {}, FormData, AbortController,
    window: { matchMedia: () => ({ matches: true }), visualViewport: null },
    document: { activeElement: null },
    URL: { createObjectURL: () => 'blob:test', revokeObjectURL() {} },
    setTimeout: () => 1, clearTimeout() {}, clearInterval() {},
  }
  const comp = scope.run(vm.runInNewContext(`(function () { ${setup}; return { inputId } })`, context))
  t.after(() => scope.stop())
  assert.match(comp.inputId, /^composer-/)
})

test('useWebRTC does not reconnect if stopPlay runs while avatarIsReady is pending', async () => {
  const globalNames = ['navigator', 'RTCPeerConnection', 'RTCSessionDescription', 'MediaStream', 'fetch', 'document', 'setTimeout', 'clearTimeout']
  const previous = Object.fromEntries(globalNames.map(n => [n, Object.getOwnPropertyDescriptor(globalThis, n)]))
  const setGlobal = (n, v) => Object.defineProperty(globalThis, n, { value: v, configurable: true, writable: true })
  let peer, offerCount = 0, resolveHealth, pendingTimeout
  const track = { enabled: true, stop() {} }
  class FakePeer {
    constructor() { peer = this; this.connectionState = 'new' }
    createDataChannel() { return { readyState: 'open', send() {}, close() {} } }
    addTrack() {}
    addTransceiver() {}
    async createOffer() { offerCount += 1; return { sdp: 'offer', type: 'offer' } }
    async setLocalDescription(o) { this.localDescription = o }
    async setRemoteDescription() {}
    close() {}
  }
  try {
    setGlobal('navigator', { mediaDevices: { getUserMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }) } })
    setGlobal('RTCPeerConnection', FakePeer)
    setGlobal('RTCSessionDescription', class { constructor(v) { Object.assign(this, v) } })
    setGlobal('MediaStream', class { getTracks() { return [] } addTrack() {} })
    setGlobal('document', { getElementById: () => null })
    setGlobal('setTimeout', (fn, delay) => { if (delay === 500) pendingTimeout = fn; return 1 })
    setGlobal('clearTimeout', () => {})
    setGlobal('fetch', async (url) => {
      if (url === '/health') return new Promise(r => { resolveHealth = r })
      return { ok: true, json: async () => ({ sessionid: 5, sdp: 'answer', type: 'answer' }) }
    })

    const rtc = useWebRTC()
    await rtc.startPlay()
    assert.equal(offerCount, 1)

    peer.connectionState = 'failed'
    peer.onconnectionstatechange()
    assert.ok(pendingTimeout, 'expected reconnect timer')
    const timerPromise = pendingTimeout()
    rtc.stopPlay()
    resolveHealth({ json: async () => ({ ready: true, model_ready: true, switching: false }) })
    await timerPromise
    assert.equal(offerCount, 1, 'Must not reconnect after stopPlay during pending avatarIsReady')
  } finally {
    for (const n of globalNames) {
      if (previous[n]) Object.defineProperty(globalThis, n, previous[n])
      else delete globalThis[n]
    }
  }
})

test('DebugPanel clears interval on unmount', () => {
  const src = read('../src/components/DebugPanel.vue')
  assert.match(src, /onUnmounted/)
  assert.match(src, /clearInterval/)
})

test('App.vue loads saved settings, resets turn/recording flags on disconnect, handles mouseleave/touchcancel, and cleans up on unmount', () => {
  const src = read('../src/App.vue')
  assert.match(src, /STORAGE_KEYS\.settings/)
  assert.match(src, /@mouseleave="handleVoiceButtonRelease"/)
  assert.match(src, /@touchcancel="handleVoiceButtonRelease"/)
  assert.match(src, /isRecording\.value\s*=\s*false/)
  assert.match(src, /composerCaptureBefore\s*=\s*null/)
  assert.match(src, /cancelIdleCallback/)
  assert.match(src, /consoleSessionStarted\s*=\s*false/)
  assert.match(src, /assistantStreamState\.clear\(\)/)
})

test('ProximityPreviewPanel, VoiceTestPanel, and KnowledgeWorkbench have in-flight / stale guards', () => {
  const prox = read('../src/components/ProximityPreviewPanel.vue')
  assert.match(prox, /polling|inFlight/i)
  const vt = read('../src/components/VoiceTestPanel.vue')
  assert.match(vt, /silent/)
  const kw = read('../src/components/KnowledgeWorkbench.vue')
  assert.match(kw, /expandedChunksDocId\.value\s*!==\s*doc\.id|chunksRequestId/)
})

test('App.vue guards PTT mouseleave release and preserves reconnecting state on retryable startPlay error', () => {
  const app = read('../src/App.vue')
  assert.match(app, /const handleVoiceButtonRelease = \(\) => \{\s*if \(!isRecordingVoice\.value\) return/)
  assert.match(app, /window\.addEventListener\('mouseup', handleVoiceButtonRelease\)/)
  assert.match(app, /window\.addEventListener\('blur', handleVoiceButtonRelease\)/)
  assert.match(app, /if \(!\(error\.retryable && connectionStatus\.value === 'reconnecting'\)\)/)
})
