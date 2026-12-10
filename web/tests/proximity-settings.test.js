import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const systemPrefsSource = readFileSync(
  resolve('src/components/settings/SystemPrefsTab.vue'),
  'utf8',
)
const proximitySource = readFileSync(
  resolve('src/components/ProximitySettings.vue'),
  'utf8',
)

test('SystemPrefsTab 整合 ProximitySettings 並提供靠近偵測控制與 /api/proximity 呼叫', () => {
  assert.match(systemPrefsSource, /import ProximitySettings from '\.\.\/ProximitySettings\.vue'/)
  assert.match(systemPrefsSource, /<ProximitySettings\s+:active="active"\s*\/>/)
  assert.match(proximitySource, /人物靠近自動打招呼/)
  assert.match(proximitySource, /觸發距離（公尺）/)
  assert.match(proximitySource, /冷卻秒數/)
  assert.match(proximitySource, /\/api\/proximity/)
})
