// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle, stubGlobals } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

// What the server's engine catalog says about each engine's voice; the console reads it instead of engine names.
const ENGINES = [
  { id: 'edgetts', voice_source: 'edge_voice' },
  { id: 'googletts', voice_source: 'google_voice' }
]
function useEngineCatalog(t) {
  const { speech } = useRuntimeSettings()
  const previous = speech.tts.engines
  speech.tts.engines = ENGINES.map(item => ({ ...item, label: item.id }))
  t.after(() => { speech.tts.engines = previous })
}

const openedSections = []
const Editor = { default: {
  props: ['modelValue'],
  setup(props, { expose }) {
    expose({ openSection: section => openedSections.push(section) })
    return () => h('input', { id: 'profile-name', value: props.modelValue.name, onInput: e => {
      props.modelValue.name = e.target.value
      // The real editor replaces edited sections this way, leaving nested proxies.
      props.modelValue.web_search = { ...props.modelValue.web_search, enabled: true }
    } })
  }
} }
const Component = await loadComponent(new URL('../src/components/AvatarProfiles.vue', import.meta.url), { './AvatarProfileEditor.vue': Editor })

const composition = { revision: 2, enabled: true, main: { profile_id: 'main', revision: 1 },
  members: [{ profile_id: 'weather', revision: 1, enabled: true }], transitions: { revision: 1, default: {}, overrides: [] } }

