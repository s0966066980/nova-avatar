// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import test from 'node:test'
import assert from 'node:assert/strict'
import { loadComponent, mount, all, button, settle, textContent, stubGlobals } from './helpers/componentHarness.js'
import { runtime } from '../src/settings/shared.js'

const panel = await loadComponent(new URL('../src/components/settings/TrainingWorkbench.vue', import.meta.url))

async function fixture(t, jobs = []) {
  const requests = []
  const avatars = [{ type: 'musetalk', id: 'angela' }, { type: 'feathertalk', id: 'angela_v1' }]
  const restore = stubGlobals({ fetch: async (url, init = {}) => {
    const ok = data => ({ ok: true, json: async () => data })
    if (url.startsWith('/api/llm/models')) {
      return ok({ code: 0, data: { endpoints: [{ name: 'local', models: ['gemma'] }] } })
    }
    if (init.method === 'POST') {
      requests.push({ url, data: JSON.parse(init.body) })
      return ok({ id: 'new' })
    }
    return ok({ avatars, jobs, gpu: {}, maintenance: false })
  } })
  const view = mount(panel, { active: true })
  t.after(() => { view.unmount(); restore() })
  await settle()
  return { root: view.root, requests }
}

test('使用現有 MuseTalk 人物建立標準訓練工作，送出分頁自己的模型與語音設定', async t => {
  const { root, requests } = await fixture(t)
  const options = all(root, n => n.type === 'option').map(textContent)
  assert.ok(options.includes('angela'))
  assert.ok(!options.includes('angela_v1'))
  const form = all(root, n => n.type === 'form')[0]
  await form.props.onSubmit({ preventDefault() {} })
  await settle()
  const { url, data } = requests[0]
  assert.equal(url, '/api/training')
  assert.equal(data.avatar_id, 'angela')
  assert.equal(data.tts, 'googletts')
  assert.equal(data.seconds, 180)
  assert.equal(data.epochs, 60)
  assert.equal(data.batch_size, 8)
  assert.equal(data.endpoint_id, 'local')
  assert.equal(data.model_id, 'gemma')
})

test('重新開啟佇列時能從已保存的檢查點續訓，並隨時並排檢視比較片', async t => {
  const job = {
    id: 'jobA', status: 'interrupted', stage: 'train', epoch: 10,
    files: ['preview-10.mp4', 'train.mp4', 'feather.mp4'], history: [[5, .4], [10, .2]],
    options: { name: 'Angela', avatar_id: 'angela', epochs: 60, seconds: 180 }
  }
  const { root, requests } = await fixture(t, [job])
  button(root, '訓練佇列').props.onClick()
  await settle()
  assert.match(textContent(root), /已中斷/)
  await button(root, '繼續').props.onClick()
  await settle()
  assert.deepEqual(requests, [{ url: '/api/training/jobA', data: { action: 'resume' } }])
  button(root, '品質比較').props.onClick()
  await settle()
  assert.ok(button(root, '同步播放'))
  assert.deepEqual(all(root, n => n.type === 'video').map(v => v.props.src),
    ['/api/training/jobA/train.mp4', '/api/training/jobA/feather.mp4'])
})

test('分階段修改沿用既有工作設定，在新工作生成修訂內容', async t => {
  const { root, requests } = await fixture(t, [{
    id: 'draft', status: 'review', stage: 'audio', files: ['script.txt'],
    options: { name: 'sample', avatar_id: 'angela', staged: true, script: '第一版' }
  }])
  button(root, '訓練佇列').props.onClick()
  await settle()
  button(root, '修改後重新建立').props.onClick()
  await settle()
  all(root, n => n.type === 'textarea')[0].props['onUpdate:modelValue']('新講稿')
  await settle()
  await all(root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
  await settle()
  assert.equal(requests[0].url, '/api/training/draft')
  assert.equal(requests[0].data.action, 'revise')
  assert.equal(requests[0].data.options.script, '新講稿')
  assert.equal(requests[0].data.options.staged, true)
})

test('可選擇臉部偵測器，未下載的選項停用並說明原因', async t => {
  runtime.face_detectors = [
    { id: 's3fd', label: 'S3FD', description: '真人臉（預設）', available: true, reason: '' },
    { id: 'anime', label: '動漫臉偵測器', description: '動漫風格的臉', available: true, reason: '' }
  ]
  t.after(() => { runtime.face_detectors = [] })
  const { root, requests } = await fixture(t)
  const submit = async () => {
    await all(root, n => n.type === 'form')[0].props.onSubmit({ preventDefault() {} })
    await settle()
  }
  await submit()
  button(root, '建立訓練').props.onClick()
  const select = all(root, n => n.type === 'select' && /動漫風格的臉/.test(textContent(n)))[0]
  select.props['onUpdate:modelValue']('anime')
  await settle()
  await submit()
  assert.deepEqual(requests.map(r => r.data.face_detector), ['s3fd', 'anime'])
  runtime.face_detectors[1].available = false
  runtime.face_detectors[1].reason = '尚未下載模型'
  await settle()
  assert.match(textContent(root), /動漫臉偵測器：尚未下載模型/)
  assert.equal(all(root, n => n.type === 'option' && textContent(n) === '動漫風格的臉')[0].props.disabled, true)
})
