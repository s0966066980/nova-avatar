// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { ASK_COLORS, ASK_ICONS, activeAskItems, askPictures, followUpBoxes } from '../src/stage/stageAsk.js'
import { CAPTION_COLUMNS, captionLines, createCaption, textColumns } from '../src/stage/stageCaptionLine.js'
import { stageHarness } from './helpers/stageHarness.js'

const tap = (stage, id, name, n) => stage.element(id).dispatch('click', {
  target: { closest: selector => selector === `[data-${name}]` ? { dataset: { [name]: String(n) } } : null }
})
const view = stage => stage.element('stage').dataset.view

test('點圖示直接送出設定好的問句，並立刻進入思考畫面', async () => {
  const stage = stageHarness()
  await stage.connect()
  assert.equal(view(stage), 'idle')
  assert.match(stage.element('askPictures').innerHTML, /aria-label="介紹一下泳池"[\s\S]*bi-pool/)
  tap(stage, 'askPictures', 'ask', 0)
  assert.deepEqual(stage.sent.at(-1), { type: 'ask', text: '介紹一下泳池' })
  assert.equal(view(stage), 'thinking')
  assert.equal(stage.element('said').textContent, '介紹一下泳池')
})

test('回答後顯示延伸詢問句子框，點了就以那一句提問；下一輪與下一位訪客不會看到舊的', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'speaking_start', turn_id: 'a' })
  stage.event({ seq: 2, type: 'follow_ups', turn_id: 'a', questions: ['有兒童池嗎？', '<b>？'] })
  assert.equal(view(stage), 'speaking')
  stage.event({ seq: 3, type: 'speaking_end', turn_id: 'a' })
  assert.equal(view(stage), 'idle')
  assert.match(stage.element('followUps').innerHTML, /有兒童池嗎？/)
  assert.doesNotMatch(stage.element('followUps').innerHTML, /<b>/)
  tap(stage, 'followUps', 'follow', 0)
  assert.deepEqual(stage.sent.at(-1), { type: 'ask', text: '有兒童池嗎？' })
  stage.event({ seq: 4, type: 'follow_ups', questions: [] })
  assert.equal(stage.element('followUps').innerHTML, '')
  stage.event({ seq: 5, type: 'follow_ups', questions: ['泳池多長？'] })
  stage.event({ seq: 6, type: 'conversation_reset' })
  assert.equal(stage.element('followUps').innerHTML, '')
})

test('串流回答說話途中又收到思考狀態時，字幕與說話畫面不中斷', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'state', state: 'llm' })
  assert.equal(view(stage), 'thinking')
  stage.event({ seq: 2, type: 'speaking_start', turn_id: 'a' })
  stage.event({ seq: 3, type: 'state', state: 'llm' })
  assert.equal(view(stage), 'speaking')
  stage.event({ seq: 4, type: 'turn_cancelled', turn_id: 'a' })
  stage.event({ seq: 5, type: 'state', state: 'stt' })
  assert.equal(view(stage), 'thinking')
})

test('打斷進行中的回答提問時，被打斷那一輪的收尾不會讓圖示閃回來，看板也收起', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'assistant_response_start', turn_id: 'g', input_source: 'greeting' })
  stage.event({ seq: 2, type: 'speaking_start', turn_id: 'g' })
  stage.event({ seq: 3, type: 'assistant_board', turn_id: 'g', board: { title: '餐廳', items: [{ title: '西餐廳', body: '' }] } })
  tap(stage, 'askPictures', 'ask', 0)
  assert.equal(stage.element('board').hidden, true)
  for (const [seq, event] of [{ type: 'turn_cancelled' }, { type: 'speaking_end' }, { type: 'state', state: 'listening' }, { type: 'state', state: 'tail_guard' }].entries()) {
    stage.event({ seq: seq + 4, ...event })
    assert.equal(view(stage), 'thinking', event.type)
  }
  stage.event({ seq: 8, type: 'state', state: 'llm' })
  stage.event({ seq: 9, type: 'speaking_start', turn_id: 'a' })
  assert.equal(view(stage), 'speaking')
  stage.event({ seq: 10, type: 'turn_cancelled', turn_id: 'a' })
  stage.event({ seq: 11, type: 'state', state: 'listening' })
  assert.equal(view(stage), 'idle')
})

