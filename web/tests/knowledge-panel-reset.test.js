// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { loadComponent, mount, all, button, settle } from './helpers/componentHarness.js'

const ok = data => ({ ok: true, status: 200, json: async () => ({ code: 0, data }) })

test('re-selecting the already-selected dataset resets the document panel state', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url))
  const previousFetch = globalThis.fetch
  const dataset = {
    id: 'ds-venue', name: 'venue', document_count: 0, chunk_count: 0, embedding_model: 'bge-m3',
    embedding_dim: 1024, needs_reindex: false, created_at: '2026-11-30T10:00:00Z'
  }
  globalThis.fetch = async url => {
    if (url === '/api/knowledge/status') return ok({ configured: true, ready: true, engine: 'Haystack + Qdrant' })
    if (url === '/api/knowledge/datasets') return ok({ status: 'ready', datasets: [dataset] })
    if (url.includes('/documents?')) return ok({ dataset_id: 'ds-venue', documents: [], total: 0, page: 1, page_size: 100, has_more: false })
    if (url === '/api/knowledge/models') return ok({ active_model_id: '', models: [], ready: true, error: '' })
    throw Error(`Unexpected endpoint: ${url}`)
  }
  const view = mount(Component, {})
  t.after(() => { view.unmount(); globalThis.fetch = previousFetch })
  await settle()

  const selectBtn = () => all(view.root, n => n.type === 'button' && String(n.props.class || '').includes('kw-dataset-select'))[0]
  const noteField = () => all(view.root, n => n.props.id === 'kw-note-content')

  await selectBtn().props.onClick()
  await settle()
  await button(view.root, '新增純文字／Markdown 筆記').props.onClick()
  await settle()
  assert.equal(noteField().length, 1)

  await selectBtn().props.onClick()
  await settle()
  assert.equal(noteField().length, 0)
})
