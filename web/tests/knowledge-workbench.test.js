// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'

const ok = data => ({ ok: true, status: 200, json: async () => ({ code: 0, data }) })
const err = (msg, status = 400) => ({ ok: false, status, json: async () => ({ code: -1, msg }) })

function baseStatus(overrides = {}) {
  return {
    configured: true,
    ready: true,
    engine: 'Haystack + Qdrant',
    dataset_count: 2,
    document_count: 3,
    chunk_count: 14,
    embedding_model: 'bge-m3',
    embedding_dim: 1024,
    embedding_pooling: 'cls',
    embedding_url: 'http://127.0.0.1:11437/v1',
    embedding_owned: true,
    embedding_pid: 43210,
    storage_path: '/var/lib/nova-avatar/knowledge/qdrant',
    error: '',
    ...overrides
  }
}

function baseDatasets() {
  return [
    {
      id: 'ds-venue',
      name: '場域導覽資料',
      document_count: 2,
      chunk_count: 9,
      embedding_model: 'bge-m3',
      embedding_dim: 1024,
      needs_reindex: false,
      created_at: '2026-11-30T10:00:00Z'
    },
    {
      id: 'ds-legacy',
      name: '舊版常見問題',
      document_count: 1,
      chunk_count: 5,
      embedding_model: 'old-embed-v1',
      embedding_dim: 768,
      needs_reindex: true,
      created_at: '2026-11-29T10:00:00Z'
    }
  ]
}

function baseModels(overrides = {}) {
  return {
    active_model_id: 'bge-m3-f16',
    embedding_url: 'http://127.0.0.1:11437/v1',
    embedding_owned: true,
    embedding_pid: 43210,
    ready: true,
    error: '',
    models: [
      {
        id: 'bge-m3-f16',
        name: 'BGE-M3 (F16)',
        filename: 'bge-m3-f16.gguf',
        dim: 1024,
        pooling: 'cls',
        context_size: 2048,
        languages: '多語（繁中／英文）',
        license: 'MIT',
        size_label: '1.1 GB',
        source: 'curated',
        downloaded: true,
        active: true,
        download_status: 'ready',
        downloaded_bytes: 1181116006,
        total_bytes: 1181116006,
        error: '',
        repo_id: 'BAAI/bge-m3'
      },
      {
        id: 'nomic-embed-v1.5',
        name: 'Nomic Embed Text v1.5',
        filename: 'nomic-embed-text-v1.5.Q8_0.gguf',
        dim: 768,
        pooling: 'mean',
        context_size: 2048,
        languages: '英文為主',
        license: 'Apache-2.0',
        size_label: '146 MB',
        source: 'curated',
        downloaded: false,
        active: false,
        download_status: 'idle',
        downloaded_bytes: 0,
        total_bytes: 153092096,
        error: '',
        repo_id: 'nomic-ai/nomic-embed-text-v1.5-GGUF'
      },
      {
        id: 'local-custom-embed',
        name: 'custom-embed.gguf',
        filename: 'custom-embed.gguf',
        dim: 768,
        pooling: 'mean',
        context_size: 2048,
        languages: '本機自訂',
        license: '自行確認',
        size_label: '320 MB',
        source: 'local',
        downloaded: true,
        active: false,
        download_status: 'ready',
        downloaded_bytes: 335544320,
        total_bytes: 335544320,
        error: '',
        repo_id: ''
      }
    ],
    ...overrides
  }
}