test('連點兩下同一張圖只問一次；上一次的錯誤閃爍不會留住圖示', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'state', state: 'error', error: 'pipeline_error' })
  assert.equal(view(stage), 'error')
  tap(stage, 'askPictures', 'ask', 0)
  assert.equal(view(stage), 'thinking')
  stage.event({ seq: 2, type: 'state', state: 'llm' })
  tap(stage, 'askPictures', 'ask', 0)
  assert.equal(stage.sent.filter(message => message.type === 'ask').length, 1)
})

test('說完話後圖示直接回來，尾段狀態不會讓它消失再出現', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'speaking_start', turn_id: 'a' })
  for (const [seq, event] of [{ type: 'speaking_end' }, { type: 'state', state: 'tail_guard' }, { type: 'state', state: 'listening' }].entries()) {
    stage.event({ seq: seq + 2, ...event })
    assert.equal(view(stage), 'idle', event.state)
  }
})

test('停止鈕按下立刻有反應；思考中也能停', async () => {
  for (const event of [{ type: 'speaking_start', turn_id: 'a' }, { type: 'state', state: 'llm' }]) {
    const stage = stageHarness()
    await stage.connect()
    stage.event({ seq: 1, ...event })
    stage.element('mic').dispatch('pointerdown')
    stage.element('mic').dispatch('pointerup')
    assert.deepEqual(stage.sent.at(-1), { type: 'interrupt' })
    assert.equal(view(stage), 'idle')
  }
})

test('訪客換過的語言，離開後自動換回；換完就走、沒有提問也一樣', async () => {
  const locales = stage => stage.sent.filter(message => message.type === 'conversation_settings').map(message => message.settings.locale)
  const asked = stageHarness()
  await asked.connect()
  asked.chooseLanguage('en-US')
  asked.event({ seq: 1, type: 'conversation_settings', locale: 'en-US' })
  asked.event({ seq: 2, type: 'user_transcript', text: 'Is there a pool?' })
  assert.equal(asked.pending(60000).length, 0, '對話中的訪客不會被換掉語言')
  asked.event({ seq: 3, type: 'conversation_reset' })
  asked.event({ seq: 4, type: 'role_state', enabled: true, phase: 'resetting' })
  await asked.elapse(1000)
  assert.deepEqual(locales(asked), ['en-US'], '角色重新開始時先等')
  asked.event({ seq: 5, type: 'role_state', enabled: true, phase: 'ready' })
  await asked.elapse(1000)
  assert.deepEqual(locales(asked), ['en-US', 'zh-TW'])
  asked.event({ seq: 6, type: 'conversation_settings', locale: 'zh-TW' })
  asked.event({ seq: 7, type: 'conversation_reset' })
  await asked.elapse(1000)
  assert.equal(locales(asked).length, 2)

  const silent = stageHarness()
  await silent.connect()
  silent.chooseLanguage('ko-KR')
  silent.event({ seq: 1, type: 'conversation_settings', locale: 'ko-KR' })
  await silent.elapse(60000)
  assert.deepEqual(locales(silent), ['ko-KR', 'zh-TW'])
})

test('語言清單：點一下打開，選了、點旁邊、斷線或沒人理都會收起；選同一個語言不重新切換', async () => {
  const stage = stageHarness()
  await stage.connect()
  const menu = stage.element('languageMenu'), button = stage.element('stageLanguage')
  const outside = { target: { closest: () => null } }
  assert.equal(menu.hidden, true)
  button.onclick()
  assert.equal(menu.hidden, false)
  stage.chooseLanguage('zh-TW')
  assert.equal(menu.hidden, true)
  assert.equal(stage.sent.some(message => message.type === 'conversation_settings'), false)
  button.onclick()
  stage.windowEvent('pointerdown', outside)
  assert.equal(menu.hidden, true)
  button.onclick()
  await stage.elapse(60000)
  assert.equal(menu.hidden, true, '訪客走了')
  button.onclick()
  stage.peerState('failed')
  assert.equal(menu.hidden, true)
})

