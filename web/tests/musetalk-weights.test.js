// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { all, button, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'
import { applyPendingSettings, pendingSettings } from '../src/composables/settings/settingsApi.js'
import { applyAvatarSnapshot } from '../src/composables/settings/useAvatarSettings.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const MusetalkWeightsPanel = await loadComponent(
  new URL('../src/components/settings/MusetalkWeightsPanel.vue', import.meta.url),
  {
    '../../composables/useRuntimeSettings': { useRuntimeSettings }
  }
)

const sampleItems = [
  { id: '', label: '原始權重', description: '官方 MuseTalk v1.5 UNet', trt_engine_ready: true },
  { id: 'anime_v1', label: '動漫權重', description: '二次元角色微調權重', trt_engine_ready: false },
  { id: 'studio_v2', label: '棚拍權重', description: '高解析棚拍微調', trt_engine_ready: true }
]

const resetState = (weights = { active: '', items: sampleItems, archived: [] }) => {
  applyPendingSettings({ items: [], error: '' })
  applyAvatarSnapshot({
    avatar: {
      type: 'musetalk',
      avatar_id: 'default_avatar',
      face_detectors: [],
      musetalk_weights: weights
    },
    video: { max_height: 0, height_options: [720, 0] },
    avatar_quality: {},
    engines: [{ id: 'musetalk', available: true }],
    characters: []
  })
}

test('MusetalkWeightsPanel 顯示狀態徽章、TRT/PyTorch 標示並支援切換與 202 待套用', async (t) => {
  resetState()
  const { selectedWeightsId, musetalkWeights } = useRuntimeSettings()
  const sent = []
  const notes = []
  let nextStatus = 200
  let nextReply = {
    code: 0,
    msg: 'ok',
    data: { active: 'anime_v1', items: sampleItems, archived: [] }
  }

  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    sent.push({ url, method: options.method || 'GET', body: options.body })
    return {
      ok: true,
      status: nextStatus,
      json: async () => nextReply
    }
  }

  const view = mount(MusetalkWeightsPanel, {
    active: true,
    onNotification: (note) => notes.push(note),
    onRequestConfirm: () => {}
  })
  t.after(() => {
    view.unmount()
    globalThis.fetch = originalFetch
    resetState({ active: '', items: [], archived: [] })
  })
  await settle()

  const radios = all(view.root, (node) => node.props?.name === 'musetalk-weights')
  assert.equal(radios.length, 3)
  assert.match(textContent(view.root), /使用中/)
  assert.match(textContent(view.root), /TRT 引擎已就緒/)
  assert.match(textContent(view.root), /PyTorch 推論/)
  assert.equal(button(view.root, '套用權重').props.disabled, true)

  // Immediate switch (HTTP 200)
  selectedWeightsId.value = 'anime_v1'
  await settle()
  await button(view.root, '套用權重').props.onClick()
  await settle()

  assert.deepEqual(sent[0], {
    url: '/api/avatar/musetalk/weights',
    method: 'POST',
    body: JSON.stringify({ weights: 'anime_v1' })
  })
  assert.equal(musetalkWeights.active, 'anime_v1')
  assert.equal(notes.at(-1).type, 'success')

  // Deferred switch while connected (HTTP 202)
  nextStatus = 202
  nextReply = {
    code: 0,
    pending: true,
    msg: '設定已儲存，待控制台與舞台皆斷線後套用',
    pending_settings: { items: ['MuseTalk 權重'], error: '' },
    data: { active: 'anime_v1', items: sampleItems, archived: [] }
  }
  selectedWeightsId.value = 'studio_v2'
  await settle()
  await button(view.root, '套用權重').props.onClick()
  await settle()

  assert.equal(musetalkWeights.active, 'anime_v1')
  assert.deepEqual(pendingSettings.items, ['MuseTalk 權重'])
  assert.match(textContent(view.root), /待套用/)
  assert.equal(notes.at(-1).type, 'info')
  assert.match(notes.at(-1).message, /斷線後套用/)

  // Delete buttons disabled for original "", active "anime_v1", and pending "studio_v2"
  const deleteButtons = all(view.root, (node) => (
    node.type === 'button' && String(node.props?.['aria-label'] || '').startsWith('刪除權重 ')
  ))
  assert.deepEqual(deleteButtons.map((btn) => Boolean(btn.props.disabled)), [true, true, true])
})

