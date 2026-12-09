// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'

const dataset = 'ds-venue-guide'
const documentId = 'doc-reception'
const DEFAULT_REFUSAL = '抱歉，目前的知識庫中找不到足夠的相關資料，無法確認此問題，建議洽詢現場或客服人員。'
const response = data => ({ ok: true, status: 200, json: async () => ({ code: 0, data }) })

function installFetchMock(handlers) {
  const previousFetch = globalThis.fetch
  globalThis.fetch = async (url, options = {}) => {
    const method = (options.method || 'GET').toUpperCase()
    for (const handler of handlers) {
      const result = await handler(url, method, options)
      if (result !== undefined) return result
    }
    throw new Error(`Unexpected endpoint: ${method} ${url}`)
  }
  return () => { globalThis.fetch = previousFetch }
}

test('KnowledgeSettings 載入數位人知識範圍、嚴格拒答設定與文件解析狀態，並可儲存變更', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
  const savedRequests = []
  const restoreFetch = installFetchMock([
    async (url, method, options) => {
      if (url === '/api/knowledge/settings?avatar_id=luna' && method === 'GET') {
        return response({
          avatar_id: 'luna',
          enabled: true,
          dataset_ids: [dataset],
          document_ids: [documentId],
          strict_grounding: true,
          refusal_message: DEFAULT_REFUSAL,
          configured: true,
          ready: true,
          embedding_model: 'bge-m3',
          embedding_dim: 1024
        })
      }
      if (url === '/api/knowledge/status' && method === 'GET') {
        return response({ configured: true, ready: true, embedding_model: 'bge-m3', embedding_dim: 1024, error: '' })
      }
      if (url === '/api/knowledge/datasets' && method === 'GET') {
        return response({
          status: 'ready',
          datasets: [{
            id: dataset, name: '場域服務知識', document_count: 1, chunk_count: 3,
            embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false
          }]
        })
      }
      if (url.includes(`/api/knowledge/datasets/${dataset}/documents?`) && method === 'GET') {
        return response({
          dataset_id: dataset,
          documents: [{ id: documentId, dataset_id: dataset, name: '接待流程.txt', status: 'ready', chunk_count: 3, size_bytes: 120, error: '' }],
          total: 1, page: 1, page_size: 100, has_more: false
        })
      }
      if (url === '/api/knowledge/settings' && method === 'PUT') {
        const body = JSON.parse(options.body)
        savedRequests.push(body)
        return response(body)
      }
    }
  ])

  const view = mount(Component, { avatarId: 'luna', active: true })
  t.after(() => { view.unmount(); restoreFetch() })
  await settle()

  const text = textContent(view.root)
  assert.ok(text.includes('luna'))
  assert.ok(text.includes('bge-m3'))
  assert.ok(text.includes('接待流程.txt'))
  assert.ok(text.includes('解析完成'))
  assert.ok(text.includes('嚴格依據拒答模式'))

  const strictCheckbox = all(view.root, n => n.props.id === 'rag-strict-grounding')[0]
  const refusalInput = all(view.root, n => n.props.id === 'rag-refusal-message')[0]
  assert.ok(strictCheckbox && refusalInput, '應保留 strict_grounding 與 refusal_message 控制項')
  assert.equal(strictCheckbox.props.checked, true)

  const saveBtn = button(view.root, '儲存檢索設定')
  assert.equal(saveBtn.props.disabled, true, '未變更前儲存按鈕應停用')

  strictCheckbox.props.onChange({ target: { checked: false } })
  refusalInput.props['onUpdate:modelValue']('  自訂拒答訊息  ')
  await settle()
  assert.equal(saveBtn.props.disabled, false)

  await saveBtn.props.onClick()
  await settle()
  assert.equal(savedRequests.length, 1)
  assert.deepEqual(savedRequests[0], {
    avatar_id: 'luna',
    enabled: true,
    dataset_ids: [dataset],
    document_ids: [documentId],
    strict_grounding: false,
    refusal_message: '自訂拒答訊息'
  })
  assert.match(textContent(view.root), /已儲存，從下一輪對話生效/)

  // Switching to all documents clears document_ids on save; empty refusal falls back to default
  const allScopeRadio = all(view.root, n => n.type === 'input' && n.props.type === 'radio' && n.props.value === 'all')[0]
  allScopeRadio.props.onChange({ target: { value: 'all' } })
  refusalInput.props['onUpdate:modelValue']('   ')
  await settle()
  await saveBtn.props.onClick()
  await settle()
  assert.equal(savedRequests.length, 2)
  assert.deepEqual(savedRequests[1].document_ids, [])
  assert.equal(savedRequests[1].refusal_message, DEFAULT_REFUSAL)

  // Validation blocks saving when enabled=true with zero datasets selected
  const dsCheckbox = all(view.root, n => n.type === 'input' && n.props.type === 'checkbox' && !n.props.id)[1]
  dsCheckbox.props.onChange({ target: { checked: false } })
  await settle()
  await saveBtn.props.onClick()
  await settle()
  assert.equal(savedRequests.length, 2)
  assert.match(textContent(view.root), /請先選擇至少一個知識庫/)
})

