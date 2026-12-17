// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const panel = [
  readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8'),
  readFileSync(new URL('../src/components/settings/SystemPrefsTab.vue', import.meta.url), 'utf8')
].join('\n')
const weather = [
  readFileSync(new URL('../src/components/WeatherSettings.vue', import.meta.url), 'utf8'),
  readFileSync(new URL('../src/composables/settings/useWeatherSettings.js', import.meta.url), 'utf8')
].join('\n')

test('氣象查詢設定卡片整合於知識庫與擴充能力分頁，支援場域預設地點與測試查詢', () => {
  const knowledgeStart = panel.indexOf('id="catPanel-knowledge"')
  const experienceStart = panel.indexOf('id="catPanel-experience"')
  assert.ok(knowledgeStart !== -1 && experienceStart > knowledgeStart)
  const knowledgePanel = panel.slice(knowledgeStart, experienceStart)
  const experiencePanel = panel.slice(experienceStart)

  assert.match(panel, /WeatherSettings/)
  assert.match(knowledgePanel, /<WeatherSettings[\s\S]*:active="activeSettingsTab === 'knowledge' && activeSubTabs\.knowledge === 'weather'"/)
  assert.doesNotMatch(experiencePanel, /<WeatherSettings/)
  assert.match(weather, /\/api\/weather\/settings/)
  assert.match(weather, /\/api\/weather\/test/)
  assert.match(weather, /weather-default-county/)
  assert.match(weather, /weather-default-town/)
  assert.match(weather, /enabled: draft\.enabled/)
  assert.match(weather, /county: draft\.county/)
  assert.doesNotMatch(weather, /Authorization.*Bearer/)
})