test('頂部引擎狀態橫幅顯示 Haystack + Qdrant、嵌入模型與 KPI，重新檢查可更新並發出 status-updated', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  let statusCalls = 0
  const statusUrls = []
  globalThis.fetch = async url => {
    if (url.startsWith('/api/knowledge/status')) {
      statusCalls++
      statusUrls.push(url)
      return ok(baseStatus({ chunk_count: statusCalls === 1 ? 14 : 20 }))
    }
    if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets: baseDatasets() })
    if (url.includes('/documents?')) return ok({ dataset_id: 'ds-venue', documents: [], total: 0, page: 1, page_size: 100, has_more: false })
    if (url === '/api/knowledge/models') return ok(baseModels())
    throw Error(`Unexpected endpoint: ${url}`)
  }
  const updates = []
  const view = mount(Component, { onStatusUpdated: s => updates.push(s) })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const text = textContent(view.root)
  assert.match(text, /Haystack \+ Qdrant 本機儲存/)
  assert.match(text, /bge-m3/)
  assert.match(text, /1024/)
  assert.match(text, /\/var\/lib\/nova-avatar\/knowledge\/qdrant/)
  assert.match(text, /14/)
  assert.equal(updates.length >= 1, true)

  const checkBtn = button(view.root, '重新檢查')
  assert.ok(checkBtn, '應有重新檢查按鈕')
  await checkBtn.props.onClick()
  await settle()
  assert.equal(statusCalls, 2)
  assert.deepEqual(statusUrls, ['/api/knowledge/status?ensure=1', '/api/knowledge/status?ensure=1'])
  assert.match(textContent(view.root), /20/)
})

test('知識庫建立（含內聯驗證）、重新命名、刪除 409 提示與單庫重建索引', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  const calls = []
  let datasets = baseDatasets()
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url, body: options.body })
    if (url.startsWith('/api/knowledge/status')) return ok(baseStatus({ dataset_count: datasets.length }))
    if (url === '/api/knowledge/datasets' && method === 'GET') return ok({ status: 'ready', datasets })
    if (url === '/api/knowledge/datasets' && method === 'POST') {
      const { name } = JSON.parse(options.body)
      const created = { id: 'ds-new', name, document_count: 0, chunk_count: 0, embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false }
      datasets = [...datasets, created]
      return ok(created)
    }
    if (url === '/api/knowledge/datasets/ds-venue' && method === 'PATCH') {
      const { name } = JSON.parse(options.body)
      datasets = datasets.map(d => d.id === 'ds-venue' ? { ...d, name } : d)
      return ok(datasets.find(d => d.id === 'ds-venue'))
    }
    if (url === '/api/knowledge/datasets/ds-venue' && method === 'DELETE') {
      return err('此知識庫正被以下數位人設定使用，無法刪除：數位人 luna。請先解除選取後再試。', 409)
    }
    if (url === '/api/knowledge/datasets/ds-legacy/reindex' && method === 'POST') {
      const updated = { ...datasets.find(d => d.id === 'ds-legacy'), embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false }
      datasets = datasets.map(d => d.id === 'ds-legacy' ? updated : d)
      return ok({ dataset: updated, indexed_documents: 1, failed_documents: 0, chunk_count: 6 })
    }
    if (url.includes('/documents?')) return ok({ dataset_id: 'ds-venue', documents: [], total: 0, page: 1, page_size: 100, has_more: false })
    if (url === '/api/knowledge/models') return ok(baseModels())
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }
  let catalogUpdates = 0
  const view = mount(Component, { onCatalogUpdated: () => { catalogUpdates++ } })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const createForm = all(view.root, n => n.type === 'form' && n.props.id === 'kw-create-dataset-form')[0]
  assert.ok(createForm, '應有建立知識庫表單')
  await createForm.props.onSubmit({ preventDefault() {} })
  await settle()
  const nameInput = all(view.root, n => n.props.id === 'kw-new-dataset-name')[0]
  assert.equal(nameInput.props['aria-invalid'], true)
  assert.ok(nameInput.props['aria-describedby'])
  const alertBox = all(view.root, n => n.props.role === 'alert')[0]
  assert.ok(alertBox && alertBox.props.tabindex === '-1', '錯誤摘要應具 role=alert 與 tabindex=-1')

  nameInput.props['onUpdate:modelValue']('展場活動指南')
  await settle()
  await createForm.props.onSubmit({ preventDefault() {} })
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/datasets' && JSON.parse(c.body).name === '展場活動指南'))
  assert.match(textContent(view.root), /展場活動指南/)

  const renameBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '重新命名知識庫 場域導覽資料')[0]
  assert.ok(renameBtn, '應有重新命名知識庫按鈕')
  renameBtn.props.onClick()
  await settle()
  const renameInput = all(view.root, n => n.props.id === 'kw-rename-dataset-input')[0]
  assert.ok(renameInput)
  renameInput.props['onUpdate:modelValue']('展場最新導覽')
  await settle()
  await button(view.root, '儲存名稱').props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'PATCH' && c.url === '/api/knowledge/datasets/ds-venue' && JSON.parse(c.body).name === '展場最新導覽'))
  assert.match(textContent(view.root), /展場最新導覽/)

  const delInUseBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除知識庫 展場最新導覽')[0]
  await delInUseBtn.props.onClick()
  await settle()
  assert.match(textContent(view.root), /luna/)
  assert.match(textContent(view.root), /無法刪除/)

  const reindexBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '重建索引 舊版常見問題')[0]
  assert.ok(reindexBtn, '待更新知識庫應顯示單庫重建索引按鈕')
  await reindexBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/datasets/ds-legacy/reindex'))
  assert.equal(all(view.root, n => n.type === 'button' && n.props['aria-label'] === '重建索引 舊版常見問題').length, 0)
  assert.equal(catalogUpdates, 3)
})

