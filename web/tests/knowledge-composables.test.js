// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { useWorkbenchFeedback } from '../src/knowledge/useWorkbenchFeedback.js'
import { useKnowledgeData } from '../src/knowledge/useKnowledgeData.js'
import { useEmbeddingModels } from '../src/knowledge/useEmbeddingModels.js'

test('feedback: setNotice stores the message and emits a success notification', () => {
  const emitted = []
  const feedback = useWorkbenchFeedback((...args) => emitted.push(args))
  feedback.setNotice('完成')
  assert.equal(feedback.notice.value, '完成')
  assert.deepEqual(emitted, [['notification', '完成', 'success']])
  feedback.clearNotice()
  assert.equal(feedback.notice.value, '')
  assert.equal(emitted.length, 1, 'clearing the banner announces nothing')
  feedback.setErrorSummary('標題', '訊息', { fieldId: 'f' })
  assert.deepEqual(feedback.errorSummary.value, { title: '標題', message: '訊息', fieldId: 'f', canRetry: false })
  feedback.clearErrorSummary()
  assert.equal(feedback.errorSummary.value, null)
})

test('data: loadDatasets selects the first dataset when the selection vanished and loads its documents', async () => {
  const feedback = useWorkbenchFeedback()
  const api = {
    listDatasets: async () => ({ datasets: [{ id: 'a' }, { id: 'b' }] }),
    listDocuments: async id => ({ documents: [{ id: `${id}-1` }], total: 1 })
  }
  const data = useKnowledgeData({ feedback, api })
  data.selectedDatasetId.value = 'gone'
  await data.loadDatasets()
  assert.equal(data.selectedDatasetId.value, 'a')
  assert.equal(data.currentDocumentsEntry.value.documents[0].id, 'a-1')
  assert.equal(data.loadingDatasets.value, false)
})

test('data: overlapping dataset operations each stay busy until their own request settles', async () => {
  const feedback = useWorkbenchFeedback()
  const pending = {}
  const later = key => new Promise(resolve => { pending[key] = resolve })
  const api = {
    reindexDataset: id => later(`reindex-${id}`),
    deleteDataset: id => later(`delete-${id}`),
    getStatus: async () => ({ ready: true })
  }
  const data = useKnowledgeData({ feedback, api })
  data.datasets.value = [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }, { id: 'c', name: 'C' }]

  const reindexA = data.reindexDataset({ id: 'a', name: 'A' })
  const reindexB = data.reindexDataset({ id: 'b', name: 'B' })
  const deleteC = data.deleteDataset({ id: 'c', name: 'C' })
  assert.deepEqual(['a', 'b', 'c'].map(data.isReindexingDataset), [true, true, false])
  assert.equal(data.isDeletingDataset('c'), true)

  pending['reindex-a']({})
  await reindexA
  assert.deepEqual(['a', 'b'].map(data.isReindexingDataset), [false, true])
  assert.equal(data.isDeletingDataset('c'), true)

  pending['reindex-b']({})
  pending['delete-c']()
  await Promise.all([reindexB, deleteC])
  assert.equal(data.isReindexingDataset('b'), false)
  assert.equal(data.isDeletingDataset('c'), false)
})

test('data: nothing is written after the unmount guard trips', async () => {
  const feedback = useWorkbenchFeedback()
  const data = useKnowledgeData({ feedback, api: { getStatus: async () => ({ ready: true }) } })
  const pending = data.loadStatus()
  feedback.markUnmounted()
  await pending
  assert.equal(data.status.value.ready, false)
})

test('models: a downloading model keeps exactly one poll timer, stopped once it finishes', async t => {
  const feedback = useWorkbenchFeedback()
  const created = []
  const cleared = []
  t.mock.method(globalThis, 'setInterval', fn => { created.push(fn); return created.length })
  t.mock.method(globalThis, 'clearInterval', id => { cleared.push(id) })
  let status = 'downloading'
  const api = { listModels: async () => ({ models: [{ id: 'm', download_status: status }] }) }
  const models = useEmbeddingModels({ feedback, api })
  await models.loadModels()
  await models.loadModels()
  assert.equal(created.length, 1)
  status = 'ready'
  await created[0]()
  assert.deepEqual(cleared, [1])
  models.stopModelPolling()
  assert.deepEqual(cleared, [1])
})

test('models: local models get dimension overrides', async () => {
  const feedback = useWorkbenchFeedback()
  const api = { listModels: async () => ({ models: [{ id: 'l', source: 'local', dim: 0 }] }) }
  const models = useEmbeddingModels({ feedback, api })
  await models.loadModels()
  assert.deepEqual({ ...models.localOverrides.l }, { dim: 768, pooling: 'mean' })
})

test('單庫或批次重建只要有文件失敗，就要清除舊成功提示並顯示失敗數', async () => {
  const ds = { id: 'one', name: '展館', needs_reindex: true }
  const feedback = useWorkbenchFeedback()
  const api = {
    reindexDataset: async () => ({ dataset: ds, indexed_documents: 1, failed_documents: 2 }),
    reindexAll: async () => ({ datasets: [ds], indexed_documents: 0, failed_documents: 3 }),
    getStatus: async () => ({ ready: true })
  }
  const data = useKnowledgeData({ feedback, api })
  feedback.setNotice('完成')
  await data.reindexDataset(ds)
  assert.equal(feedback.notice.value, '')
  assert.match(feedback.errorSummary.value.message, /失敗 2 份/)
  await data.reindexAllDatasets()
  assert.equal(feedback.notice.value, '')
  assert.match(feedback.errorSummary.value.message, /失敗 3 份/)
})
