// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { normalizeKnowledgeSelection, toggleDataset, selectionError } from '../src/knowledgeScope.js'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'

const dataset = 'ds-venue-guide', documentId = 'doc-reception'
const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
const response = data => ({ ok: true, json: async () => ({ code: 0, data }) })

test('移除知識庫後保持指定文本模式，空選擇不會變成全庫檢索', () => {
  const main = { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] }
  const specialist = normalizeKnowledgeSelection(main)
  specialist.document_ids.push('doc-other')
  assert.deepEqual(main.document_ids, [documentId])
  const next = toggleDataset(main, dataset, false)
  assert.equal(next.document_scope, 'selected')
  assert.deepEqual(next.document_ids, [])
  const reselected = toggleDataset(next, dataset, true)
  assert.match(selectionError(reselected), /至少一份文本/)
})

test('知識庫元件顯示嵌入模型與文件狀態，測試使用當前角色與草稿，舊測試不能覆蓋新範圍', async t => {
  const previousFetch = globalThis.fetch
  let resolveTest
  const requests = []
  globalThis.fetch = async (url, options) => {
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
    }
    if (url === '/api/knowledge/datasets') {
      return response({
        status: 'ready',
        datasets: [{
          id: dataset, name: '場域服務知識', document_count: 1, chunk_count: 3,
          embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
        }]
      })
    }
    if (url.includes(`/api/knowledge/datasets/${encodeURIComponent(dataset)}/documents?`)) {
      return response({
        dataset_id: dataset,
        documents: [{ id: documentId, dataset_id: dataset, name: '接待流程.txt', status: 'ready', chunk_count: 3, size_bytes: 120, error: '' }],
        total: 1, page: 1, page_size: 50, has_more: false
      })
    }
    if (url === '/api/knowledge/test') {
      requests.push(JSON.parse(options.body))
      return new Promise(resolve => { resolveTest = resolve })
    }
    throw Error(`Unexpected endpoint: ${url}`)
  }
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()
  const rendered = textContent(view.root)
  assert.ok(rendered.includes('bge-m3'))
  assert.ok(rendered.includes('接待流程.txt'))
  assert.ok(rendered.includes('解析完成'))
  const input = all(view.root, n => n.type === 'textarea')[0]
  input.props['onUpdate:modelValue']('服務時間？')
  await settle()
  const action = button(view.root, '測試目前草稿')
  assert.equal(action.props.disabled, false)
  const pending = action.props.onClick()
  await settle()
  assert.deepEqual(requests[0], {
    profile_id: 'main', question: '服務時間？',
    selection: { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] }
  })
  view.props.modelValue = { ...view.props.modelValue, document_ids: ['doc-other'] }
  await settle()
  resolveTest(response({ status: 'ok', sources: [{ document_name: '舊文件', content: '不應顯示的舊結果' }] }))
  await pending; await settle()
  assert.ok(!textContent(view.root).includes('不應顯示的舊結果'))
})

test('嵌入服務不可用時顯示清楚錯誤並停用測試按鈕', async t => {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async url => {
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: false, embedding_model: 'bge-m3', embedding_dim: 1024, error: '無法連線至嵌入服務 127.0.0.1:11437' })
    }
    throw Error(`Unexpected endpoint: ${url}`)
  }
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'all', document_ids: [] }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()
  assert.match(textContent(view.root), /無法連線至嵌入服務 127\.0\.0\.1:11437/)
  assert.equal(button(view.root, '測試目前草稿').props.disabled, true)
})

