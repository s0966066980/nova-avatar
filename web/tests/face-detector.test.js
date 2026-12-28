// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import { all, button, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'
import { applyAvatarSnapshot, useAvatarSettings } from '../src/composables/settings/useAvatarSettings.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const imports = []
const AvatarSettingsTab = await loadComponent(
  new URL('../src/components/settings/AvatarSettingsTab.vue', import.meta.url),
  {
    '../../composables/useI18n': { useI18n: () => ({ t: (key) => key }) },
    '../../composables/useRuntimeSettings': {
      useRuntimeSettings: () => ({
        ...useRuntimeSettings(),
        loadRuntimeSettings: async () => {},
        importCharacter: async (options) => {
          imports.push(options)
          return { avatar_id: 'anime_char' }
        }
      })
    },
    './MusetalkWeightsPanel.vue': { default: { setup: () => () => h('div') } }
  }
)

const detectors = (available) => [
  { id: 's3fd', label: 'S3FD', description: '真人臉偵測器', available: true, reason: '' },
  {
    id: 'anime',
    label: '動漫臉偵測器',
    description: '動漫 / 2D 角色臉部偵測',
    available,
    reason: available ? '' : '尚未下載模型'
  }
]

const resetSnapshot = (faceDetectors = []) => {
  applyAvatarSnapshot({
    avatar: {
      type: 'musetalk',
      avatar_id: 'default_avatar',
      face_detectors: faceDetectors,
      musetalk_weights: { active: '', items: [], archived: [] }
    },
    video: { max_height: 0, height_options: [720, 0] },
    avatar_quality: {},
    engines: [{ id: 'musetalk', available: true }],
    characters: []
  })
}

const detectorRadios = (view) => all(view.root, (node) => node.props?.name === 'face-detector')

test('applyAvatarSnapshot 會載入臉部偵測器清單並預設選擇 s3fd', () => {
  const { faceDetectors, selectedFaceDetector } = useAvatarSettings()
  resetSnapshot(detectors(true))
  assert.equal(faceDetectors.value.length, 2)
  assert.equal(selectedFaceDetector.value, 's3fd')
})

test('匯入影片時會送出 face_detector 欄位且保留 video 為最後欄位', async (t) => {
  const originalFetch = globalThis.fetch
  const captured = []
  globalThis.fetch = async (url, options = {}) => {
    captured.push({ url, body: options.body })
    return {
      ok: true,
      status: 200,
      json: async () => ({ code: 0, data: { id: 'job-1', status: 'done', avatar_id: 'new_char' } })
    }
  }
  t.after(() => { globalThis.fetch = originalFetch })

  const { importCharacter } = useAvatarSettings()
  await importCharacter({ file: new Blob(['v']), engine: 'musetalk', faceDetector: 'anime' })

  assert.equal(captured[0].url, '/api/avatars/import')
  assert.equal(captured[0].body.get('face_detector'), 'anime')
  assert.equal([...captured[0].body.keys()].at(-1), 'video')
})

test('AvatarSettingsTab 可選擇臉部偵測器，建立後回到預設 s3fd', async (t) => {
  imports.length = 0
  resetSnapshot(detectors(true))
  const view = mount(AvatarSettingsTab, { active: true, isConnected: false })
  t.after(() => {
    view.unmount()
    resetSnapshot([])
  })
  await settle()

  const create = async () => {
    const fileInput = all(view.root, (node) => node.props?.type === 'file' && node.props?.accept?.includes('video'))[0]
    fileInput.props.onChange({ target: { files: [{ name: 'clip.mp4' }] } })
    await settle()
    await button(view.root, '開始建立').props.onClick()
    await settle()
  }

  detectorRadios(view)[1].props['onUpdate:modelValue']('anime')
  await create()
  await create()
  assert.deepEqual(imports.map((item) => item.faceDetector), ['anime', 's3fd'])
})

test('尚未下載模型時停用動漫臉偵測器並顯示原因', async (t) => {
  resetSnapshot(detectors(false))
  const view = mount(AvatarSettingsTab, { active: true, isConnected: false })
  t.after(() => {
    view.unmount()
    resetSnapshot([])
  })
  await settle()

  assert.deepEqual(detectorRadios(view).map((node) => Boolean(node.props.disabled)), [false, true])
  assert.match(textContent(view.root), /尚未下載模型/)
})
