// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { h } from 'vue'
import { all, button, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'
import { applyPendingSettings, pendingSettings } from '../src/composables/settings/settingsApi.js'
import { applyAvatarSnapshot } from '../src/composables/settings/useAvatarSettings.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const AvatarSettingsTab = await loadComponent(
  new URL('../src/components/settings/AvatarSettingsTab.vue', import.meta.url),
  {
    '../../composables/useI18n': { useI18n: () => ({ t: (key) => key }) },
    '../../composables/useRuntimeSettings': { useRuntimeSettings },
    './MusetalkWeightsPanel.vue': { default: { setup: () => () => h('div') } }
  }
)

const LlmSettingsTab = await loadComponent(
  new URL('../src/components/settings/LlmSettingsTab.vue', import.meta.url),
  {
    '../../composables/useI18n': { useI18n: () => ({ t: (key) => key }) },
    '../../composables/useRuntimeSettings': { useRuntimeSettings },
    '../../storageKeys.js': { STORAGE_KEYS: { editorHeights: 'nova.test.heights' } }
  }
)

const SpeechSettingsTab = await loadComponent(
  new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url),
  {
    '../../composables/useI18n': { useI18n: () => ({ t: (key) => key }) },
    '../../composables/useRuntimeSettings': { useRuntimeSettings },
    '../SpeechPathField.vue': { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } },
    '../../remoteAccess.js': { speechPathPickerState: () => ({ visible: false, disabled: false, reason: '' }) }
  }
)

const settingsPanelSource = readFileSync(new URL('../src/components/SettingsPanel.vue', import.meta.url), 'utf8')

const mockDeferred202 = (label, data) => ({
  ok: true,
  status: 202,
  json: async () => ({
    code: 0,
    pending: true,
    msg: '設定已儲存，待控制台與舞台皆斷線後套用',
    pending_settings: { items: [label], error: '' },
    data
  })
})

const resetPending = () => {
  applyPendingSettings({ items: [], error: '' })
}

test('loadRuntimeSettings 會載入 pending_settings', async (t) => {
  resetPending()
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url) => {
    if (url === '/api/settings') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            llm: { provider: 'ollama', model: 'qwen', assistant_profile: {} },
            stage: {},
            avatar: { type: 'musetalk', avatar_id: 'a1', face_detectors: [], musetalk_weights: { active: '', items: [], archived: [] } },
            video: { max_height: 0, height_options: [720, 0] },
            avatar_quality: {},
            engines: [],
            characters: [],
            vad: { enabled: true, type: 'silero', threshold: 0.5, aggressiveness: 2, min_silence_ms: 500, asr_mode: 'server' },
            speech: { stt: { type: 'whisper', model_size: 'base', language: 'zh', device: 'auto' }, tts: { type: 'edgetts' } },
            pending_settings: { items: ['對話模型', 'MuseTalk 權重'], error: '' }
          }
        })
      }
    }
    return { ok: true, status: 200, json: async () => ({ code: 0, data: {} }) }
  }
  t.after(() => {
    globalThis.fetch = originalFetch
    resetPending()
  })

  const { loadRuntimeSettings } = useRuntimeSettings()
  await loadRuntimeSettings({ includeReplyRules: false })
  assert.deepEqual(pendingSettings.items, ['對話模型', 'MuseTalk 權重'])
  assert.equal(pendingSettings.error, '')
})

test('HTTP 202 在全部 5 個資源儲存流程中都會更新 pendingSettings 並回傳 pending: true', async (t) => {
  resetPending()
  const originalFetch = globalThis.fetch
  const handlers = {
    '/api/avatar/musetalk/weights': () => mockDeferred202('MuseTalk 權重', { active: '', items: [], archived: [] }),
    '/api/avatar': () => mockDeferred202('數位人引擎', { type: 'musetalk', avatar_id: 'old' }),
    '/api/llm/model': () => mockDeferred202('對話模型', { provider: 'ollama', model: 'old-model' }),
    '/api/vad': () => mockDeferred202('收音設定', { enabled: true, type: 'silero', threshold: 0.5, aggressiveness: 2, min_silence_ms: 500, asr_mode: 'server' }),
    '/api/speech/stt': () => mockDeferred202('語音辨識', { type: 'whisper', model_size: 'base', language: 'zh', device: 'auto' })
  }
  globalThis.fetch = async (url) => handlers[url]()
  t.after(() => {
    globalThis.fetch = originalFetch
    resetPending()
  })

  const rt = useRuntimeSettings()

  const r1 = await rt.applyMusetalkWeights('anime_v1')
  assert.equal(r1.pending, true)
  assert.deepEqual(pendingSettings.items, ['MuseTalk 權重'])

  const r2 = await rt.applyAvatar('musetalk', 'new_char')
  assert.equal(r2.pending, true)
  assert.deepEqual(pendingSettings.items, ['數位人引擎'])

  const r3 = await rt.applyLlmModel('new-model', 'ollama', 120, 8)
  assert.equal(r3.pending, true)
  assert.deepEqual(pendingSettings.items, ['對話模型'])

  const r4 = await rt.applyVadSettings()
  assert.equal(r4.pending, true)
  assert.deepEqual(pendingSettings.items, ['收音設定'])

  const r5 = await rt.applySttSettings()
  assert.equal(r5.pending, true)
  assert.deepEqual(pendingSettings.items, ['語音辨識'])
})

