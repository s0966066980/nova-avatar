import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import test from 'node:test'

const panel = [
  readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8'),
  readFileSync(new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url), 'utf8')
].join('\n')
const app = readFileSync(
  new URL('../src/App.vue', import.meta.url),
  'utf8'
)
const runtimeSettings = [
  readFileSync(new URL('../src/composables/useRuntimeSettings.js', import.meta.url), 'utf8'),
  readFileSync(new URL('../src/composables/settings/useSpeechSettings.js', import.meta.url), 'utf8')
].join('\n')

test('STT 預熱期間顯示可存取的不確定進度條', () => {
  assert.match(panel, /v-if="applyingStt"[\s\S]*class="stt-prewarm-progress"/)
  assert.match(panel, /role="progressbar"/)
  assert.match(panel, /prewarmProgressLabel/)
  assert.match(panel, /prewarmProgressHint/)
  assert.doesNotMatch(panel, /speech\.stt\.local_model_ready/)
  assert.doesNotMatch(panel, /localPrewarmProgressHint/)
  assert.match(panel, /progress-fill-indeterminate/)
})

test('STT 預熱進度尊重減少動態效果偏好', () => {
  assert.match(panel, /@media \(prefers-reduced-motion: reduce\)[\s\S]*progress-fill-indeterminate/)
})

test('已移除 Wav2Lip、FunASR 與 zh-CN 語系檔', () => {
  assert.doesNotMatch(panel, /selectedEngine === 'wav2lip'/)
  assert.doesNotMatch(panel, /sttDraft\.type === 'funasr'/)
  assert.doesNotMatch(panel, /output_script/)
  assert.doesNotMatch(runtimeSettings, /funasr/i)
  assert.doesNotMatch(runtimeSettings, /wav2lip/i)
  assert.equal(existsSync(new URL('../src/locales/zh-CN.js', import.meta.url)), false)
  assert.equal(existsSync(new URL('../src/locales/zh-TW.js', import.meta.url)), true)
  assert.equal(existsSync(new URL('../src/locales/en-US.js', import.meta.url)), true)
})

test('語音活動與辨識提供四語 STT 辨識語言與資料驅動四語 TTS 聲線設定', () => {
  assert.match(panel, /id="stt-language"[\s\S]*v-model="sttDraft\.language"/)
  assert.match(panel, /<option value="auto">/)
  assert.match(panel, /<option value="en">English \(en\)<\/option>/)
  assert.match(panel, /<option value="ja">日本語 \(ja\)<\/option>/)
  assert.match(panel, /<option value="ko">한국어 \(ko\)<\/option>/)
  assert.match(panel, /v-for="row in ttsLocaleVoiceRows"/)
  assert.match(panel, /v-model="ttsDraft\[row\.draftModelField\]"/)
  assert.match(runtimeSettings, /中文語音設定 \(zh-TW\)/)
  assert.match(runtimeSettings, /英文語音設定 \(en-US\)/)
  assert.match(runtimeSettings, /日文語音設定 \(ja-JP\)/)
  assert.match(runtimeSettings, /韓文語音設定 \(ko-KR\)/)
})

test('頂部導航列不顯示 v2.0 版本號且系統設定左側欄不顯示模型徽章字樣', () => {
  assert.doesNotMatch(app, /nav-version-pill/)
  assert.doesNotMatch(app, />v2\.0</)
  const tabsBlock = panel.match(/const settingsTabs = computed\(\(\) => \[[\s\S]*?\]\)/)
  assert.ok(tabsBlock, 'settingsTabs definition should exist')
  assert.doesNotMatch(tabsBlock[0], /badge:/)
})
