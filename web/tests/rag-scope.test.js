// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { normalizeRagSelection, toggleDataset, selectionError, ragScopeLabel, formatScore, readJson } from '../src/ragScope.js'

test('normalizeRagSelection 複製陣列並依 document_ids 推斷預設文本範圍', () => {
  const raw = { enabled: 1, dataset_ids: ['ds-1'], document_ids: ['doc-a'] }
  const normalized = normalizeRagSelection(raw)
  normalized.dataset_ids.push('ds-2')
  normalized.document_ids.push('doc-b')

  assert.equal(raw.dataset_ids.length, 1)
  assert.equal(raw.document_ids.length, 1)
  assert.equal(normalized.enabled, true)
  assert.equal(normalized.document_scope, 'selected')

  const empty = normalizeRagSelection({})
  assert.deepEqual(empty, {
    enabled: false,
    dataset_ids: [],
    document_scope: 'all',
    document_ids: []
  })
})

test('移除知識庫後保持指定文本模式，空選擇不會變成全庫檢索', () => {
  const initial = {
    enabled: true,
    dataset_ids: ['ds-venue-guide'],
    document_scope: 'selected',
    document_ids: ['doc-reception']
  }
  const next = toggleDataset(initial, 'ds-venue-guide', false)
  assert.equal(next.document_scope, 'selected')
  assert.deepEqual(next.document_ids, [])

  const reselected = toggleDataset(next, 'ds-venue-guide', true)
  assert.match(selectionError(reselected), /至少一份文本/)
})

test('selectionError 與 ragScopeLabel 回傳正確驗證與摘要文字', () => {
  assert.match(selectionError(normalizeRagSelection({})), /至少一個知識庫/)
  assert.equal(selectionError(normalizeRagSelection({ enabled: true, dataset_ids: ['ds-1'] })), '')
  assert.equal(ragScopeLabel({ enabled: false, dataset_ids: ['ds-1'], document_scope: 'all', document_ids: [] }), '未啟用檢索')
  assert.equal(
    ragScopeLabel({ enabled: true, dataset_ids: ['ds-1', 'ds-2'], document_scope: 'all', document_ids: [] }),
    '2 個知識庫 · 全部文件'
  )
  assert.equal(
    ragScopeLabel({ enabled: true, dataset_ids: ['ds-1'], document_scope: 'selected', document_ids: ['d1', 'd2'] }),
    '1 個知識庫 · 指定 2 份文本'
  )
})

test('formatScore 與 readJson 正確格式化分數並處理成功與錯誤回應', async () => {
  assert.equal(formatScore(0.874), '相似度 0.874（87.4%）')
  assert.equal(formatScore(null), '')
  assert.equal(formatScore(Number.NaN), '')

  const okData = await readJson({
    ok: true,
    status: 200,
    json: async () => ({ code: 0, data: { ready: true } })
  })
  assert.deepEqual(okData, { ready: true })

  await assert.rejects(
    readJson({
      ok: false,
      status: 409,
      json: async () => ({ code: -1, msg: '正被數位人使用' })
    }),
    /正被數位人使用/
  )

  await assert.rejects(
    readJson({
      ok: false,
      status: 502,
      json: async () => { throw new Error('invalid json') }
    }),
    /HTTP 502/
  )
})
