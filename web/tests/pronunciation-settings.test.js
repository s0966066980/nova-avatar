// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { loadComponent, mount, all, button, textContent, settle, stubGlobals } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { useRoles } from '../src/composables/useRoles.js'
import { applySpeechSnapshot } from '../src/settings/speech.js'

const Card = await loadComponent(new URL('../src/components/settings/SettingsPronunciationCard.vue', import.meta.url))
const saved = [{ source: '主播', spoken: '主擘' }]
const tts = ref_file => ({ type: 'edgetts', ref_file })

function setup(t, reply) {
  const sent = []
  const restore = stubGlobals({ fetch: async (url, options) => {
    sent.push([url, options.method, JSON.parse(options.body)])
    return { ok: true, json: async () => ({ code: 0, data: reply }) }
  } })
  applySpeechSnapshot({ tts: { pronunciations: saved } })
  useRoles().roleLibrary.value = {
    composition: { main: { profile_id: 'main' } },
    profiles: [{ id: 'other', name: '天氣', tts: tts('zh-TW-HsiaoYuNeural') }, { id: 'main', name: '主角', tts: tts('zh-TW-YunJheNeural') }]
  }
  t.after(() => { restore(); applySpeechSnapshot({ tts: { pronunciations: [] } }); useRoles().roleLibrary.value = null })
  return sent
}

test('新增規則後可用主數位人的聲音試聽原文與替代寫法', async t => {
  const sent = setup(t, { audio: 'data:audio/wav;base64,AA' })
  const { pronunciationDraft, pronunciationDirty } = useRuntimeSettings()
  const view = mount(Card, {})
  t.after(() => view.unmount())
  await settle()
  assert.equal(pronunciationDirty.value, false)
  await button(view.root, '聽原文').props.onClick()
  await button(view.root, '聽替代').props.onClick()
  await settle()
  assert.deepEqual(sent.map(([url, , body]) => [url, body.word, body.tts.ref_file]), [
    ['/api/speech/preview', '主播', 'zh-TW-YunJheNeural'], ['/api/speech/preview', '主擘', 'zh-TW-YunJheNeural']])
  assert.equal(all(view.root, n => n.type === 'audio').length, 1)

  button(view.root, '新增發音替換').props.onClick()
  await settle()
  assert.equal(pronunciationDraft.value.length, 2)
  assert.match(textContent(view.root), /都要填寫/)
  pronunciationDraft.value[1] = { source: '重', spoken: '蟲' }
  await settle()
  assert.match(textContent(view.root), /單一中文字/)
  assert.doesNotMatch(textContent(view.root), /都要填寫/)
})

test('重複或相同的規則不能儲存，儲存送出修剪後的規則', async t => {
  const next = [...saved, { source: '連署', spoken: '連樹' }]
  const sent = setup(t, { pronunciations: next })
  const { pronunciationDraft, pronunciationDirty, pronunciationError, applyPronunciations } = useRuntimeSettings()
  pronunciationDraft.value.push({ source: ' 主播', spoken: '主簸' })
  assert.match(pronunciationError.value, /重複：主播/)
  pronunciationDraft.value[1] = { source: '連署', spoken: '連署' }
  assert.match(pronunciationError.value, /不能相同/)
  pronunciationDraft.value[1] = { source: ' 連署 ', spoken: '連樹' }
  assert.equal(pronunciationError.value, '')
  assert.equal(pronunciationDirty.value, true)
  await applyPronunciations()
  assert.deepEqual(sent, [['/api/speech/pronunciations', 'PUT', { pronunciations: next }]])
  assert.equal(pronunciationDirty.value, false)
})
