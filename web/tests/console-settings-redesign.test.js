// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const prerecordedPanel = readFileSync(new URL('../src/components/PrerecordedAvatarPanel.vue', import.meta.url), 'utf8')
const settingsPanel = readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8')
const avatarTab = readFileSync(new URL('../src/components/settings/AvatarSettingsTab.vue', import.meta.url), 'utf8')
const systemPrefsTab = readFileSync(new URL('../src/components/settings/SystemPrefsTab.vue', import.meta.url), 'utf8')
const app = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')

test('PrerecordedAvatarPanel 支援切換即時嘴型與預錄呈現，並保留素材管理與背景預覽', () => {
  assert.match(prerecordedPanel, /<legend>這位數位人的呈現方式<\/legend>/)
  assert.match(prerecordedPanel, /value="musetalk"/)
  assert.match(prerecordedPanel, /value="prerecorded"/)
  assert.match(prerecordedPanel, /套用呈現方式/)
  assert.match(prerecordedPanel, /v-for="slot in \['idle', 'talking'\]"/)
  assert.match(prerecordedPanel, /預覽待機與背景/)
  assert.match(prerecordedPanel, /預覽說話與背景/)
})

test('SettingsPanel 重構為五大重點分類與頂部水平子分頁，並於系統偏好提供還原介面偏好', () => {
  for (const pillar of [
    "id: 'avatar-stage'",
    "id: 'ai-greeting'",
    "id: 'voice'",
    "id: 'knowledge'",
    "id: 'experience'"
  ]) {
    assert.ok(settingsPanel.includes(pillar), `missing pillar ${pillar}`)
  }

  assert.match(settingsPanel, /class="settings-subtabs-bar"/)
  assert.match(settingsPanel, /class="dirty-dot"/)
  assert.match(settingsPanel, /儲存目前變更/)
  assert.doesNotMatch(settingsPanel, /還原所有預設/)

  assert.match(systemPrefsTab, /還原控制台介面偏好/)
  assert.match(systemPrefsTab, /emit\('request-reset'\)/)

  assert.match(avatarTab, /v-if="subTab === 'prerecorded'"/)
  assert.match(avatarTab, /selectEngine\('musetalk'\)/)
})

test('App.vue 控制台精簡工具列為對話與朗讀切換、工具選單、單一診斷面板與舞台角色徽章', () => {
  assert.match(app, /id="btnConsoleTools"/)
  assert.match(app, /class="tools-dropdown-menu"/)
  assert.match(app, /id="btnToggleProximityPreview"/)
  assert.match(app, /v-if="activeDiagnosticPanel === 'voice-test'"/)
  assert.match(app, /v-if="activeDiagnosticPanel === 'proximity'"/)
  assert.match(app, /class="stage-avatar-badge-btn"/)
  assert.match(app, /class="stage-presentation-pill"/)
  assert.match(app, /id="btnToggleConn"/)
})
