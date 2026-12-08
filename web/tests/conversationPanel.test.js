// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { all, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'

const Panel = await loadComponent(new URL('../src/components/ConversationPanel.vue', import.meta.url))

for (const enabled of [true, false]) {
  test(`控制台記憶面板顯示${enabled ? '本場自動清場及返回時間' : '自動清場已停用'}`, async t => {
    const previousFetch = globalThis.fetch
    const session = { sessionid: 7, role: 'console', locale: 'zh-TW', history_max_messages: 20,
      voice_zh_tw: '', voice_en_us: '', profiles: [], idle_reset_seconds: enabled ? 15 : 0,
      full_reset_seconds: enabled ? 60 : 0, memory: { retained_messages: 2, max_messages: 20, evicted_messages: 0 } }
    globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0,
      data: { sessions: [session], defaults: session, voices: {}, model_context: {} } }) })
    const view = mount(Panel, { sessionId: 7 })
    t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
    await settle()
    const text = textContent(view.root)
    if (enabled) {
      assert.match(text, /15 秒清字幕與看板/)
      assert.match(text, /60 秒.*清空.*返回主數位人/)
      assert.doesNotMatch(text, /舞台閒置|控制台對話維持手動清空/)
    } else {
      assert.match(text, /停用自動清場/)
    }
  })
}

test('控制台語系摘要不會被正在檢視的舞台場次取代，並隨重新整理更新', async t => {
  const previousFetch = globalThis.fetch, previousInterval = globalThis.setInterval
  let refresh, locale = 'en-US'
  globalThis.setInterval = callback => { refresh = callback; return 0 }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {
    sessions: [{ sessionid: 7, locale, history_max_messages: 20, memory: {} },
      { sessionid: 9, role: 'stage', locale: 'zh-TW', history_max_messages: 20, memory: {} }],
    defaults: {}, voices: {}, model_context: {}
  } }) })
  const summaries = []
  const view = mount(Panel, { sessionId: 7, onSessionSummary: value => summaries.push(value) })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch; globalThis.setInterval = previousInterval })
  await settle()
  assert.deepEqual(summaries.at(-1), { sessionId: 7, locale: 'en-US' })
  all(view.root, node => node.type === 'select')[0].props['onUpdate:modelValue']('9')
  await settle()
  assert.deepEqual(summaries.at(-1), { sessionId: 7, locale: 'en-US' })
  locale = 'zh-TW'
  await refresh()
  await settle()
  assert.deepEqual(summaries.at(-1), { sessionId: 7, locale: 'zh-TW' })
  view.props.sessionId = 11
  await settle()
  assert.equal(summaries.at(-1), null, '重連等待新場次時不沿用舊語系')
})

test('ConversationPanel 正確顯示 Google Cloud TTS 雙語聲線（含階級、剩餘額度與停用狀態）', async t => {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    if (url === '/api/conversations' && (!options.method || options.method === 'GET')) {
      return {
        ok: true,
        json: async () => ({
          code: 0,
          data: {
            sessions: [],
            defaults: {
              locale: 'zh-TW',
              history_max_messages: 20,
              voice_zh_tw: 'cmn-TW-Wavenet-A',
              voice_en_us: 'en-US-Neural2-F',
            },
            voices: {
              'zh-TW': [
                { id: 'cmn-TW-Wavenet-A', name: 'cmn-TW-Wavenet-A', gender: 'female', tier: 'wavenet', remaining_pct: 90, blocked: false },
                { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', tier: 'standard', remaining_pct: 2.5, blocked: true },
              ],
              'en-US': [
                { id: 'en-US-Neural2-F', name: 'en-US-Neural2-F', gender: 'female', tier: 'neural2', remaining_pct: 75, blocked: false },
              ],
            },
            model_context: {},
          },
        }),
      }
    }
    return { ok: false, status: 429, json: async () => ({ code: -1, msg: 'google_tts_quota_exceeded' }) }
  }
  const view = mount(Panel, { sessionId: 0 })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const selects = all(view.root, node => node.type === 'select')
  const zhOptions = all(selects[2], node => node.type === 'option')
  assert.match(textContent(zhOptions[0]), /cmn-TW-Wavenet-A.*wavenet.*90\.0%/)
  assert.equal(Boolean(zhOptions[0].props.disabled), false)
  assert.match(textContent(zhOptions[1]), /cmn-TW-Standard-A.*standard.*2\.5%.*已停用/)
  assert.equal(Boolean(zhOptions[1].props.disabled), true)

  const enOptions = all(selects[3], node => node.type === 'option')
  assert.match(textContent(enOptions[0]), /en-US-Neural2-F.*neural2.*75\.0%/)

  selects[1].props['onUpdate:modelValue']('en-US')
  await settle()
  await all(view.root, node => node.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.match(textContent(view.root), /Google Cloud TTS 免費額度/)
})

test('交接後，對話聲線選單跟隨目前角色的引擎', async t => {
  const previousFetch = globalThis.fetch, previousInterval = globalThis.setInterval
  const edge = { 'zh-TW': [{ id: 'zh-TW-HsiaoChenNeural', label: '曉臻' }], 'en-US': [] }
  const google = { 'zh-TW': [{ id: 'cmn-TW-Standard-A', label: '台灣華語' }], 'en-US': [] }
  let refresh, specialist = false
  globalThis.setInterval = callback => { refresh = callback; return 0 }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {
    sessions: [{
      sessionid: 7, role: 'console', locale: 'zh-TW', history_max_messages: 20, memory: {},
      active_profile_id: specialist ? 'specialist' : 'main',
      tts_engine: specialist ? 'googletts' : 'edgetts',
      voice_zh_tw: specialist ? 'cmn-TW-Standard-A' : 'zh-TW-HsiaoChenNeural',
    }],
    defaults: {}, voices: edge, voice_catalogs: { edgetts: edge, googletts: google },
  } }) })
  const view = mount(Panel, { sessionId: 7 })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch; globalThis.setInterval = previousInterval })
  await settle()

  const voicePicker = () => all(view.root, node => node.type === 'select')[2]
  assert.match(textContent(voicePicker()), /曉臻/)
  specialist = true
  await refresh()
  await settle()

  assert.match(textContent(voicePicker()), /台灣華語/)
  assert.doesNotMatch(textContent(voicePicker()), /曉臻/)
})
