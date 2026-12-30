// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Drives the real stage page in headless Chrome with a scripted connection and checks,
// in every state and at every supported shape, that no control overlaps another, leaves
// the 9:16 stage, or is hard to hit.
//
// Needs Chrome (see helpers/browserHarness.js); skipped without it except under CI.
// STAGE_SCREENSHOTS=<dir> also saves a screenshot per state and size.
import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import path from 'node:path'
import { openConsoleHarness } from './helpers/browserHarness.js'

const screenshotDir = process.env.STAGE_SCREENSHOTS
const viewports = [[1920, 1080], [1080, 1920], [1366, 768], [390, 844]].map(([width, height]) => ({ width, height }))
const items = [
  ['sailboat', '#2a56b0', '搭遊艇要怎麼安排？'], ['pool', '#168a93', '介紹一下泳池'],
  ['restroom', '#e58422', '洗手間在哪裡？'], ['car-front-fill', '#2f9e62', '這裡的停車和公車資訊？']
].map(([icon, color, question]) => ({ icon, color, question }))
const settings = {
  ask_set: 0, ask_sets: [{ name: '飯店', items }], composer_enabled: true, idle_reset_seconds: 60,
  board_style: 'cue', board_width: 720, board_height: 290, board_x: 100, board_y: 98, board_transparency: 28, board_open_x: 88, board_open_y: 37
}
const longest = ['威尼斯西餐廳早餐可以吃到什麼？', 'What is there for kids at the main pool?', '子供向けの施設はどこにありますか？']

/* global window, document, innerWidth, innerHeight, MediaStream */
function fakeConnection() {
  window.sent = []
  window.blocked = []
  document.addEventListener('securitypolicyviolation', event => window.blocked.push(event.blockedURI + ' ' + event.violatedDirective))
  let seq = 0
  window.RTCPeerConnection = class {
    constructor() { window.peer = this; this.connectionState = 'new' }
    createDataChannel() {
      return window.channel = { readyState: 'open', send: raw => window.sent.push(JSON.parse(raw)), close() {} }
    }
    addTrack() {}
    addTransceiver() {}
    getTransceivers() { return [] }
    async createOffer() { return { type: 'offer', sdp: 'x' } }
    async setLocalDescription(value) { this.localDescription = value }
    async setRemoteDescription() { this.connectionState = 'connected'; this.onconnectionstatechange(); window.channel.onopen() }
    close() {}
  }
  window.RTCSessionDescription = class { constructor(value) { Object.assign(this, value) } }
  window.HTMLMediaElement.prototype.play = async () => {}
  const track = { readyState: 'live', enabled: false, muted: false, stop() {}, addEventListener() {} }
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia: async () => {
    if (window.denyMicrophone) throw new Error('denied')
    return Object.assign(new MediaStream(), { getAudioTracks: () => [track], getTracks: () => [track] })
  } } })
  window.say = (...events) => { for (const event of events) window.channel.onmessage({ data: JSON.stringify({ seq: ++seq, ...event }) }) }
}

// Runs in the page: every visible control, and what is wrong with it.
function inspect() {
  const stage = document.getElementById('stage').getBoundingClientRect()
  const visible = [...document.querySelectorAll('.ask-picture,.follow-up,.stage-mic,.stage-caption,.corner,.language-menu,.language-menu button,.composer-toggle,.board-reopen,.float-board,.board-close,.conversation-composer,.stage-composer button')]
    .filter(node => node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) && !(node.matches('.stage-caption') && !node.textContent))
    .map(node => ({ name: node.id || node.className, box: node.getBoundingClientRect(), node }))
  const problems = []
  for (const [index, { name, box, node }] of visible.entries()) {
    if (box.left < Math.max(0, stage.left) - 1 || box.right > Math.min(innerWidth, stage.right) + 1 || box.top < -1 || box.bottom > innerHeight + 1) problems.push(`${name} leaves the stage`)
    if (node.scrollWidth > node.clientWidth + 1 && !node.matches('.float-board,.conversation-composer,.stage-mic')) problems.push(`${name} is cut off (${node.scrollWidth} in ${node.clientWidth})`)
    if (node.tagName === 'BUTTON' && Math.min(box.width, box.height) < 34) problems.push(`${name} is only ${Math.round(box.width)}×${Math.round(box.height)}`)
    if (node.matches('.stage-caption.reply') && node.scrollHeight > node.clientHeight + 1) problems.push(`${name} loses a line`)
    if (node.matches('.stage-composer button,.board-close') && node.innerText.trim()) problems.push(`${name} has text`)
    for (const other of visible.slice(index + 1)) {
      if (node.contains(other.node)) continue
      // The language list lies over whatever is there, and closes with the next tap.
      if ([node, other.node].some(item => item.closest('.language-menu')) && !(node.closest('.language-menu') && other.node.closest('.language-menu')) && !(node.matches('.corner') || other.node.matches('.corner'))) continue
      const width = Math.min(box.right, other.box.right) - Math.max(box.left, other.box.left)
      const height = Math.min(box.bottom, other.box.bottom) - Math.max(box.top, other.box.top)
      if (width > 1 && height > 1) problems.push(`${name} overlaps ${other.name}`)
    }
  }
  const count = selector => visible.filter(item => item.node.matches(selector)).length
  return { problems, pictures: count('.ask-picture'), followUps: count('.follow-up'), board: count('.float-board'), caption: document.querySelector('.stage-caption.reply').checkVisibility({ checkVisibilityCSS: true }) }
}