test('文件上傳、新增筆記、線上編輯 .md、覆蓋上傳 .pdf、唯讀片段預覽、刪除與即時檢索試測', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  const calls = []
  let docs = [
    { id: 'doc-md', dataset_id: 'ds-venue', name: '接待規範.md', status: 'ready', chunk_count: 2, size_bytes: 240, error: '' },
    { id: 'doc-pdf', dataset_id: 'ds-venue', name: '樓層地圖.pdf', status: 'ready', chunk_count: 4, size_bytes: 20480, error: '' }
  ]
  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url, body: options.body })
    if (url.startsWith('/api/knowledge/status')) return ok(baseStatus())
    if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets: [baseDatasets()[0]] })
    if (url.includes('/api/knowledge/datasets/ds-venue/documents?')) {
      return ok({ dataset_id: 'ds-venue', documents: docs, total: docs.length, page: 1, page_size: 100, has_more: false })
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents' && method === 'POST') {
      assert.ok(options.body instanceof FormData)
      const file = options.body.get('file')
      const created = { id: 'doc-up', dataset_id: 'ds-venue', name: file.name, status: 'ready', chunk_count: 3, size_bytes: 512, error: '' }
      docs = [created, ...docs]
      return ok(created)
    }
    if (url === '/api/knowledge/datasets/ds-venue/notes' && method === 'POST') {
      const { name } = JSON.parse(options.body)
      const created = { id: 'doc-note', dataset_id: 'ds-venue', name, status: 'ready', chunk_count: 1, size_bytes: 64, error: '' }
      docs = [created, ...docs]
      return ok(created)
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents/doc-md/content' && method === 'GET') {
      return ok({ dataset_id: 'ds-venue', document_id: 'doc-md', name: '接待規範.md', content: '# 原始內容\n歡迎光臨', editable: true })
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents/doc-md' && method === 'PUT') {
      const payload = JSON.parse(options.body)
      const updated = { id: 'doc-md', dataset_id: 'ds-venue', name: payload.name || '接待規範.md', status: 'ready', chunk_count: 3, size_bytes: 300, error: '' }
      docs = docs.map(d => d.id === 'doc-md' ? updated : d)
      return ok(updated)
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents/doc-pdf' && method === 'PUT') {
      assert.ok(options.body instanceof FormData)
      const nextName = options.body.get('name') || options.body.get('file')?.name || '樓層地圖.pdf'
      const updated = { id: 'doc-pdf', dataset_id: 'ds-venue', name: nextName, status: 'ready', chunk_count: 5, size_bytes: 40960, error: '' }
      docs = docs.map(d => d.id === 'doc-pdf' ? updated : d)
      return ok(updated)
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents/doc-md/chunks' && method === 'GET') {
      return ok({
        dataset_id: 'ds-venue',
        document_id: 'doc-md',
        name: '接待規範.md',
        chunks: [
          { index: 0, content: '第一段：開放時間為 09:00 至 18:00。', char_count: 20 },
          { index: 1, content: '第二段：一樓服務台提供導覽手冊。', char_count: 17 }
        ]
      })
    }
    if (url === '/api/knowledge/datasets/ds-venue/documents/doc-note' && method === 'DELETE') {
      docs = docs.filter(d => d.id !== 'doc-note')
      return ok({ deleted: true })
    }
    if (url === '/api/knowledge/test' && method === 'POST') {
      const body = JSON.parse(options.body)
      assert.deepEqual(body, { question: '幾點開門？', dataset_ids: ['ds-venue'] })
      return ok({
        status: 'matched',
        sources: [{ document_name: '接待規範.md', document_id: 'doc-md', dataset_id: 'ds-venue', content: '開放時間為 09:00 至 18:00。', score: 0.912 }]
      })
    }
    if (url === '/api/knowledge/models') return ok(baseModels())
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }
  let catalogUpdates = 0
  const view = mount(Component, { onCatalogUpdated: () => { catalogUpdates++ } })
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const fileInput = all(view.root, n => n.props.id === 'kw-upload-input')[0]
  assert.ok(fileInput)
  assert.equal(fileInput.props.accept, '.txt,.md,.pdf,.docx')
  const uploadFile = new File(['hello'], '活動簡介.txt', { type: 'text/plain' })
  await fileInput.props.onChange({ target: { files: [uploadFile], value: '活動簡介.txt' } })
  await settle()
  assert.match(textContent(view.root), /活動簡介\.txt/)

  await button(view.root, '新增純文字／Markdown 筆記').props.onClick()
  await settle()
  all(view.root, n => n.props.id === 'kw-note-name')[0].props['onUpdate:modelValue']('票價說明.md')
  all(view.root, n => n.props.id === 'kw-note-content')[0].props['onUpdate:modelValue']('全票 200 元')
  await settle()
  await button(view.root, '儲存筆記').props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/datasets/ds-venue/notes'))
  assert.match(textContent(view.root), /票價說明\.md/)

  const editBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '編輯內容 接待規範.md')[0]
  assert.ok(editBtn)
  await editBtn.props.onClick()
  await settle()
  const noteTextarea = all(view.root, n => n.props.id === 'kw-note-content')[0]
  assert.equal(noteTextarea.value, '# 原始內容\n歡迎光臨')
  noteTextarea.props['onUpdate:modelValue']('# 更新內容\n每日 09:00 開放')
  await settle()
  await button(view.root, '儲存變更').props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'PUT' && c.url === '/api/knowledge/datasets/ds-venue/documents/doc-md'))

  const replaceBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '重新命名或覆蓋上傳 樓層地圖.pdf')[0]
  assert.ok(replaceBtn)
  replaceBtn.props.onClick()
  await settle()
  all(view.root, n => n.props.id === 'kw-replace-name')[0].props['onUpdate:modelValue']('樓層地圖-2026.pdf')
  const replaceFileInput = all(view.root, n => n.props.id === 'kw-replace-file')[0]
  const pdfFile = new File(['%PDF-1.7'], 'floor-2026.pdf', { type: 'application/pdf' })
  replaceFileInput.props.onChange({ target: { files: [pdfFile] } })
  await settle()
  await button(view.root, '確認更新').props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'PUT' && c.url === '/api/knowledge/datasets/ds-venue/documents/doc-pdf'))
  assert.match(textContent(view.root), /樓層地圖-2026\.pdf/)

  const chunksBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '預覽片段 接待規範.md')[0]
  assert.ok(chunksBtn)
  await chunksBtn.props.onClick()
  await settle()
  assert.match(textContent(view.root), /第一段：開放時間為 09:00 至 18:00/)
  assert.match(textContent(view.root), /一樓服務台提供導覽手冊/)

  const delNoteBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除文件 票價說明.md')[0]
  await delNoteBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'DELETE' && c.url === '/api/knowledge/datasets/ds-venue/documents/doc-note'))
  const docList = all(view.root, n => n.props.class === 'kw-doc-list')[0]
  assert.ok(!textContent(docList).includes('票價說明.md'))

  const testInput = all(view.root, n => n.props.id === 'kw-test-question')[0]
  testInput.props['onUpdate:modelValue']('幾點開門？')
  await settle()
  await button(view.root, '執行檢索試測').props.onClick()
  await settle()
  const rendered = textContent(view.root)
  assert.match(rendered, /開放時間為 09:00 至 18:00/)
  assert.match(rendered, /0\.912|91\.2%/)
  assert.equal(catalogUpdates, 5)
})