test('UI 收到 HTTP 202 時顯示 info 通知且不會跳出斷線確認提示', async (t) => {
  resetPending()
  const originalFetch = globalThis.fetch
  const notes = []
  const confirms = []
  const readyEvents = []

  globalThis.fetch = async (url) => {
    if (url === '/api/avatar') {
      return mockDeferred202('數位人引擎', { type: 'musetalk', avatar_id: 'old' })
    }
    if (url === '/api/llm/model') {
      return mockDeferred202('對話模型', { provider: 'ollama', model: 'old-model' })
    }
    if (url === '/api/vad') {
      return mockDeferred202('收音設定', { enabled: true, type: 'silero', threshold: 0.5, aggressiveness: 2, min_silence_ms: 500, asr_mode: 'server' })
    }
    if (url === '/api/speech/stt') {
      return mockDeferred202('語音辨識', { type: 'whisper', model_size: 'base', language: 'zh', device: 'auto' })
    }
    throw new Error(`unexpected url ${url}`)
  }

  applyAvatarSnapshot({
    avatar: { type: 'musetalk', avatar_id: 'old', face_detectors: [], musetalk_weights: { active: '', items: [], archived: [] } },
    video: { max_height: 0, height_options: [720, 0] },
    avatar_quality: {},
    engines: [{ id: 'musetalk', available: true }],
    characters: [
      { id: 'old', type: 'musetalk', label: 'Old' },
      { id: 'new_char', type: 'musetalk', label: 'New' }
    ]
  })

  const rt = useRuntimeSettings()
  rt.selectedAvatarId.value = 'new_char'
  rt.selectedLlm.value = 'new-model'
  rt.sttDraft.model_size = 'small'

  const avatarView = mount(AvatarSettingsTab, {
    active: true,
    isConnected: true,
    onNotification: (n) => notes.push(n),
    onRequestConfirm: (c) => confirms.push(c),
    onAvatarReady: (e) => readyEvents.push(e)
  })
  const llmView = mount(LlmSettingsTab, {
    active: true,
    subTab: 'model',
    onNotification: (n) => notes.push(n)
  })
  const speechView = mount(SpeechSettingsTab, {
    active: true,
    subTab: 'vad',
    isConnected: true,
    onNotification: (n) => notes.push(n),
    onRequestConfirm: (c) => confirms.push(c)
  })
  t.after(() => {
    avatarView.unmount()
    llmView.unmount()
    speechView.unmount()
    globalThis.fetch = originalFetch
    resetPending()
  })
  await settle()

  await button(avatarView.root, '切換角色').props.onClick()
  await settle()
  await button(llmView.root, '套用模型').props.onClick()
  await settle()
  await button(speechView.root, '套用 VAD').props.onClick()
  await settle()
  await button(speechView.root, '套用 STT').props.onClick()
  await settle()

  assert.equal(confirms.length, 0, 'deferred saves must not show disconnect confirmation')
  assert.equal(readyEvents.length, 0, 'deferred avatar save must not emit avatar-ready')
  assert.equal(notes.length, 4)
  assert.deepEqual(notes.map((n) => n.type), ['info', 'info', 'info', 'info'])
  for (const note of notes) {
    assert.match(note.message, /斷線後套用/)
  }
})

test('SettingsPanel 包含 weights 子分頁、pending_settings 橫幅與權重確認對話框', () => {
  assert.match(settingsPanelSource, /id:\s*'weights',\s*label:\s*'MuseTalk 權重',\s*icon:\s*'bi bi-cpu'/)
  assert.match(settingsPanelSource, /weights:\s*\['avatar-stage',\s*'weights'\]/)
  assert.doesNotMatch(settingsPanelSource, /prerecorded/i)
  assert.match(settingsPanelSource, /pendingSettings\.items\.length/)
  assert.match(settingsPanelSource, /pendingSettings\.error/)
  assert.match(settingsPanelSource, /<MusetalkWeightsPanel/)
  assert.match(settingsPanelSource, /delete-weights/)
  assert.match(settingsPanelSource, /purge-weights/)
})
