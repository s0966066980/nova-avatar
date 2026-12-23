// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { assignWeights } from '../src/settings/avatar.js'

const AvatarTab = await loadComponent(new URL('../src/components/settings/SettingsAvatarTab.vue', import.meta.url), {
  '../../composables/useRuntimeSettings': { useRuntimeSettings },
  '../../composables/useI18n': { useI18n: () => ({ t: key => key }) },
  '../../composables/useRoles.js': { useRoles: () => ({ roleLibrary: { value: null } }) },
  './SettingsRecycleBin.vue': { default: { setup: () => () => h('div') } }
})
const items = [{ id: '', label: '原始' }, { id: 'anime', label: '動漫' }]

test('選擇 MuseTalk 權重後套用，連線中則告知稍後生效', async t => {
  const oldFetch = globalThis.fetch
  const { runtime, selectedWeights } = useRuntimeSettings()
  runtime.avatar.type = 'musetalk'
  runtime.model_ready = true
  assignWeights({ selected: '', items })
  const sent = [], notes = []
  let reply = { code: 0, data: { selected: 'anime', items } }
  globalThis.fetch = async (url, options) => { sent.push([url, options.body]); return { ok: true, json: async () => reply } }
  const noop = () => {}
  const view = mount(AvatarTab, { page: 'weights', requestDeleteAvatar: noop, handleRestoreAvatar: noop,
    requestPermanentlyDeleteAvatar: noop, onNotification: message => notes.push(message) })
  t.after(() => { view.unmount(); globalThis.fetch = oldFetch; assignWeights(null) })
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
