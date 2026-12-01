// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive } from 'vue'
import { all, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'

const HINT = '未設定場域身分，網頁搜尋可能搜到其他場域的資料'

async function editor(profileExtra = {}) {
  const { h } = await import('vue')
  const { useRuntimeSettings } = await import('../src/composables/useRuntimeSettings.js')
  const Editor = await loadComponent(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), {
    './KnowledgeSettings.vue': { default: { setup: () => () => h('div') } },
    '../composables/useRuntimeSettings': { useRuntimeSettings }
  })
  const profile = reactive({ id: 'main', name: '接待員', engine: 'musetalk', avatar_id: '',
    llm: {}, assistant_profile: { system_prompt: '', forbidden_self_names: [] }, reply_rules: {},
    tts: { type: 'edgetts' }, rag: {}, ...profileExtra })
  return { profile, view: mount(Editor, { modelValue: profile, initialSection: 'identity' }) }
}

test('舊設定檔沒有場域身分時顯示未設定提示', async t => {
  const { view } = await editor()
  t.after(view.unmount)
  await settle()
  assert.match(textContent(view.root), new RegExp(HINT))
})

test('填寫場域身分後提示消失，欄位寫回設定檔且不動網頁搜尋網域', async t => {
  const { profile, view } = await editor({ web_search: { enabled: true, allowed_domains: ['gov.tw'] } })
  t.after(view.unmount)
  const find = label => all(view.root, n => n.type === 'label' && textContent(n).startsWith(label))[0]
  all(find('場域名稱'), n => n.type === 'input')[0].props.onInput({ target: { value: '示範展館' } })
  all(find('場域簡述'), n => n.type === 'textarea')[0].props.onInput({ target: { value: '公開的展覽場館' } })
  all(find('官方網域'), n => n.type === 'textarea')[0].props.onInput({ target: { value: 'example.com\nexample.org' } })
  await settle()
  assert.deepEqual(profile.venue_identity,
    { name: '示範展館', description: '公開的展覽場館', official_domains: ['example.com', 'example.org'] })
  assert.deepEqual(profile.web_search.allowed_domains, ['gov.tw'])
  assert.doesNotMatch(textContent(view.root), new RegExp(HINT))
})