test('嵌入模型分頁：下載進度輪詢與卸載停止、本機自訂模型維度啟用、刪除保護與一鍵全部重建索引', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  const previousSetInterval = globalThis.setInterval
  const previousClearInterval = globalThis.clearInterval

  const timers = []
  let clearedCount = 0
  globalThis.setInterval = (fn, ms) => {
    const handle = { fn, ms, cleared: false }
    timers.push(handle)
    return handle
  }
  globalThis.clearInterval = handle => {
    if (handle && !handle.cleared) { handle.cleared = true; clearedCount++ }
  }

  let modelsState = baseModels()
  let datasets = baseDatasets()
  let modelPollCount = 0
  const calls = []

  globalThis.fetch = async (url, options = {}) => {
    const method = options.method || 'GET'
    calls.push({ method, url, body: options.body })
    if (url.startsWith('/api/knowledge/status')) return ok(baseStatus())
    if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets })
    if (url.includes('/documents?')) return ok({ dataset_id: 'ds-venue', documents: [], total: 0, page: 1, page_size: 100, has_more: false })
    if (url === '/api/knowledge/models' && method === 'GET') {
      modelPollCount++
      if (modelPollCount >= 3) {
        modelsState = {
          ...modelsState,
          models: modelsState.models.map(m => m.id === 'nomic-embed-v1.5'
            ? { ...m, downloaded: true, download_status: 'ready', downloaded_bytes: m.total_bytes }
            : m)
        }
      }
      return ok(modelsState)
    }
    if (url === '/api/knowledge/models/download' && method === 'POST') {
      const { model_id } = JSON.parse(options.body)
      const downloading = {
        ...modelsState.models.find(m => m.id === model_id),
        download_status: 'downloading',
        downloaded_bytes: 76546048
      }
      modelsState = {
        ...modelsState,
        models: modelsState.models.map(m => m.id === model_id ? downloading : m)
      }
      return ok(downloading)
    }
    if (url === '/api/knowledge/models/activate' && method === 'POST') {
      const payload = JSON.parse(options.body)
      modelsState = {
        ...modelsState,
        active_model_id: payload.model_id,
        models: modelsState.models.map(m => ({
          ...m,
          active: m.id === payload.model_id,
          dim: m.id === payload.model_id && payload.dim ? payload.dim : m.dim,
          pooling: m.id === payload.model_id && payload.pooling ? payload.pooling : m.pooling
        }))
      }
      return ok(modelsState)
    }
    if (url === '/api/knowledge/models/bge-m3-f16' && method === 'DELETE') {
      modelsState = {
        ...modelsState,
        models: modelsState.models.map(m => m.id === 'bge-m3-f16' ? { ...m, downloaded: false, download_status: 'idle' } : m)
      }
      return ok({ deleted: true })
    }
    if (url === '/api/knowledge/reindex-all' && method === 'POST') {
      datasets = datasets.map(d => ({ ...d, needs_reindex: false, embedding_model: 'local-custom-embed' }))
      return ok({ reindexed_datasets: 1, indexed_documents: 1, failed_documents: 0, chunk_count: 5, datasets })
    }
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }

  let catalogUpdates = 0
  const view = mount(Component, { onCatalogUpdated: () => { catalogUpdates++ } })
  t.after(() => {
    view.unmount()
    globalThis.fetch = previousFetch
    globalThis.setInterval = previousSetInterval
    globalThis.clearInterval = previousClearInterval
  })
  await settle()

  const modelsTab = all(view.root, n => n.props.id === 'kw-tab-models')[0]
  assert.ok(modelsTab)
  modelsTab.props.onClick()
  await settle()

  const text = textContent(view.root)
  assert.match(text, /Owned llama-server 執行中/)
  assert.match(text, /43210/)
  assert.match(text, /切換或重建索引期間不中斷舞台對話/)
  assert.match(text, /官方精選/)
  assert.match(text, /本機自訂/)

  const deleteActiveBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除權重 BGE-M3 (F16)')[0]
  assert.ok(deleteActiveBtn)
  assert.equal(deleteActiveBtn.props.disabled, true)

  const downloadBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '下載權重 Nomic Embed Text v1.5')[0]
  assert.ok(downloadBtn)
  await downloadBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/models/download'))
  const progressBar = all(view.root, n => n.props.role === 'progressbar')[0]
  assert.ok(progressBar, '下載中應顯示進度條')
  assert.equal(progressBar.props['aria-valuenow'], 50)
  assert.equal(timers.length, 1)
  assert.equal(timers[0].ms, 1200)

  await timers[0].fn()
  await settle()
  await timers[0].fn()
  await settle()
  assert.equal(timers[0].cleared, true, '下載完成後應停止輪詢')
  assert.ok(clearedCount >= 1)

  const dimInput = all(view.root, n => n.props.id === 'kw-local-dim-local-custom-embed')[0]
  const poolingSelect = all(view.root, n => n.props.id === 'kw-local-pooling-local-custom-embed')[0]
  assert.ok(dimInput && poolingSelect, '本機自訂模型應可編輯 dim 與 pooling')
  dimInput.props['onUpdate:modelValue'](1536)
  poolingSelect.props['onUpdate:modelValue']('last')
  await settle()
  const activateLocalBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '啟用模型 custom-embed.gguf')[0]
  await activateLocalBtn.props.onClick()
  await settle()
  const activateCall = calls.find(c => c.method === 'POST' && c.url === '/api/knowledge/models/activate')
  assert.ok(activateCall)
  assert.deepEqual(JSON.parse(activateCall.body), { model_id: 'local-custom-embed', dim: 1536, pooling: 'last' })

  const deleteBgeBtn = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '刪除權重 BGE-M3 (F16)')[0]
  assert.equal(deleteBgeBtn.props.disabled, false)
  await deleteBgeBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'DELETE' && c.url === '/api/knowledge/models/bge-m3-f16'))

  const reindexAllBtn = button(view.root, '一鍵重建所有待更新知識庫')
  assert.ok(reindexAllBtn, '存在待重建知識庫時應顯示一鍵重建 CTA')
  await reindexAllBtn.props.onClick()
  await settle()
  assert.ok(calls.some(c => c.method === 'POST' && c.url === '/api/knowledge/reindex-all'))
  assert.ok(!button(view.root, '一鍵重建所有待更新知識庫'), '全部重建後不再顯示待更新 CTA')
  assert.equal(catalogUpdates, 2)
})