test('KnowledgeSettings 精簡範圍介面，改用同頁引導與需重建索引提醒且不放跳轉按鈕', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
  const restoreFetch = installFetchMock([
    async (url) => {
      if (url.startsWith('/api/knowledge/settings?')) {
        return response({
          avatar_id: 'luna', enabled: true, dataset_ids: [dataset], document_ids: [],
          strict_grounding: true, refusal_message: DEFAULT_REFUSAL, configured: true, ready: true
        })
      }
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
        return response({ dataset_id: dataset, documents: [], total: 0, page: 1, page_size: 100, has_more: false })
      }
    }
  ])

  const view = mount(Component, {
    avatarId: 'luna',
    active: true
  })
  t.after(() => { view.unmount(); restoreFetch() })
  await settle()

  assert.equal(all(view.root, n => n.type === 'input' && n.props.type === 'text').length, 0, '不應保留新增知識庫輸入框')
  assert.equal(all(view.root, n => n.type === 'input' && n.props.type === 'file').length, 0, '不應保留檔案上傳欄位')
  const rendered = textContent(view.root)
  assert.match(rendered, /old-embed-v1/)
  assert.match(rendered, /需重建索引/)
  assert.match(rendered, /知識庫工作台/)
  assert.match(rendered, /切換至「知識庫工作台」分頁/)
  assert.equal(button(view.root, '前往知識庫工作台管理內容與模型'), undefined, '同頁整合後不應再顯示工作台跳轉按鈕')
  assert.equal(button(view.root, '前往工作台重建'), undefined, '同頁整合後不應再顯示重建跳轉按鈕')
})

test('嵌入服務不可用時顯示清楚錯誤並停用測試按鈕', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
  const restoreFetch = installFetchMock([
    async (url) => {
      if (url.startsWith('/api/knowledge/settings?')) {
        return response({
          avatar_id: 'luna', enabled: true, dataset_ids: [dataset], document_ids: [],
          strict_grounding: true, refusal_message: DEFAULT_REFUSAL, configured: true, ready: false
        })
      }
      if (url === '/api/knowledge/status') {
        return response({
          configured: true, ready: false, embedding_model: 'bge-m3', embedding_dim: 1024,
          error: '無法連線至嵌入服務 127.0.0.1:11437'
        })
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
        return response({ dataset_id: dataset, documents: [], total: 0, page: 1, page_size: 100, has_more: false })
      }
    }
  ])

  const view = mount(Component, { avatarId: 'luna', active: true })
  t.after(() => { view.unmount(); restoreFetch() })
  await settle()

  assert.match(textContent(view.root), /無法連線至嵌入服務 127\.0\.0\.1:11437/)
  assert.match(textContent(view.root), /場域服務知識/)
  assert.equal(button(view.root, '測試目前草稿').props.disabled, true)
})

test('按需待命（ready=false 且無錯誤）時仍載入知識庫與文件，並允許勾選與測試檢索', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
  const testRequests = []
  const restoreFetch = installFetchMock([
    async (url, method, options) => {
      if (url.startsWith('/api/knowledge/settings?')) {
        return response({
          avatar_id: 'luna', enabled: false, dataset_ids: [dataset], document_ids: [],
          strict_grounding: true, refusal_message: DEFAULT_REFUSAL, configured: true, ready: false
        })
      }
      if (url === '/api/knowledge/status') {
        return response({
          configured: true, ready: false, embedding_model: 'bge-m3', embedding_dim: 1024, error: ''
        })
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
          total: 1, page: 1, page_size: 100, has_more: false
        })
      }
      if (url === '/api/knowledge/test' && method === 'POST') {
        testRequests.push(JSON.parse(options.body))
        return response({
          status: 'matched',
          sources: [{
            document_name: '接待流程.txt',
            document_id: documentId,
            dataset_id: dataset,
            content: '一樓服務台提供導覽手冊。',
            score: 0.912
          }]
        })
      }
    }
  ])

  const view = mount(Component, { avatarId: 'luna', active: true })
  t.after(() => { view.unmount(); restoreFetch() })
  await settle()

  const text = textContent(view.root)
  assert.match(text, /按需待命（首次查詢或開啟工作台時啟動）/)
  assert.match(text, /場域服務知識/)
  assert.match(text, /接待流程\.txt/)
  assert.equal(all(view.root, n => n.props.role === 'alert').length, 0, '按需待命時不應顯示錯誤警告')

  const dsCheckbox = all(view.root, n => n.type === 'input' && n.props.type === 'checkbox' && !n.props.id)[1]
  assert.equal(dsCheckbox.props.disabled, false)

  const questionInput = all(view.root, n => n.props.id === 'rag-test-question')[0]
  questionInput.props['onUpdate:modelValue']('服務台在哪？')
  await settle()

  const testBtn = button(view.root, '測試目前草稿')
  assert.equal(testBtn.props.disabled, false, '按需待命時應允許點擊測試檢索，由後端自動啟動')
  await testBtn.props.onClick()
  await settle()

  assert.equal(testRequests.length, 1)
  assert.match(textContent(view.root), /一樓服務台提供導覽手冊/)
})

