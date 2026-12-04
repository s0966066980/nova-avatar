// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const panel = readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8')
const knowledge = readFileSync(new URL('../src/components/KnowledgeSettings.vue', import.meta.url), 'utf8')
const workbench = readFileSync(new URL('../src/components/KnowledgeWorkbench.vue', import.meta.url), 'utf8')
const knowledgeApiSource = readFileSync(new URL('../src/knowledge/api.js', import.meta.url), 'utf8')
const knowledgeDataSource = readFileSync(new URL('../src/knowledge/useKnowledgeData.js', import.meta.url), 'utf8')
const editor = readFileSync(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), 'utf8')
const profiles = readFileSync(new URL('../src/components/AvatarProfiles.vue', import.meta.url), 'utf8')
const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')

test('知識庫工作台與角色知識範圍分工清楚，使用新知識庫端點且無 RAGFlow 殘留', () => {
  assert.match(panel, /AvatarProfiles/)
  assert.match(panel, /KnowledgeWorkbench/)
  assert.match(panel, /id: 'knowledge'/)
  assert.match(panel, /@open-knowledge-workbench="selectSettingsTab\('knowledge'\)"/)
  assert.doesNotMatch(panel, /id: 'ai'|id: 'rag'/)
  assert.ok(panel.includes("tabId === 'ai' || tabId === 'rag'"))
  assert.match(profiles, /@open-knowledge-workbench/)
  assert.match(editor, /KnowledgeSettings/)
  assert.match(editor, /@open-workbench/)
  assert.doesNotMatch(editor, /RagFlow/i)
  assert.match(knowledge, /profile_id: props.profileId, selection: selection.value/)
  assert.match(knowledge, /只使用指定文本/)
  assert.match(knowledge, /open-workbench/)
  assert.match(knowledge, /\/api\/knowledge\/status/)
  assert.match(knowledge, /\/api\/knowledge\/datasets/)
  assert.match(knowledge, /\/api\/knowledge\/test/)
  assert.doesNotMatch(knowledge, /ragflow/i)
  assert.doesNotMatch(knowledge, /NOVA_RAGFLOW_API_KEY|Authorization.*Bearer/)
  assert.match(workbench, /Haystack \+ Qdrant/)
  assert.match(knowledgeDataSource, /api\.reindexAll/)
  assert.match(knowledgeApiSource, /const BASE = '\/api\/knowledge'/)
  assert.match(knowledgeApiSource, /listModels: \(\) => get\(`\$\{BASE\}\/models`\)/)
  assert.match(knowledgeApiSource, /reindexAll: \(\) => request\('POST', `\$\{BASE\}\/reindex-all`\)/)
  assert.doesNotMatch(knowledgeApiSource, /ragflow/i)
  assert.doesNotMatch(workbench, /ragflow/i)
})

test('檢索參考與故障可顯示，但空結果不混入對話', () => {
  assert.match(app, /event\.type === 'rag_retrieval'/)
  assert.match(app, /event\.type === 'turn_cancelled'[\s\S]*delete ragByTurn\[event\.turn_id\]/)
  assert.match(app, /ragByTurn\[msg\.voiceTurnId\]\.status === 'unavailable'/)
  assert.match(app, /<details[^>]*class="rag-turn-references"/)
  assert.match(app, /status === 'unavailable'[\s\S]*\|\| ragByTurn\[msg\.voiceTurnId\]\.sources\.length/)
  // ADR 0022: retrieval past its 400 ms budget is reported, not waited for.
  assert.match(app, /status === 'timeout'"[^>]*class="rag-turn-warning"[\s\S]*?本輪未取得檢索/)
  assert.doesNotMatch(app, /ragByTurn\[msg\.voiceTurnId\]\.status === 'empty'/)
  assert.doesNotMatch(app, /本輪是一般回答/)
  assert.doesNotMatch(app, /put_msg_txt\(source\.content/)
})