test('切換設定檔保留各自草稿，複製互不影響，只送設定檔清單與設定檔版本', async t => {
  const makeProfile = (id, name) => ({ id, name, avatar_id: 'shared_visual', engine: 'musetalk',
    llm: { endpoint: 'local', model: 'local-model' },
    web_search: { enabled: false, allowed_domains: ['example.com'] },
    tts: { type: 'edgetts' }, rag: { enabled: false, dataset_ids: [], document_scope: 'all', document_ids: [] } })
  let library = { version: 2, revision: 1, profiles_revision: 1,
    profiles: [makeProfile('main','接待員'), makeProfile('weather','氣象員')], composition: structuredClone(composition) }
  let activeRevision = 1
  const requests = []
  const runtime = () => ({ enabled: false, phase: 'disabled', profiles_applied: true, active_revision: activeRevision })
  const restore = stubGlobals({ fetch: async (url, options = {}) => {
    const result = data => ({ ok: true, json: async () => data })
    if (url === '/api/profiles') {
      if (options.method === 'PUT') {
        const body = JSON.parse(options.body); requests.push(body)
        assert.deepEqual(Object.keys(body).sort(), ['expected_profiles_revision', 'profiles'], '組合不隨設定檔儲存')
        assert.equal(body.expected_profiles_revision, library.profiles_revision)
        library = { ...library, profiles: body.profiles, revision: library.revision + 1, profiles_revision: library.profiles_revision + 1 }
      }
      return result({ code: 0, library: structuredClone(library), runtime: runtime(), media: [] })
    }
    if (url === '/api/profiles/apply') { requests.push('apply'); activeRevision = library.revision; return result({ code: 0, runtime: runtime() }) }
    if (url === '/api/llm/models') return result({ code: 0, data: { endpoints: [{ name: 'local', provider: 'llamacpp', base_url: 'http://127.0.0.1:8080/v1', models: [] }] } })
    if (url === '/api/llm/rules') return result({ code: 0, data: { defaults: {} } })
    throw Error(`Unexpected endpoint: ${url}`)
  } })
  const view = mount(Component, {})
  t.after(() => { view.unmount(); restore() })
  await settle()
  assert.ok(!button(view.root, '僅儲存草稿'), '只保留一個儲存按鈕')
  assert.doesNotMatch(textContent(view.root), /設定檔版本|生效版本/)
  const input = () => all(view.root, n => n.props.id === 'profile-name')[0]
  input().props.onInput({ target: { value: '更新的接待員' } })
  await settle()
  button(view.root, '氣象員').props.onClick()
  await settle()
  assert.equal(input().props.value, '氣象員')
  button(view.root, '更新的接待員').props.onClick()
  await settle()
  assert.equal(input().props.value, '更新的接待員')
  button(view.root, '複製所選設定檔').props.onClick()
  await settle()
  input().props.onInput({ target: { value: '第三位數位人' } })
  await settle()
  assert.match(textContent(button(view.root, '接待員')), /主數位人/)
  assert.match(textContent(button(view.root, '氣象員')), /專門 #1/)
  assert.match(textContent(button(view.root, '第三位數位人')), /未加入組合/)
  assert.ok(!button(view.root, '角色組合、交接與轉場'), '交接設定移到「角色組合與交接」分頁')
  button(view.root, '氣象員').props.onClick()
  await settle()
  assert.equal(button(view.root, '刪除所選設定檔').props.disabled, true, '組合中的設定檔不能直接刪除')
  all(view.root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.equal(library.profiles.length, 3)
  assert.equal(library.profiles[0].name, '更新的接待員')
  assert.equal(library.profiles[2].name, '第三位數位人')
  assert.deepEqual(library.composition, composition)
  assert.equal(requests[0].expected_profiles_revision, 1)
  assert.equal(requests[1], 'apply')
  assert.equal(activeRevision, 2)
  assert.ok(textContent(view.root).includes('下一場對話採用'))
})

test('數位人設定檔只選擇伺服器設定的 LLM 端點，不能填寫服務網址，且不暴露 Google 金鑰欄位', () => {
  const editor = readFileSync(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), 'utf8')
  assert.match(editor, /:value="profile\.llm\.endpoint"/)
  assert.doesNotMatch(editor, /v-model="profile\.llm\.(base_url|provider)"/)
  assert.match(editor, /profile-tts-speaking-rate/)
  assert.doesNotMatch(editor, /api[_-]?key|service[_-]?account/i)
})

test('Google Cloud TTS 設定檔未選聲線時阻擋儲存並提示，不送出儲存或套用', async t => {
  useEngineCatalog(t)
  const makeProfile = (id, name, tts) => ({ id, name, avatar_id: 'shared_visual', engine: 'musetalk',
    llm: { endpoint: 'local', model: 'local-model' }, tts,
    rag: { enabled: false, dataset_ids: [], document_scope: 'all', document_ids: [] } })
  const library = { version: 2, revision: 1, profiles_revision: 1, composition,
    profiles: [makeProfile('main', '接待員', { type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' }),
      makeProfile('weather', '氣象員', { type: 'googletts', ref_file: '' })] }
  const requests = []
  const restore = stubGlobals({ fetch: async (url, options = {}) => {
    const result = data => ({ ok: true, json: async () => data })
    if (url === '/api/profiles' && options.method === 'GET') return result({ code: 0, library: structuredClone(library), runtime: { profiles_applied: true, active_revision: 1 }, media: [] })
    if (url === '/api/llm/models' || url === '/api/llm/rules') return result({ code: 0, data: {} })
    requests.push(url)
    return result({ code: 0, library, runtime: {} })
  } })
  const view = mount(Component, {})
  t.after(() => { view.unmount(); restore() })
  await settle()
  all(view.root, n => n.props.id === 'profile-name')[0].props.onInput({ target: { value: '新接待員' } })
  await settle()
  all(view.root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.deepEqual(requests, [])
  assert.match(textContent(view.root), /「氣象員」請選擇 Google Cloud TTS 聲線/)
  assert.equal(all(view.root, n => n.props.id === 'profile-name')[0].props.value, '氣象員', '切到需要修正的設定檔')
  assert.equal(openedSections.at(-1), 'voice')
})

test('主角色使用本機模型時，套用仍需確認雲端專門角色與設定版本', async t => {
  const makeProfile = (id, name, endpoint) => ({
    id, name, avatar_id: 'shared_visual', engine: 'musetalk', llm: { endpoint, model: 'fixture-model' },
    tts: { type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' },
    rag: { enabled: false, dataset_ids: [], document_scope: 'all', document_ids: [] }
  })
  const library = { version: 2, revision: 4, profiles_revision: 1, composition,
    profiles: [makeProfile('main', '接待員', 'local'), makeProfile('weather', '氣象員', 'google-gemini')] }
  const confirmations = [], applied = []
  let consent = false
  const restore = stubGlobals({ window: { confirm: message => { confirmations.push(message); return consent } },
    fetch: async (url, options = {}) => {
    const result = data => ({ ok: true, json: async () => data })
    if (url === '/api/profiles') return result({
      code: 0, library: structuredClone(library), runtime: { profiles_applied: true, active_revision: 1 },
      cloud_roles: [{ name: '氣象員', endpoint: 'google-gemini' }]
    })
    if (url === '/api/profiles/apply') {
      applied.push(options.body ? JSON.parse(options.body) : null)
      return result({ code: 0, runtime: { profiles_applied: true, active_revision: 4 } })
    }
    return result({ code: 0, data: {} })
  } })
  const view = mount(Component, {})
  t.after(() => { view.unmount(); restore() })
  await settle()
  all(view.root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.match(confirmations[0], /氣象員.*google-gemini/)
  assert.deepEqual(applied, [])
  consent = true
  all(view.root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.deepEqual(applied, [{ expected_revision: 4, confirm_cloud: true }])
})

test('新增設定檔：內容空白，人物素材、模型與聲音沿用主數位人，可直接儲存', async t => {
  const main = { id: 'main', name: '接待員', avatar_id: 'shared_visual', engine: 'musetalk',
    assistant_profile: { assistant_name: '小諾', system_prompt: '主數位人的提示' },
    llm: { endpoint: 'local', model: 'local-model', max_tokens: 128 }, tts: { type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' },
    rag: { enabled: true, dataset_ids: ['kb'], document_scope: 'all', document_ids: [] },
    reply_rules: { revision: 3, activation: '主規則', speech: '主規則', board: '主規則' } }
  const library = { version: 2, revision: 1, profiles_revision: 1, composition, profiles: [main] }
  const saved = []
  const restore = stubGlobals({ fetch: async (url, options = {}) => {
    const result = data => ({ ok: true, json: async () => data })
    if (options.method === 'PUT') { saved.push(...JSON.parse(options.body).profiles); library.profiles = JSON.parse(options.body).profiles }
    if (url === '/api/llm/rules') return result({ code: 0, data: { defaults: { activation: '預設一', speech: '預設二', board: '預設三' } } })
    return result({ code: 0, library: structuredClone(library), runtime: { profiles_applied: true, active_revision: 1 }, data: {} })
  } })
  const view = mount(Component, {})
  t.after(() => { view.unmount(); restore() })
  await settle()
  button(view.root, '新增設定檔').props.onClick()
  await settle()
  assert.equal(all(view.root, n => n.props.id === 'profile-name')[0].props.value, '新數位人')
  all(view.root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  const [kept, added] = saved
  assert.deepEqual(kept, main, '主數位人不變')
  assert.match(added.id, /^role_[0-9a-f]{12}$/)
  assert.deepEqual([added.avatar_id, added.engine, added.llm, added.tts], [main.avatar_id, main.engine, main.llm, main.tts])
  assert.equal(added.assistant_profile.system_prompt, '')
  assert.deepEqual(added.rag, { enabled: false, dataset_ids: [], document_scope: 'all', document_ids: [] })
  assert.deepEqual(added.reply_rules, { revision: 3, activation: '預設一', speech: '預設二', board: '預設三' })
})