test('換了語言，畫面上不留上一種語言的字幕、句子框和看板', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'follow_ups', questions: ['泳池幾點開'] })
  stage.event({ seq: 2, type: 'assistant_board', turn_id: 'a', board: { title: '泳池', items: [{ title: '深度', body: '120 公分' }] } })
  stage.event({ seq: 3, type: 'conversation_settings', locale: 'zh-TW' })
  assert.equal(stage.element('board').hidden, false, '同一種語言不清掉回答')
  stage.event({ seq: 4, type: 'conversation_settings', locale: 'en-US' })
  assert.equal(stage.element('board').hidden, true)
  assert.doesNotMatch(stage.element('followUps').innerHTML, /泳池/)
})

test('控制台換的語言不會被舞台換回去', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'conversation_settings', locale: 'en-US' })
  stage.event({ seq: 2, type: 'conversation_reset' })
  await stage.elapse(1000)
  assert.equal(stage.sent.some(message => message.type === 'conversation_settings'), false)
})

test('後端拒絕提問時立即恢復，不會卡在思考中', async () => {
  const stage = stageHarness()
  await stage.connect()
  tap(stage, 'askPictures', 'ask', 0)
  stage.event({ seq: 1, type: 'state', state: 'error', error: 'unknown_question' })
  stage.event({ seq: 2, type: 'state', state: 'listening' })
  await stage.elapse(1600)
  assert.equal(view(stage), 'idle')
})

test('閒置招呼期間圖示仍可點；轉場與斷線時不送出提問', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'assistant_response_start', turn_id: 'g', input_source: 'greeting' })
  stage.event({ seq: 2, type: 'speaking_start', turn_id: 'g' })
  assert.equal(view(stage), 'idle')
  stage.event({ seq: 3, type: 'speaking_end', turn_id: 'g' })
  stage.event({ seq: 4, type: 'assistant_response_start', turn_id: 'a', input_source: 'text' })
  stage.event({ seq: 5, type: 'speaking_start', turn_id: 'a' })
  assert.equal(view(stage), 'speaking')
  stage.event({ seq: 6, type: 'speaking_end', turn_id: 'a' })
  stage.event({ seq: 7, type: 'role_state', enabled: true, phase: 'transition', mode: 'visitor' })
  const before = stage.sent.length
  tap(stage, 'askPictures', 'ask', 0)
  assert.equal(stage.sent.length, before)
})

test('外語訪客點圖示時不顯示中文問句，自己說的話照常顯示', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'conversation_settings', locale: 'en-US' })
  tap(stage, 'askPictures', 'ask', 0)
  stage.event({ seq: 2, type: 'user_transcript', text: '介紹一下泳池' })
  assert.equal(stage.element('said').textContent, '')
  stage.event({ seq: 3, type: 'user_transcript', text: 'Is there a pool?' })
  assert.equal(stage.element('said').textContent, 'Is there a pool?')
})

test('出錯時麥克風短暫變色後恢復，錯誤文字不出現在字幕', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'state', state: 'error', error: 'pipeline_error' })
  assert.equal(view(stage), 'error')
  assert.equal(stage.element('reply').textContent, '')
  await stage.elapse(1600)
  assert.equal(view(stage), 'idle')
})

test('說完後看板收進圖示，讓出圖示與句子框的位置', async () => {
  const stage = stageHarness()
  await stage.connect()
  stage.event({ seq: 1, type: 'assistant_board', turn_id: 'a', board: { title: '餐廳', items: [{ title: '西餐廳', body: '' }] } })
  assert.equal(stage.element('board').hidden, false)
  stage.event({ seq: 2, type: 'speaking_end', turn_id: 'a' })
  assert.equal(stage.element('board').hidden, true)
  assert.equal(stage.element('boardReopen').hidden, false)
  stage.element('boardReopen').dispatch('click')
  assert.equal(stage.element('stage').dataset.board, 'open')
})