test('嵌入服務狀態卡區分三種狀態：Owned 執行中、本機未啟動、外部已連線，且不使用「後端」用語', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch

  async function mountWithModelState(modelOverrides, statusOverrides = {}) {
    globalThis.fetch = async url => {
      if (url.startsWith('/api/knowledge/status')) return ok(baseStatus(statusOverrides))
      if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets: [] })
      if (url === '/api/knowledge/models') return ok(baseModels(modelOverrides))
      throw Error(`Unexpected endpoint: ${url}`)
    }
    const view = mount(Component, {})
    await settle()
    const modelsTab = all(view.root, n => n.props.id === 'kw-tab-models')[0]
    modelsTab.props.onClick()
    await settle()
    return view
  }

  t.after(() => { globalThis.fetch = previousFetch })

  const ownedView = await mountWithModelState({ embedding_owned: true, ready: true, embedding_pid: 43210 })
  assert.match(textContent(ownedView.root), /Owned llama-server 執行中/)
  ownedView.unmount()

  const stoppedView = await mountWithModelState(
    { embedding_owned: false, ready: false, embedding_pid: null, models: [] },
    { embedding_owned: false, ready: false, embedding_pid: null }
  )
  const stoppedText = textContent(stoppedView.root)
  assert.match(stoppedText, /本機嵌入服務未啟動/)
  assert.doesNotMatch(stoppedText, /外部嵌入服務/)
  assert.doesNotMatch(stoppedText, /後端/)
  stoppedView.unmount()

  const externalView = await mountWithModelState(
    { embedding_owned: false, ready: true, embedding_pid: null },
    { embedding_owned: false, ready: true, embedding_pid: null }
  )
  assert.match(textContent(externalView.root), /外部嵌入服務已連線/)
  externalView.unmount()
})

