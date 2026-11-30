// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { normalizeRagSelection, toggleDataset, selectionError } from '../src/ragScope.js'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'

const dataset = 'ds-venue-guide', documentId = 'doc-reception'
const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
const response = data => ({ ok: true, json: async () => ({ code: 0, data }) })

test('移除知識庫後保持指定文本模式，空選擇不會變成全庫檢索', () => {
  const main = { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] }
  const specialist = normalizeRagSelection(main)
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

test('可建立與刪除知識庫，刪除已選知識庫時同步清除選取狀態', async t => {
  const previousFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url, body: options.body })
    if (url === '/api/knowledge/status') {
      return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
    }
    if (url === '/api/knowledge/datasets' && method === 'GET') {
      return response({
        status: 'ready',
        datasets: [{
          id: dataset, name: '場域服務知識', document_count: 1, chunk_count: 2,
          embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
        }]
      })
    }
    if (url === '/api/knowledge/datasets' && method === 'POST') {
      const payload = JSON.parse(options.body)
      return response({
        id: 'ds-new', name: payload.name, document_count: 0, chunk_count: 0,
        embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
      })
    }
    if (url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}` && method === 'DELETE') {
      return response({ deleted: true })
    }
    if (url.includes('/documents?')) {
      return response({ dataset_id: dataset, documents: [], total: 0, page: 1, page_size: 50, has_more: false })
    }
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }
  const updates = []
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] },
    'onUpdate:modelValue': next => { updates.push(next); view.props.modelValue = next }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const nameInput = all(view.root, n => n.type === 'input' && n.props.type === 'text')[0]
  assert.ok(nameInput, '應有建立知識庫名稱輸入框')
  nameInput.props['onUpdate:modelValue']('展場導覽')
  await settle()
  await button(view.root, '建立知識庫').props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/datasets' && JSON.parse(c.body).name === '展場導覽'))
  assert.ok(textContent(view.root).includes('展場導覽'))

  const deleteBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除知識庫 場域服務知識')[0]
  assert.ok(deleteBtn, '應有刪除知識庫按鈕')
  await deleteBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'DELETE' && c.url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}`))
  assert.ok(!textContent(view.root).includes('場域服務知識'))
  assert.deepEqual(updates.at(-1).dataset_ids, [])
  assert.deepEqual(updates.at(-1).document_ids, [])
})

test('知識庫嵌入模型不符時顯示警示，點擊重建索引後更新狀態', async t => {
  const previousFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url })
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
    if (url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}/reindex` && method === 'POST') {
      return response({
        dataset: {
          id: dataset, name: '舊模型知識庫', document_count: 2, chunk_count: 6,
          embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
        },
        indexed_documents: 2, failed_documents: 0, chunk_count: 6
      })
    }
    if (url.includes('/documents?')) {
      return response({ dataset_id: dataset, documents: [], total: 0, page: 1, page_size: 50, has_more: false })
    }
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'all', document_ids: [] }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  assert.match(textContent(view.root), /old-embed-v1/)
  assert.match(textContent(view.root), /嵌入模型與目前設定不符|需重建索引/)
  const reindexBtn = button(view.root, '重建索引')
  assert.ok(reindexBtn, '應顯示重建索引按鈕')
  await reindexBtn.props.onClick()
  await settle()

  assert.ok(calls.some(c => c.method === 'POST' && c.url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}/reindex`))
  assert.ok(!button(view.root, '重建索引'), '重建完成後不再顯示重建索引按鈕')
  assert.match(textContent(view.root), /bge-m3/)
})

test('可上傳文件並顯示掃描版 PDF 無文字提示，也可刪除文件並同步移除選取', async t => {
  const previousFetch = globalThis.fetch
  const calls = []
  let uploadedFileName = ''
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url })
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
    if (url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}/documents` && method === 'POST') {
      assert.ok(options.body instanceof FormData, '上傳應使用 FormData')
      uploadedFileName = options.body.get('file')?.name || ''
      return response({
        id: 'doc-pdf', dataset_id: dataset, name: uploadedFileName,
        status: 'empty', chunk_count: 0, size_bytes: 512, error: 'PDF 無可抽取文字層'
      })
    }
    if (url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}/documents/${encodeURIComponent(documentId)}` && method === 'DELETE') {
      return response({ deleted: true })
    }
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }
  const updates = []
  const view = mount(Component, {
    profileId: 'main', profileName: '接待員',
    modelValue: { enabled: true, dataset_ids: [dataset], document_scope: 'selected', document_ids: [documentId] },
    'onUpdate:modelValue': next => { updates.push(next); view.props.modelValue = next }
  })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const fileInput = all(view.root, n => n.type === 'input' && n.props.type === 'file')[0]
  assert.ok(fileInput, '應有文件上傳欄位')
  assert.equal(fileInput.props.accept, '.txt,.md,.pdf,.docx')
  const fakeFile = new File(['%PDF-1.4'], 'scanned.pdf', { type: 'application/pdf' })
  await fileInput.props.onChange({ target: { files: [fakeFile], value: 'scanned.pdf' } })
  await settle()

  assert.equal(uploadedFileName, 'scanned.pdf')
  assert.match(textContent(view.root), /scanned\.pdf/)
  assert.match(textContent(view.root), /無可抽取文字/)
  assert.match(textContent(view.root), /PDF 無可抽取文字層/)

  const deleteDocBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除文件 接待流程.txt')[0]
  assert.ok(deleteDocBtn, '應有刪除文件按鈕')
  await deleteDocBtn.props.onClick()
  await settle()

  assert.ok(calls.some(c => c.method === 'DELETE' && c.url === `/api/knowledge/datasets/${encodeURIComponent(dataset)}/documents/${encodeURIComponent(documentId)}`))
  assert.ok(!textContent(view.root).includes('接待流程.txt'))
  assert.deepEqual(updates.at(-1).document_ids, [])
})