test('文字輸入平常收在鍵盤圖示裡，關閉設定時連圖示都不出現', async () => {
  const off = stageHarness()
  await off.connect()
  assert.notEqual(off.element('stage').dataset.composer, 'open')
  const on = stageHarness({ composerEnabled: true })
  await on.connect()
  assert.equal(on.element('composerToggle').hidden, false)
  on.element('composerToggle').dispatch('click')
  assert.equal(on.element('stage').dataset.composer, 'open')
})

test('舞台畫面沒有說明文字：看得到的只有問句、字幕、看板與語言名稱', () => {
  const html = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
  const shown = html.slice(html.indexOf('<main'), html.indexOf('</main>'))
    .replace(/<(span|div) class="sr-only"[\s\S]*?<\/\1>/g, '').replace(/<button[^>]*data-locale[\s\S]*?<\/button>/g, '')
    .replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]+>/g, '').trim()
  assert.equal(shown, '')
  assert.doesNotMatch(html.slice(html.indexOf('<main')), /\stitle="/)
})

test('字幕依標點分行，每行都放得下，太長時才在字中間斷開', () => {
  assert.deepEqual(captionLines('池長二十五公尺，池邊有水上酒吧。歡迎您來！'), ['池長二十五公尺，池邊有水上酒吧。', '歡迎您來！'])
  for (const text of ['字'.repeat(100), 'The hotel has an infinity pool, and there is a bar by the water.', '中英 mixed 文字，'.repeat(9)]) {
    const lines = captionLines(text)
    assert.ok(lines.length > 1 && lines.every(line => textColumns(line) <= CAPTION_COLUMNS), text)
    assert.equal(lines.join('').replace(/\s/g, ''), text.replace(/\s/g, ''))
  }
  assert.deepEqual(captionLines('泳池的介紹可以從它的基本結構和常見的型別來看。'), ['泳池的介紹可以從它的基本', '結構和常見的型別來看。'])
  assert.deepEqual(captionLines('  '), [])
})

test('字幕保留兩行：正在說的一行與前一行，新片段立刻取代還沒播完的', () => {
  const shown = [], timers = []
  const line = createCaption(lines => shown.push(lines.join('/')), {
    setTimer: fn => timers.push(fn), clearTimer: id => { if (id) timers[id - 1] = () => {} }
  })
  line.play('第一句。第二句。')
  timers.at(-1)()
  line.play('第三句。第四句。')
  const pending = timers.length - 1
  line.play('新的一段')
  timers[pending]()
  line.play('  ')
  line.clear()
  assert.deepEqual(shown, ['第一句。', '第一句。/第二句。', '第二句。/第三句。', '第四句。/新的一段', ''])
})

test('圖示清單都在字型或自製圖示裡，問句與顏色會跳脫', () => {
  const font = JSON.parse(readFileSync(new URL('../node_modules/bootstrap-icons/font/bootstrap-icons.json', import.meta.url), 'utf8'))
  const own = readFileSync(new URL('../src/stage/stageIcons.css', import.meta.url), 'utf8')
  for (const icon of ASK_ICONS) assert.ok(icon in font || own.includes(`.bi-${icon}`), icon)
  assert.equal(new Set(ASK_ICONS).size, ASK_ICONS.length)
  for (const color of ASK_COLORS) assert.match(color, /^#[0-9a-f]{6}$/)
  assert.doesNotMatch(askPictures([{ icon: '"><x', color: '"><y', question: '"><z' }]), /<[xyz]/)
  assert.match(followUpBoxes(['有兒童池嗎？']), /--length:6/)
  assert.deepEqual(activeAskItems({ ask_set: 3, ask_sets: [] }), [])
})
