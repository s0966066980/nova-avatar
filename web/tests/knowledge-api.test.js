// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { KnowledgeApiError, createKnowledgeApi, knowledgeApi } from '../src/knowledge/api.js'
import { downloadPercent, formatBytes, formatScore, isTextDocument } from '../src/knowledge/format.js'

function fakeFetch(answer = { status: 200, body: { code: 0, msg: 'ok', data: { ok: true } } }) {
  const calls = []
  const fetchImpl = async (url, init) => {
    calls.push({ url, init })
    const { status = 200, body } = answer
    return { ok: status >= 200 && status < 300, status, json: async () => { if (body === undefined) throw new Error('bad'); return body } }
  }
  return { fetchImpl, calls }
}

const json = call => JSON.parse(call.init.body)

test('each call keeps its URL, method and JSON body', async () => {
  const { fetchImpl, calls } = fakeFetch()
  const api = createKnowledgeApi(fetchImpl)
  await api.getStatus()
  await api.listDatasets()
  await api.createDataset('A')
  await api.renameDataset('d 1', 'B')
  await api.deleteDataset('d 1')
  await api.reindexDataset('d 1')
  await api.reindexAll()
  await api.listDocuments('d 1', 3)
  await api.getDocumentContent('d 1', 'x/y')
  await api.createNote('d 1', { name: 'n', content: 'c' })
  await api.saveNote('d 1', 'doc', { name: 'n', content: 'c' })
  await api.getChunks('d 1', 'doc')
  await api.deleteDocument('d 1', 'doc')
  await api.testRetrieval('q', ['d1'])
  await api.listModels()
  await api.downloadModel('m')
  await api.activateModel({ model_id: 'm', dim: 1536, pooling: 'last' })
  await api.deleteModel('m/1')
  const seen = calls.map(c => `${c.init?.method || 'GET'} ${c.url}`)
  assert.deepEqual(seen, [
    'GET /api/knowledge/status',
    'GET /api/knowledge/datasets',
    'POST /api/knowledge/datasets',
    'PATCH /api/knowledge/datasets/d%201',
    'DELETE /api/knowledge/datasets/d%201',
    'POST /api/knowledge/datasets/d%201/reindex',
    'POST /api/knowledge/reindex-all',
    'GET /api/knowledge/datasets/d%201/documents?page=3',
    'GET /api/knowledge/datasets/d%201/documents/x%2Fy/content',
    'POST /api/knowledge/datasets/d%201/notes',
    'PUT /api/knowledge/datasets/d%201/documents/doc',
    'GET /api/knowledge/datasets/d%201/documents/doc/chunks',
    'DELETE /api/knowledge/datasets/d%201/documents/doc',
    'POST /api/knowledge/test',
    'GET /api/knowledge/models',
    'POST /api/knowledge/models/download',
    'POST /api/knowledge/models/activate',
    'DELETE /api/knowledge/models/m%2F1'
  ])
  assert.equal(calls[0].init, undefined)
  assert.deepEqual(calls[4].init, { method: 'DELETE' })
  assert.deepEqual(json(calls[2]), { name: 'A' })
  assert.deepEqual(json(calls[3]), { name: 'B' })
  assert.deepEqual(json(calls[9]), { name: 'n', content: 'c' })
  assert.deepEqual(json(calls[10]), { name: 'n', content: 'c' })
  assert.deepEqual(json(calls[13]), { question: 'q', dataset_ids: ['d1'] })
  assert.deepEqual(json(calls[15]), { model_id: 'm' })
  assert.deepEqual(json(calls[16]), { model_id: 'm', dim: 1536, pooling: 'last' })
  assert.equal(calls[2].init.headers['Content-Type'], 'application/json')
})

test('upload and replace send multipart; a name-only update sends JSON', async () => {
  const { fetchImpl, calls } = fakeFetch()
  const api = createKnowledgeApi(fetchImpl)
  const form = new FormData()
  await api.uploadDocument('d', form)
  assert.equal(calls[0].init.method, 'POST')
  assert.equal(calls[0].init.body, form)
  assert.equal(calls[0].init.headers, undefined)

  const file = new Blob(['x'])
  await api.updateDocument('d', 'doc', { name: 'new', file })
  assert.equal(calls[1].init.method, 'PUT')
  assert.ok(calls[1].init.body instanceof FormData)
  assert.equal(calls[1].init.body.get('name'), 'new')
  assert.ok(calls[1].init.body.get('file'))
  await api.updateDocument('d', 'doc', { name: '', file })
  assert.equal(calls[2].init.body.has('name'), false)

  await api.updateDocument('d', 'doc', { name: 'only' })
  assert.deepEqual(json(calls[3]), { name: 'only' })
})

test('resolves with data and reports the server message or an HTTP fallback', async () => {
  const api = createKnowledgeApi(fakeFetch().fetchImpl)
  assert.deepEqual(await api.getStatus(), { ok: true })

  const refused = createKnowledgeApi(fakeFetch({ status: 409, body: { code: 409, msg: '無法刪除' } }).fetchImpl)
  await assert.rejects(refused.deleteDataset('d'), error => error instanceof KnowledgeApiError && error.message === '無法刪除' && error.status === 409)
  const bare = createKnowledgeApi(fakeFetch({ status: 500, body: { code: 1 } }).fetchImpl)
  await assert.rejects(bare.getStatus(), { message: '請求失敗（HTTP 500）' })
  const garbled = createKnowledgeApi(fakeFetch({ status: 502, body: undefined }).fetchImpl)
  await assert.rejects(garbled.getStatus(), { message: '伺服器回應格式錯誤（HTTP 502）' })
})

test('the default client reads globalThis.fetch at call time', async () => {
  const original = globalThis.fetch
  const { fetchImpl, calls } = fakeFetch()
  globalThis.fetch = fetchImpl
  try {
    await knowledgeApi.getStatus()
  } finally {
    globalThis.fetch = original
  }
  assert.equal(calls[0].url, '/api/knowledge/status')
})

test('format helpers', () => {
  assert.equal(formatBytes(0), '0 B')
  assert.equal(formatBytes(2048), '2.0 KB')
  assert.equal(formatBytes(3 * 1024 ** 3), '3.00 GB')
  assert.equal(formatScore(0.5), '相似度 0.500（50.0%）')
  assert.equal(formatScore(NaN), '')
  assert.equal(isTextDocument('A.MD'), true)
  assert.equal(isTextDocument('a.pdf'), false)
  assert.equal(downloadPercent({ total_bytes: 200, downloaded_bytes: 100 }), 50)
  assert.equal(downloadPercent({ total_bytes: 0, downloaded_bytes: 5 }), 0)
})