test('多個知識庫同時重建索引或刪除時，各自獨立維持忙碌狀態直到自己的請求完成', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  const pending = {}
  const later = key => new Promise(resolve => { pending[key] = resolve })

  const datasets = [
    {
      id: 'ds-a',
      name: '知識庫 A',
      document_count: 1,
      chunk_count: 3,
      embedding_model: 'old-embed',
      embedding_dim: 768,
      needs_reindex: true,
      created_at: '2026-11-30T10:00:00Z'
    },
    {
      id: 'ds-b',
      name: '知識庫 B',
      document_count: 1,
      chunk_count: 4,
      embedding_model: 'old-embed',
      embedding_dim: 768,
      needs_reindex: true,
      created_at: '2026-11-29T10:00:00Z'
    },
    {
      id: 'ds-c',
      name: '知識庫 C',
      document_count: 1,
      chunk_count: 2,
      embedding_model: 'bge-m3',
      embedding_dim: 1024,
      needs_reindex: false,
      created_at: '2026-11-28T10:00:00Z'
    }
  ]

  globalThis.fetch = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase()
    if (url.startsWith('/api/knowledge/status')) return ok(baseStatus())
    if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets })
    if (url.includes('/documents?')) return ok({ dataset_id: 'ds-a', documents: [], total: 0, page: 1, page_size: 100, has_more: false })
    if (url === '/api/knowledge/models') return ok(baseModels())
    if (method === 'POST' && url === '/api/knowledge/datasets/ds-a/reindex') {
      await later('reindex-a')
      return ok({ dataset: { ...datasets[0], needs_reindex: false, embedding_model: 'bge-m3', embedding_dim: 1024 }, indexed_documents: 1, chunk_count: 3 })
    }
    if (method === 'POST' && url === '/api/knowledge/datasets/ds-b/reindex') {
      await later('reindex-b')
      return ok({ dataset: { ...datasets[1], needs_reindex: false, embedding_model: 'bge-m3', embedding_dim: 1024 }, indexed_documents: 1, chunk_count: 4 })
    }
    if (method === 'DELETE' && url === '/api/knowledge/datasets/ds-c') {
      await later('delete-c')
      return ok({ deleted: true })
    }
    throw Error(`Unexpected endpoint: ${method} ${url}`)
  }

  const view = mount(Component, {})
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const byAria = label => all(view.root, n => n.type === 'button' && n.props['aria-label'] === label)[0]

  const reindexA = byAria('重建索引 知識庫 A').props.onClick()
  const reindexB = byAria('重建索引 知識庫 B').props.onClick()
  const deleteC = byAria('刪除知識庫 知識庫 C').props.onClick()
  await settle()

  assert.equal(byAria('重建索引 知識庫 A').props.disabled, true)
  assert.equal(byAria('重建索引 知識庫 A').props['aria-busy'], true)
  assert.equal(byAria('重新命名知識庫 知識庫 A').props.disabled, true)
  assert.equal(byAria('重建索引 知識庫 B').props.disabled, true)
  assert.equal(byAria('重建索引 知識庫 B').props['aria-busy'], true)
  assert.equal(byAria('重新命名知識庫 知識庫 B').props.disabled, true)
  assert.equal(byAria('刪除知識庫 知識庫 C').props.disabled, true)
  assert.equal(byAria('刪除知識庫 知識庫 C').props['aria-busy'], true)
  assert.equal(byAria('重新命名知識庫 知識庫 C').props.disabled, true)

  pending['reindex-a']()
  await reindexA
  await settle()

  assert.equal(byAria('重建索引 知識庫 A'), undefined)
  assert.equal(byAria('重新命名知識庫 知識庫 A').props.disabled, false)
  assert.equal(byAria('重建索引 知識庫 B').props.disabled, true)
  assert.equal(byAria('重建索引 知識庫 B').props['aria-busy'], true)
  assert.equal(byAria('刪除知識庫 知識庫 C').props.disabled, true)
  assert.equal(byAria('刪除知識庫 知識庫 C').props['aria-busy'], true)

  pending['reindex-b']()
  pending['delete-c']()
  await Promise.all([reindexB, deleteC])
  await settle()

  assert.equal(byAria('重建索引 知識庫 B'), undefined)
  assert.equal(byAria('重新命名知識庫 知識庫 B').props.disabled, false)
  assert.equal(byAria('刪除知識庫 知識庫 C'), undefined)
})