test('精簡後僅負責數位人知識範圍選取，不提供重複建立、上傳與刪除表單，並可跳轉知識庫工作台', async t => {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async url => {
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
    }
    if (url === '/api/knowledge/datasets') {
      return response({
        status: 'ready',
        datasets: [{
          id: dataset, name: '場域服務知識', document_count: 1, chunk_count: 3,
          embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
        }]
      })
    }
    if (url.includes(`/api/knowledge/datasets/${encodeURIComponent(dataset)}/documents?`)) {
      return response({
        dataset_id: dataset,
        documents: [{ id: documentId, dataset_id: dataset, name: '接待流程.txt', status: 'ready', chunk_count: 3, size_bytes: 120, error: '' }],
        total: 1, page: 1, page_size: 50, has_more: false
      })
    }
    throw Error(`Unexpected endpoint: ${url}`)
  }
  let workbenchOpened = 0
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] },
    onOpenWorkbench: () => { workbenchOpened++ }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  assert.equal(all(view.root, n => n.type === 'input' && n.props.type === 'text').length, 0, '不應保留新增知識庫輸入框')
  assert.equal(all(view.root, n => n.type === 'input' && n.props.type === 'file').length, 0, '不應保留檔案上傳欄位')
  assert.ok(!button(view.root, '建立知識庫'), '建立知識庫已移至知識庫工作台')
  assert.equal(all(view.root, n => n.type === 'button' && (n.props['aria-label'] || '').startsWith('刪除')).length, 0, '刪除操作已移至知識庫工作台')

  const jumpBtn = button(view.root, '前往知識庫工作台管理內容與模型')
  assert.ok(jumpBtn, '應提供前往知識庫工作台的快捷入口')
  jumpBtn.props.onClick()
  assert.equal(workbenchOpened, 1)
})

test('知識庫嵌入模型不符時顯示待重建警示並可跳轉至工作台', async t => {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async url => {
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
    }
    if (url === '/api/knowledge/datasets') {
      return response({
        status: 'ready',
        datasets: [{
          id: dataset, name: '舊模型知識庫', document_count: 2, chunk_count: 5,
          embedding_model: 'old-embed-v1', embedding_dim: 768, needs_reindex: true
        }]
      })
    }
    if (url.includes('/documents?')) {
      return response({ dataset_id: dataset, documents: [], total: 0, page: 1, page_size: 50, has_more: false })
    }
    throw Error(`Unexpected endpoint: ${url}`)
  }
  let workbenchOpened = 0
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'all', document_ids: [] },
    onOpenWorkbench: () => { workbenchOpened++ }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  assert.match(textContent(view.root), /old-embed-v1/)
  assert.match(textContent(view.root), /需重建索引/)
  const jumpReindex = button(view.root, '前往工作台重建')
  assert.ok(jumpReindex, '待重建警示應附帶跳轉工作台按鈕')
  jumpReindex.props.onClick()
  assert.equal(workbenchOpened, 1)
})

test('範圍檢索試測顯示命中片段與相似度分數', async t => {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
    }
    if (url === '/api/knowledge/datasets') {
      return response({
        status: 'ready',
        datasets: [{
          id: dataset, name: '場域服務知識', document_count: 1, chunk_count: 3,
          embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
        }]
      })
    }
    if (url.includes('/documents?')) {
      return response({
        dataset_id: dataset,
        documents: [{ id: documentId, dataset_id: dataset, name: '接待流程.txt', status: 'ready', chunk_count: 3, size_bytes: 120, error: '' }],
        total: 1, page: 1, page_size: 50, has_more: false
      })
    }
    if (url === '/api/knowledge/test' && options.method === 'POST') {
      return response({
        status: 'ok',
        sources: [{ document_name: '接待流程.txt', document_id: documentId, dataset_id: dataset, content: '每日 09:00 至 18:00 開放。', score: 0.874 }]
      })
    }
    throw Error(`Unexpected endpoint: ${url}`)
  }
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'all', document_ids: [] }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const input = all(view.root, n => n.type === 'textarea')[0]
  input.props['onUpdate:modelValue']('開放時間？')
  await settle()
  await button(view.root, '測試目前草稿').props.onClick()
  await settle()

  const text = textContent(view.root)
  assert.match(text, /接待流程\.txt/)
  assert.match(text, /每日 09:00 至 18:00 開放/)
  assert.match(text, /0\.874|87\.4%/)
})