test('範圍檢索試測使用目前草稿，顯示相似度並捨棄過時測試結果', async t => {
  const Component = await loadComponent(new URL('../src/components/KnowledgeSettings.vue', import.meta.url))
  let resolveSlowTest
  let testCalls = 0
  const requests = []
  const restoreFetch = installFetchMock([
    async (url, method, options) => {
      if (url.startsWith('/api/knowledge/settings?')) {
        return response({
          avatar_id: 'luna', enabled: true, dataset_ids: [dataset], document_ids: [documentId],
          strict_grounding: true, refusal_message: DEFAULT_REFUSAL, configured: true, ready: true
        })
      }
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
          total: 1, page: 1, page_size: 100, has_more: false
        })
      }
      if (url === '/api/knowledge/test' && method === 'POST') {
        testCalls++
        requests.push(JSON.parse(options.body))
        if (testCalls === 1) {
          return response({
            status: 'matched',
            sources: [{
              document_name: '接待流程.txt',
              document_id: documentId,
              dataset_id: dataset,
              content: '每日 09:00 至 18:00 開放。',
              score: 0.874
            }]
          })
        }
        return new Promise(resolve => { resolveSlowTest = resolve })
      }
    }
  ])

  const view = mount(Component, { avatarId: 'luna', active: true })
  t.after(() => { view.unmount(); restoreFetch() })
  await settle()

  const questionInput = all(view.root, n => n.props.id === 'rag-test-question')[0]
  questionInput.props['onUpdate:modelValue']('開放時間？')
  await settle()
  await button(view.root, '測試目前草稿').props.onClick()
  await settle()

  assert.deepEqual(requests[0], {
    question: '開放時間？',
    dataset_ids: [dataset],
    document_ids: [documentId]
  })
  const text = textContent(view.root)
  assert.match(text, /接待流程\.txt/)
  assert.match(text, /每日 09:00 至 18:00 開放/)
  assert.match(text, /0\.874|87\.4%/)

  // Trigger a second test and change avatarId before it resolves; stale result must be ignored
  questionInput.props['onUpdate:modelValue']('票價？')
  await settle()
  const pending = button(view.root, '測試目前草稿').props.onClick()
  await settle()
  view.props.avatarId = 'other-avatar'
  await settle()
  resolveSlowTest(response({
    status: 'matched',
    sources: [{ document_name: '舊文件', content: '不應顯示的舊結果', score: 0.9 }]
  }))
  await pending
  await settle()
  assert.ok(!textContent(view.root).includes('不應顯示的舊結果'))
})