test('舞台在各種畫面比例與每個狀態下都不重疊、不出界、按得到', { timeout: 120_000 }, async t => {
  const harness = await openConsoleHarness(t)
  if (!harness) return
  const { browser, origin } = harness
  if (screenshotDir) mkdirSync(screenshotDir, { recursive: true })
  const failures = []
  await Promise.all(viewports.map(async viewport => {
    const page = await browser.newPage({ viewport })
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    page.setDefaultTimeout(8000)
    await page.addInitScript(fakeConnection)
    await page.route(url => /^\/(api|offer)/.test(url.pathname), route => {
      const url = new URL(route.request().url()).pathname
      const data = url === '/api/vad' ? { enabled: true } : url === '/api/stage' ? settings
        : url.startsWith('/api/conversation') ? { files: [], selection: [], bytes: 0, vision_ready: true } : {}
      return route.fulfill({ json: { code: 0, data, sessionid: 7, sdp: 'x', type: 'answer' } })
    })
    await page.goto(`${origin}stage.html`)
    const say = (...events) => page.evaluate(list => window.say(...list), events)
    const check = async (label, expected) => {
      const where = `${label} @ ${viewport.width}×${viewport.height}`
      const deadline = Date.now() + 8000
      let wrong
      // A slow machine may still be loading the settings or fading: only what stays wrong is a failure.
      do {
        await page.waitForTimeout(450)
        const { problems, ...seen } = await page.evaluate(inspect)
        wrong = problems.length ? [`${where}: ${problems.join('; ')}`] : []
        for (const [key, value] of Object.entries(expected)) if (seen[key] !== value) wrong.push(`${where}: ${key} is ${seen[key]}, not ${value}`)
      } while (wrong.length && Date.now() < deadline)
      failures.push(...wrong)
      if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, `${label}-${viewport.width}x${viewport.height}.png`) })
    }

    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, `enter-${viewport.width}x${viewport.height}.png`) })
    // The entrance is one button: a tap anywhere starts.
    await page.mouse.click(viewport.width / 2, viewport.height * .8)
    await page.waitForFunction(() => document.getElementById('veil').hidden)
    await check('waiting', { pictures: 4, followUps: 0 })

    await page.click('#stageLanguage')
    await check('languages', { pictures: 4 })
    assert.equal(await page.evaluate(() => document.querySelectorAll('.language-menu button[aria-pressed=true]').length), 1)
    await page.keyboard.press('Escape')
    assert.equal(await page.isVisible('#languageMenu'), false)
    await page.click('#stageLanguage')
    // One tap on a picture closes the list and asks.
    await page.click('.ask-picture:nth-child(2)')
    assert.equal(await page.isVisible('#languageMenu'), false)
    assert.deepEqual(await page.evaluate(() => window.sent.at(-1)), { type: 'ask', text: '介紹一下泳池' })
    await check('thinking', { pictures: 0, followUps: 0, caption: false })

    await say({ type: 'speaking_start', turn_id: 'a' }, { type: 'assistant_fragment', turn_id: 'a', text: '我們有二十五公尺的高空無邊際泳池，池邊有水上酒吧。' },
      { type: 'follow_ups', turn_id: 'a', questions: longest })
    await page.waitForFunction(() => document.getElementById('reply').textContent.includes('\n'))
    await check('speaking', { pictures: 0, followUps: 0, caption: true })

    await say({ type: 'assistant_board', turn_id: 'a', board: { title: '泳池設施', items: [{ title: '水上酒吧', body: '傍晚可以看夕陽' }, { title: '兒童池', body: '在主池旁邊' }] } })
    await check('board', { pictures: 0, board: 1, caption: true })

    await say({ type: 'speaking_end', turn_id: 'a' }, { type: 'state', state: 'listening' })
    await check('follow-ups', { pictures: 4, followUps: 3, board: 0, caption: false })

    await say({ type: 'role_state', enabled: true, phase: 'ready', mode: 'visitor', can_return: true },
      { type: 'assistant_response_start', turn_id: 'g', input_source: 'greeting' }, { type: 'speaking_start', turn_id: 'g' },
      { type: 'assistant_fragment', turn_id: 'g', text: '歡迎光臨，點一下圖示就能問我。' })
    await check('greeting', { pictures: 4, caption: true })

    await say({ type: 'speaking_end', turn_id: 'g' })
    await page.click('#composerToggle')
    await check('typing', { pictures: 0, followUps: 0 })
    assert.equal(await page.evaluate(() => document.activeElement.tagName), 'TEXTAREA')
    await page.click('#composerToggle')
    await say({ type: 'state', state: 'error', error: 'pipeline_error' })
    await check('error', { pictures: 4 })

    await page.evaluate(() => { window.peer.connectionState = 'failed'; window.peer.onconnectionstatechange() })
    if (screenshotDir) await page.screenshot({ path: path.join(screenshotDir, `offline-${viewport.width}x${viewport.height}.png`) })
    await page.evaluate(() => { window.denyMicrophone = true })
    await page.mouse.click(viewport.width / 2, viewport.height / 2)
    await page.waitForFunction(() => document.getElementById('veil').hidden)
    await check('no-microphone', { pictures: 4, followUps: 0 })
    assert.equal(await page.getAttribute('#stage', 'data-view'), 'nomic')
    assert.deepEqual(await page.evaluate(() => window.blocked), [])
    assert.deepEqual(errors, [], `page errors at ${viewport.width}×${viewport.height}`)
    await page.close()
  }))
  assert.equal(failures.length, 0, `stage problems:\n${failures.join('\n')}`)
})
