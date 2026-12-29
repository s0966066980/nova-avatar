import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import test from 'node:test'

test('互動對話不再使用瀏覽器 Web Speech API', () => {
  const appSource = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')

  assert.doesNotMatch(
    appSource,
    /useSpeechRecognition|MediaRecorder|rmsSpeechEndpointer/,
    'App 的互動麥克風應統一走 WebRTC / Silero / STT'
  )
})

test('舊版瀏覽器 Web Speech composable 與孤立元件已移除', () => {
  assert.equal(
    existsSync(new URL('../src/composables/useSpeechRecognition.js', import.meta.url)),
    false,
    'useSpeechRecognition.js 應已移除'
  )
  for (const rel of [
    '../src/components/VoiceRecorder.vue',
    '../src/components/InteractionPanel.vue',
    '../src/components/VideoPlayer.vue',
  ]) {
    assert.equal(existsSync(new URL(rel, import.meta.url)), false, `${rel} 應已移除`)
  }
})