test('SettingsPanel 知識庫同頁整合（無跳轉按鈕且不壓縮）、CSS token 完整性及 App.vue 檢索呈現無 RAGFlow 殘留', () => {
  const panel = [
    readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8'),
    readFileSync(new URL('../src/components/settings/SystemPrefsTab.vue', import.meta.url), 'utf8')
  ].join('\n')
  const knowledge = readFileSync(new URL('../src/components/KnowledgeSettings.vue', import.meta.url), 'utf8')
  const workbench = readFileSync(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url), 'utf8')
  const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')
  const css = readFileSync(new URL('../src/console-prototype.css', import.meta.url), 'utf8')

  assert.match(panel, /KnowledgeSettings/)
  assert.match(panel, /WeatherSettings/)
  assert.match(panel, /KnowledgeWorkbench/)
  assert.doesNotMatch(panel, /id:\s*'rag'/)
  assert.doesNotMatch(panel, /id="catPanel-rag"/)
  assert.doesNotMatch(panel, /@open-workbench/)
  assert.doesNotMatch(panel, /openKnowledgeWorkbench/)
  assert.match(panel, /id:\s*'knowledge'[\s\S]*知識庫與工作台/)
  const knowledgeStart = panel.indexOf('id="catPanel-knowledge"')
  const experienceStart = panel.indexOf('id="catPanel-experience"')
  assert.ok(knowledgeStart !== -1 && experienceStart > knowledgeStart)
  const knowledgePanel = panel.slice(knowledgeStart, experienceStart)
  const experiencePanel = panel.slice(experienceStart)

  assert.match(panel, /id:\s*'retrieval'[\s\S]*label:\s*'知識庫檢索'/)
  assert.match(panel, /id:\s*'workbench'[\s\S]*label:\s*'知識庫工作台'/)
  assert.match(knowledgePanel, /class="knowledge-subtabs"[\s\S]*role="tablist"/)
  assert.match(knowledgePanel, /id="knowledgeSubPanel-retrieval"[\s\S]*<KnowledgeSettings[\s\S]*:active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'retrieval'"/)
  assert.match(knowledgePanel, /id="knowledgeSubPanel-workbench"[\s\S]*<KnowledgeWorkbench[\s\S]*:active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'workbench'"[\s\S]*@catalog-updated=/)
  assert.doesNotMatch(knowledgePanel, /<WeatherSettings/)
  assert.match(experiencePanel, /<WeatherSettings[\s\S]*:active="active"/)
  assert.doesNotMatch(panel, /ragflow/i)

  assert.doesNotMatch(knowledge, /open-workbench/)
  assert.doesNotMatch(knowledge, /前往知識庫工作台/)
  assert.doesNotMatch(knowledge, /前往工作台重建/)
  assert.match(workbench, /\.kw-root[\s\S]*aspect-ratio:\s*16\s*\/\s*9/)
  assert.match(workbench, /\.kw-studio-shell[\s\S]*position:\s*absolute;[\s\S]*inset:\s*0;/)
  assert.match(knowledge, /\.rag-studio[\s\S]*aspect-ratio:\s*16\s*\/\s*9/)
  assert.match(knowledge, /\.rag-studio-shell[\s\S]*position:\s*absolute;[\s\S]*inset:\s*0;/)
  assert.match(knowledge, /strict_grounding:\s*draft\.strictGrounding/)
  assert.match(knowledge, /refusal_message:/)
  assert.match(knowledge, /\/api\/knowledge\/settings/)
  assert.match(knowledge, /\/api\/knowledge\/datasets/)
  assert.match(knowledge, /\/api\/knowledge\/test/)
  assert.doesNotMatch(knowledge, /ragflow/i)
  assert.doesNotMatch(workbench, /ragflow/i)

  assert.match(app, /event\.type === 'rag_retrieval'/)
  assert.match(app, /strictRefusal:\s*Boolean\(event\.strict_refusal\)/)
  assert.match(app, /event\.type === 'turn_cancelled'[\s\S]*delete ragByTurn\[event\.turn_id\]/)
  assert.match(app, /ragByTurn\[msg\.voiceTurnId\]\.status === 'unavailable'/)
  assert.match(app, /ragByTurn\[msg\.voiceTurnId\]\.strictRefusal/)
  assert.match(app, /<details[^>]*class="rag-turn-references"/)
  assert.match(app, /status === 'unavailable'[\s\S]*\|\| ragByTurn\[msg\.voiceTurnId\]\.sources\.length/)
  assert.doesNotMatch(app, /ragByTurn\[msg\.voiceTurnId\]\.status === 'empty'/)
  assert.doesNotMatch(app, /本輪是一般回答/)
  assert.doesNotMatch(app, /put_msg_txt\(source\.content/)
  assert.doesNotMatch(app, /ragflow/i)

  for (const token of [
    '--bg-raised:', '--bg-sunken:', '--bg-hover:', '--border:', '--border-strong:',
    '--text:', '--text-2:', '--text-3:', '--brand-ink:', '--brand-hover:', '--on-brand:',
    '--focus-ring:', '--ok:', '--ok-border:', '--ok-surface:', '--warn:', '--warn-bar:',
    '--warn-border:', '--warn-surface:', '--danger-border:', '--idle:', '--shadow-1:'
  ]) {
    assert.ok(css.includes(token), `console-prototype.css must define ${token}`)
  }
  assert.match(css, /\.status-banner\b/)
  assert.match(css, /\.status-chip\b/)
  assert.match(css, /\.status-dot\b/)
})
