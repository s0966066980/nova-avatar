import assert from 'node:assert/strict'
import test from 'node:test'
import { settingsPanelSource as panel } from './helpers/settingsPanelSource.js'

test('STT 預熱期間顯示可存取的不確定進度條', () => {
  assert.match(panel, /v-if="applyingStt"[\s\S]*class="stt-prewarm-progress"/)
  assert.match(panel, /role="progressbar"/)
  assert.match(panel, /prewarmProgressLabel/)
  assert.match(panel, /prewarmProgressHint/)
  assert.match(panel, /progress-fill-indeterminate/)
})

test('STT 預熱進度尊重減少動態效果偏好', () => {
  assert.match(panel, /@media \(prefers-reduced-motion: reduce\)[\s\S]*progress-fill-indeterminate/)
})
