// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle, stubGlobals } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { assignWeights } from '../src/settings/avatar.js'

const AvatarTab = await loadComponent(new URL('../src/components/settings/SettingsAvatarTab.vue', import.meta.url), {
  '../../composables/useRuntimeSettings': { useRuntimeSettings },
  '../../composables/useRoles.js': { useRoles: () => ({ roleLibrary: { value: null } }) },
  './SettingsRecycleBin.vue': { default: { setup: () => () => h('div') } }
})
const items = [{ id: '', label: '原始' }, { id: 'anime', label: '動漫' }]

test('選擇 MuseTalk 權重後套用，連線中則告知稍後生效', async t => {
  const { runtime, selectedWeights } = useRuntimeSettings()
  runtime.avatar.type = 'musetalk'
  runtime.model_ready = true
  assignWeights({ selected: '', items })
  const sent = [], notes = []
  let reply = { code: 0, data: { selected: 'anime', items } }
  const restore = stubGlobals({ fetch: async (url, options) => { sent.push([url, options.body]); return { ok: true, json: async () => reply } } })
  const noop = () => {}
  const view = mount(AvatarTab, { page: 'weights', requestDeleteAvatar: noop, handleRestoreAvatar: noop,
    requestPermanentlyDeleteAvatar: noop, onNotification: message => notes.push(message) })
  t.after(() => { view.unmount(); restore(); assignWeights(null) })
  await settle()
  assert.equal(all(view.root, n => n.props?.name === 'musetalk-weights').length, 2)
  assert.equal(button(view.root, '套用權重').props.disabled, true)

  selectedWeights.value = 'anime'
  await settle()
  await button(view.root, '套用權重').props.onClick()
  await settle()
  assert.deepEqual(sent, [['/api/avatar/weights', '{"weights":"anime"}']])
  assert.equal(runtime.musetalk_weights.selected, 'anime')

  reply = { code: 0, pending: true, data: { selected: 'anime', items } }
  selectedWeights.value = ''
  await settle()
  await button(view.root, '套用權重').props.onClick()
  assert.equal(runtime.musetalk_weights.selected, 'anime')
  assert.match(notes.at(-1), /斷線後套用/)

  assignWeights({ selected: 'removed', items })
  await settle()
  assert.match(textContent(view.root), /已不存在/)
  assert.equal(button(view.root, '套用權重').props.disabled, true)
})

test('新增與刪除 MuseTalk 權重，未套用的選擇保留', async t => {
  const { runtime, selectedWeights, uploadMuseTalkWeights, deleteMuseTalkWeights } = useRuntimeSettings()
  assignWeights({ selected: '', items })
  selectedWeights.value = 'anime'
  const sent = []
  let reply = [...items, { id: 'real', label: 'real' }]
  const restore = stubGlobals({ fetch: async (url, options) => { sent.push([url, options]); return { ok: true, json: async () => ({ code: 0, data: { selected: '', items: reply } }) } } })
  t.after(() => { restore(); assignWeights(null) })

  await uploadMuseTalkWeights({ name: 'real', description: '', config: new Blob(['{}']), unet: new Blob(['x']) })
  assert.equal(sent[0][0], '/api/avatar/weights/upload')
  assert.deepEqual([...sent[0][1].body.keys()], ['name', 'description', 'config', 'unet'])
  assert.equal(selectedWeights.value, 'anime')

  reply = [items[0]]
  await deleteMuseTalkWeights('anime')
  assert.deepEqual([sent[1][0], sent[1][1].method], ['/api/avatar/weights/anime', 'DELETE'])
  assert.equal(selectedWeights.value, '')
  assert.equal(runtime.musetalk_weights.items.length, 1)
})

test('權重回收桶呼叫復原與永久刪除', async t => {
  const { restoreMuseTalkWeights, purgeMuseTalkWeights } = useRuntimeSettings()
  const sent = []
  const restore = stubGlobals({ fetch: async (url, options) => { sent.push([options.method, url]); return { ok: true, json: async () => ({ code: 0, data: { selected: '', items } }) } } })
  t.after(() => { restore(); assignWeights(null) })
  await restoreMuseTalkWeights('anime-0123456789ab')
  await purgeMuseTalkWeights('anime-0123456789ab')
  assert.deepEqual(sent, [['POST', '/api/avatar/weights/deleted/anime-0123456789ab/restore'],
    ['DELETE', '/api/avatar/weights/deleted/anime-0123456789ab']])
})

test('PyTorch 不安全時不提供權重上傳表單', async t => {
  const noop = () => {}
  assignWeights({ selected: '', items })
  const view = mount(AvatarTab, { page: 'weights', requestDeleteAvatar: noop, handleRestoreAvatar: noop,
    requestPermanentlyDeleteAvatar: noop, onNotification: noop })
  t.after(() => { view.unmount(); assignWeights(null) })
  await settle()
  assert.equal(all(view.root, n => n.props?.name === 'weights-unet').length, 0)
  assert.match(textContent(view.root), /已停用網頁上傳/)

  assignWeights({ selected: '', items, can_upload: true })
  await settle()
  assert.equal(all(view.root, n => n.props?.class === 'weights-add').length, 1)
  assert.doesNotMatch(textContent(view.root), /已停用網頁上傳/)
})
