// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { h, reactive } from 'vue'
import { all, button, loadComponent, mount, settle } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const Editor = await loadComponent(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), {
  './KnowledgeSettings.vue': { default: { setup: () => () => h('div') } },
  '../composables/useRuntimeSettings': { useRuntimeSettings }
})
const endpoints = [
  { name: 'local', provider: 'llamacpp', models: [{ name: 'saved-gguf' }] },
  { name: 'ollama', provider: 'ollama', models: [] },
  { name: 'claude', provider: 'claude', cloud: true, credential_source: 'missing', models: [] }
]
const reply = data => ({ ok: true, json: async () => ({ code: 0, data }) })
function editor(t, endpoint, model, fetch) {
  const savedFetch = globalThis.fetch
  globalThis.fetch = fetch
  const profile = reactive({ id: 'main', name: '接待員', avatar_id: '',
    llm: { endpoint, model }, assistant_profile: { system_prompt: '', forbidden_self_names: [] },
    reply_rules: {}, tts: { type: 'edgetts' }, rag: {} })
  const view = mount(Editor, { modelValue: profile, endpoints, initialSection: 'model' })
  t.after(() => { view.unmount(); globalThis.fetch = savedFetch })
  return { profile, root: view.root }
}
const models = root => all(root, n => n.type === 'select' && n.props.id === 'role-model')[0]
  .options.map(option => option.props.value)

test('切換端點時以下拉顯示本機模型並忽略上一個端點的晚到結果', async t => {
  let previousResult
  const catalogs = []
  const { profile, root } = editor(t, 'local', 'saved-gguf', async url => {
    catalogs.push(url)
    if (url.endsWith('=local')) return new Promise(resolve => { previousResult = resolve })
    return reply({ endpoints: [{
      name: 'ollama', models: [{ name: 'local-llm:latest' }, { name: 'local-llm:latest' }]
    }] })
  })
  await settle()
  assert.deepEqual(models(root), ['', 'saved-gguf'])
  const endpointSelect = all(root, n => n.type === 'select' && n.props.value === 'local')[0]
  endpointSelect.props.onChange({ target: { value: 'ollama' } })
  await settle()
  previousResult(reply({ endpoints: [{ name: 'local', models: [{ name: 'late-gguf' }] }] }))
  await settle()
  assert.deepEqual(catalogs, ['/api/llm/models?endpoint=local', '/api/llm/models?endpoint=ollama'])
  assert.equal(profile.llm.model, '')
  assert.deepEqual(models(root), ['', 'local-llm:latest'])
})

test('新金鑰可先查雲端模型再從下拉選擇，仍可切換手動模式', async t => {
  const calls = []
  const { root } = editor(t, 'claude', '', async (url, options) => {
    calls.push([url, options.method, JSON.parse(options.body)])
    return reply({ models: [{ name: 'claude-fixture' }] })
  })
  await settle()
  assert.equal(calls.length, 0)
  const input = all(root, n => n.type === 'input' && n.props.type === 'password')[0]
  input.value = 'temporary-key'
  input.listeners.input({ target: input })
  await settle()
  button(root, '查詢此金鑰的模型').props.onClick()
  await settle()
  assert.deepEqual(calls, [['/api/llm/endpoints/claude/models', 'POST', { api_key: 'temporary-key' }]])
  assert.deepEqual(models(root), ['', 'claude-fixture'])
  button(root, '手動輸入模型 ID').props.onClick()
  await settle()
  assert.equal(all(root, n => n.type === 'input' && n.props.id === 'role-model').length, 1)
})
