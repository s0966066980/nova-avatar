// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const panel = readFileSync(
  new URL('../src/components/TtsTrainingPanel.vue', import.meta.url),
  'utf8'
)
const settingsPanel = readFileSync(
  new URL('../src/components/SettingsPanel.vue', import.meta.url),
  'utf8'
)
const zhTw = readFileSync(new URL('../src/locales/zh-TW.js', import.meta.url), 'utf8')
const zhCn = readFileSync(new URL('../src/locales/zh-CN.js', import.meta.url), 'utf8')
const enUs = readFileSync(new URL('../src/locales/en-US.js', import.meta.url), 'utf8')

test('TtsTrainingPanel 提供 4 個訓練步驟、即時日誌、試聽聲線與 Edge-TTS 非商業警語', () => {
  assert.match(panel, /class="setting-card full-span tts-training-card"/)
  for (const step of ['corpus', 'distill', 'train', 'export', 'full']) {
    assert.ok(panel.includes(`runStep('${step}')`), `missing action for step ${step}`)
  }
  assert.match(panel, /Research \/ Non-commercial/)
  assert.match(panel, /NOTICE-NON-COMMERCIAL\.txt/)
  assert.match(panel, /role="progressbar"/)
  assert.match(panel, /job-log-tail/)
  assert.match(panel, /\/api\/tts\/training\/step/)
  assert.match(panel, /\/api\/tts\/training\/cancel/)
  assert.match(panel, /\/api\/tts\/training\/preview/)
  assert.match(panel, /previewEdgeVoice/)
})

test('SettingsPanel 語音分頁整合 TtsTrainingPanel 與套用匯出模型回呼', () => {
  assert.match(settingsPanel, /import TtsTrainingPanel from '\.\/TtsTrainingPanel\.vue'/)
  assert.match(settingsPanel, /<TtsTrainingPanel[\s\S]*@apply-model="handleApplyTrainedTtsModel"/)
  assert.match(settingsPanel, /ttsDraft\.type = 'matcha'/)
})

test('語系檔皆包含 ttsTraining 本地化鍵值', () => {
  for (const [name, content] of [['zh-TW', zhTw], ['zh-CN', zhCn], ['en-US', enUs]]) {
    assert.match(content, /ttsTraining:\s*\{/, `${name} missing ttsTraining locale section`)
    assert.match(content, /exportDoneNotice:/, `${name} missing exportDoneNotice`)
  }
})

test('TtsTrainingPanel 同步穩定預設配方並於步驟 4 提供 WiSE-FT α 控制', () => {
  assert.match(panel, /min_asr_sim:\s*0\.85\b/)
  assert.match(panel, /epochs:\s*10\b/)
  assert.match(panel, /batch_size:\s*16\b/)
  assert.match(panel, /lr:\s*0\.00002\b/)
  assert.match(panel, /pad_silence_ms:\s*0\b/)
  assert.match(panel, /decoder_anchor:\s*0\.02\b/)
  assert.match(panel, /non_cjk_mu_anchor:\s*0\.5\b/)
  assert.match(panel, /dur_anchor:\s*0(?:\.0)?\b/)
  assert.match(panel, /dur_min_frames:\s*4(?:\.0)?\b/)
  assert.match(panel, /dur_max_frames:\s*28(?:\.0)?\b/)
  assert.match(panel, /num_ode_steps:\s*3\b/)
  assert.match(panel, /base_soup_alpha:\s*0\.65\b/)

  // Step 4 concise WiSE-FT α numeric input and hint
  assert.match(panel, /基座權重穩定融合比例\s*\(WiSE-FT α\)/)
  assert.match(panel, /v-model\.number="config\.base_soup_alpha"/)
  assert.match(panel, /min="0\.5"[\s\S]*max="1(?:\.0)?"[\s\S]*step="0\.05"/)
  assert.match(panel, /0\.65.*台灣.*穩定|穩定.*0\.65/)
})
