import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const greetingTabSource = readFileSync(
  resolve('src/components/settings/GreetingSettingsTab.vue'),
  'utf8',
)
const settingsPanelSource = readFileSync(
  resolve('src/components/SettingsPanel.vue'),
  'utf8',
)
const appSource = readFileSync(
  resolve('src/App.vue'),
  'utf8',
)
const proximityPreviewSource = readFileSync(
  resolve('src/components/ProximityPreviewPanel.vue'),
  'utf8',
)
const proximitySource = readFileSync(
  resolve('src/components/ProximitySettings.vue'),
  'utf8',
)

test('SettingsPanel 知識庫與擴充能力頁籤與即時演播控制台整合靠近偵測設定與即時示意圖預覽', () => {
  assert.match(settingsPanelSource, /id:\s*'proximity'/)
  assert.match(settingsPanelSource, /靠近偵測（YOLO）/)
  assert.match(settingsPanelSource, /import ProximitySettings from '\.\/ProximitySettings\.vue'/)
  assert.match(settingsPanelSource, /<ProximitySettings[\s\S]*:active="activeSettingsTab === 'knowledge' && activeSubTabs\.knowledge === 'proximity'"/)
  assert.doesNotMatch(greetingTabSource, /ProximitySettings/)
  assert.match(appSource, /import ProximityPreviewPanel from '\.\/components\/ProximityPreviewPanel\.vue'/)
  assert.match(appSource, /btnToggleProximityPreview/)
  assert.match(proximityPreviewSource, /\/api\/proximity\/preview\.jpg/)
  assert.match(proximitySource, /人物靠近自動打招呼/)
  assert.match(proximitySource, /觸發距離（公尺）/)
  assert.match(proximitySource, /離開重設距離（公尺）/)
  assert.match(proximitySource, /停留確認秒數/)
  assert.match(proximitySource, /無人重設秒數/)
  assert.match(proximitySource, /冷卻秒數/)
  assert.match(proximitySource, /偵測取樣 FPS/)
  assert.match(proximitySource, /偵測信心門檻/)
  assert.match(proximitySource, /leave_distance_m/)
  assert.match(proximitySource, /dwell_seconds/)
  assert.match(proximitySource, /absent_reset_seconds/)
  assert.match(proximitySource, /poll_fps/)
  assert.match(proximitySource, /confidence/)
  assert.match(proximitySource, /\/api\/proximity/)
})

test('stage.html 預設隱藏語言遮罩、提供玻璃選語視窗與右上角語言圖示下拉選單', () => {
  const stageHtml = readFileSync(resolve('stage.html'), 'utf8')
  assert.match(stageHtml, /<div class="veil" id="veil" hidden>/)
  assert.match(stageHtml, /id="stageLocaleBtn"/)
  assert.match(stageHtml, /id="stageLocaleMenu"/)
  assert.match(stageHtml, /id="proximityLangModal"/)
  assert.match(stageHtml, /proximityWaiting/)
  assert.match(stageHtml, /syncProximityMode/)
  assert.match(stageHtml, /ev\.type === 'proximity_greet'/)
  assert.match(stageHtml, /type:'proximity_locale_select'/)
  assert.match(stageHtml, />中文</)
  assert.match(stageHtml, />English</)
  assert.match(stageHtml, />日本語</)
  assert.match(stageHtml, />한국어</)
  assert.doesNotMatch(stageHtml, /scene-record-controls/)
  assert.doesNotMatch(stageHtml, /installSceneRecording/)
  assert.doesNotMatch(stageHtml, /id="boardReopen"/)
  assert.match(stageHtml, /enableMicrophone\(\)/)
})
