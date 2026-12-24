// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import { importCharacter } from '../src/settings/avatar.js'

const imports = []
const AvatarTab = await loadComponent(new URL('../src/components/settings/SettingsAvatarTab.vue', import.meta.url), {
  '../../composables/useRuntimeSettings': {
    useRuntimeSettings: () => ({
      ...useRuntimeSettings(),
      loadRuntimeSettings: async () => {},
      importCharacter: async options => { imports.push(options); return { avatar_id: 'new' } }
    })
  },
  '../../composables/useI18n': { useI18n: () => ({ t: key => key }) },
  '../../composables/useRoles.js': { useRoles: () => ({ roleLibrary: { value: null } }) },
  './SettingsRecycleBin.vue': { default: { setup: () => () => h('div') } }
})
const detectors = available => [
  { id: 's3fd', label: 'S3FD', description: '真人臉', available: true, reason: '' },
  { id: 'anime', label: '動漫臉偵測器', description: '動漫臉', available, reason: available ? '' : '尚未下載模型' }
]
const noop = () => {}
const radios = view => all(view.root, n => n.props?.name === 'face-detector')

test('製作人物素材時選擇臉部偵測器，建立後回到預設', async t => {
  const { runtime } = useRuntimeSettings()
  runtime.face_detectors = detectors(true)
  const view = mount(AvatarTab, { page: 'make', requestDeleteAvatar: noop, handleRestoreAvatar: noop, requestPermanentlyDeleteAvatar: noop })
  t.after(() => { view.unmount(); runtime.face_detectors = [] })
  await settle()
  const create = async () => {
    all(view.root, n => n.props?.type === 'file' && n.props?.accept?.includes('video'))[0]
      .props.onChange({ target: { files: [{ name: 'a.mp4' }] } })
    await settle()
    await button(view.root, '開始建立').props.onClick()
    await settle()
  }
  radios(view)[1].props['onUpdate:modelValue']('anime')
  await create()
  await create()
  assert.deepEqual(imports.map(item => item.faceDetector), ['anime', 's3fd'])
})

test('尚未下載模型時停用動漫臉偵測器並說明原因', async t => {
  const { runtime } = useRuntimeSettings()
  runtime.face_detectors = detectors(false)
  const view = mount(AvatarTab, { page: 'make', requestDeleteAvatar: noop, handleRestoreAvatar: noop, requestPermanentlyDeleteAvatar: noop })
  t.after(() => { view.unmount(); runtime.face_detectors = [] })
  await settle()
  assert.deepEqual(radios(view).map(n => !!n.props.disabled), [false, true])
  assert.match(textContent(view.root), /尚未下載模型/)
})

test('匯入請求帶上偵測器，影片仍是最後一個欄位', async t => {
  const oldFetch = globalThis.fetch
  t.after(() => { globalThis.fetch = oldFetch })
  let body
  globalThis.fetch = async (url, options) => {
    if (options?.body) body = options.body
    return { ok: true, json: async () => ({ code: 0, data: { id: 'job', status: 'done', avatar_id: 'new' } }) }
  }
  await importCharacter({ file: new Blob(['x']), engine: 'musetalk', faceDetector: 'anime' })
  assert.equal(body.get('face_detector'), 'anime')
  assert.equal([...body.keys()].at(-1), 'video')
})