test('上傳新權重保留未套用選擇，刪除權重會透過確認對話框呼叫 DELETE', async (t) => {
  resetState()
  const { selectedWeightsId, musetalkWeights, uploadMusetalkWeights, deleteMusetalkWeights } = useRuntimeSettings()
  selectedWeightsId.value = 'anime_v1'
  const sent = []
  let replyItems = [...sampleItems, { id: 'real_v3', label: 'real_v3', description: 'demo', trt_engine_ready: false }]

  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    sent.push({ url, method: options.method || 'GET', body: options.body })
    return {
      ok: true,
      status: 200,
      json: async () => ({
        code: 0,
        msg: 'ok',
        data: { active: '', items: replyItems, archived: [] }
      })
    }
  }
  t.after(() => {
    globalThis.fetch = originalFetch
    resetState({ active: '', items: [], archived: [] })
  })

  await uploadMusetalkWeights({
    name: 'real_v3',
    description: 'demo',
    config: new Blob(['{}']),
    unet: new Blob(['weights'])
  })
  assert.equal(sent[0].url, '/api/avatar/musetalk/weights/upload')
  assert.equal(sent[0].method, 'POST')
  assert.deepEqual([...sent[0].body.keys()], ['name', 'description', 'config', 'unet'])
  assert.equal(selectedWeightsId.value, 'anime_v1')

  // Verify panel upload form & delete confirmation trigger
  const confirms = []
  const view = mount(MusetalkWeightsPanel, {
    active: true,
    onNotification: () => {},
    onRequestConfirm: (payload) => confirms.push(payload)
  })
  t.after(() => view.unmount())
  await settle()

  const deleteAnimeBtn = all(view.root, (node) => node.type === 'button' && node.props?.['aria-label'] === '刪除權重 動漫權重')[0]
  assert.equal(Boolean(deleteAnimeBtn.props.disabled), false)
  deleteAnimeBtn.props.onClick({ stopPropagation() {}, preventDefault() {} })
  assert.equal(confirms[0].kind, 'delete-weights')

  replyItems = sampleItems.filter((item) => item.id !== 'anime_v1')
  await confirms[0].onConfirm()
  await settle()

  assert.equal(sent[1].url, '/api/avatar/musetalk/weights/anime_v1')
  assert.equal(sent[1].method, 'DELETE')
  assert.equal(selectedWeightsId.value, '')
  assert.equal(musetalkWeights.items.some((item) => item.id === 'anime_v1'), false)

  // Direct helper check
  await deleteMusetalkWeights('studio_v2')
  assert.equal(sent[2].url, '/api/avatar/musetalk/weights/studio_v2')
  assert.equal(sent[2].method, 'DELETE')
})

test('權重回收桶支援復原與永久刪除（透過確認對話框）', async (t) => {
  resetState({
    active: '',
    items: sampleItems,
    archived: [{ archive_name: 'anime_v1-deadbeef1234', id: 'anime_v1' }]
  })
  const sent = []
  const confirms = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    sent.push([options.method || 'GET', url])
    return {
      ok: true,
      status: 200,
      json: async () => ({
        code: 0,
        msg: 'ok',
        data: { active: '', items: sampleItems, archived: [] }
      })
    }
  }

  const view = mount(MusetalkWeightsPanel, {
    active: true,
    onNotification: () => {},
    onRequestConfirm: (payload) => confirms.push(payload)
  })
  t.after(() => {
    view.unmount()
    globalThis.fetch = originalFetch
    resetState({ active: '', items: [], archived: [] })
  })
  await settle()

  const details = all(view.root, (node) => node.type === 'details')[0]
  assert.ok(details, 'expected collapsible <details> recycle bin')
  assert.match(textContent(details), /權重回收桶/)

  await button(details, '復原').props.onClick()
  await settle()
  assert.deepEqual(sent[0], ['POST', '/api/avatar/musetalk/weights/deleted/anime_v1-deadbeef1234/restore'])

  // Re-populate archived item to test permanent delete confirm flow
  resetState({
    active: '',
    items: sampleItems,
    archived: [{ archive_name: 'anime_v1-deadbeef1234', id: 'anime_v1' }]
  })
  await settle()
  button(all(view.root, (node) => node.type === 'details')[0], '永久刪除').props.onClick()
  assert.equal(confirms[0].kind, 'purge-weights')
  await confirms[0].onConfirm()
  await settle()
  assert.deepEqual(sent[1], ['DELETE', '/api/avatar/musetalk/weights/deleted/anime_v1-deadbeef1234'])
})

test('重新載入設定後會從 musetalk_weights.pending 還原待套用徽章與刪除鎖定', async (t) => {
  applyPendingSettings({ items: ['MuseTalk 權重'], error: '' })
  applyAvatarSnapshot({
    avatar: {
      type: 'musetalk',
      avatar_id: 'default_avatar',
      face_detectors: [],
      musetalk_weights: {
        active: '',
        pending: 'studio_v2',
        items: sampleItems,
        archived: []
      }
    },
    video: { max_height: 0, height_options: [720, 0] },
    avatar_quality: {},
    engines: [{ id: 'musetalk', available: true }],
    characters: []
  })

  const { pendingWeightsId } = useRuntimeSettings()
  const view = mount(MusetalkWeightsPanel, {
    active: true,
    onNotification: () => {},
    onRequestConfirm: () => {}
  })
  t.after(() => {
    view.unmount()
    resetState({ active: '', items: [], archived: [] })
  })
  await settle()

  assert.equal(pendingWeightsId.value, 'studio_v2')
  assert.match(textContent(view.root), /待套用/)

  const deleteButtons = all(view.root, (node) => (
    node.type === 'button' && String(node.props?.['aria-label'] || '').startsWith('刪除權重 ')
  ))
  // original "", custom "anime_v1" (enabled), pending "studio_v2" (disabled)
  assert.deepEqual(deleteButtons.map((btn) => Boolean(btn.props.disabled)), [true, false, true])

  // Clearing pending settings resets pendingWeightsId
  applyPendingSettings({ items: [], error: '' })
  applyAvatarSnapshot({
    avatar: {
      type: 'musetalk',
      avatar_id: 'default_avatar',
      face_detectors: [],
      musetalk_weights: { active: 'studio_v2', pending: '', items: sampleItems, archived: [] }
    },
    video: { max_height: 0, height_options: [720, 0] },
    avatar_quality: {},
    engines: [{ id: 'musetalk', available: true }],
    characters: []
  })
  await settle()
  assert.equal(pendingWeightsId.value, '')
})
