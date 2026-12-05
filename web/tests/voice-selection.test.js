// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { h, reactive } from 'vue'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'
import {
  switchTtsEngine, ttsVoiceProblem, voiceSourceOf
} from '../src/voiceSelection.js'

// The server's engine catalog says what each engine's voice is chosen from.
const engines = [
  { id: 'edgetts', voice_source: 'edge_voice' }
]

test('引擎目錄宣告聲音來源；未知引擎或沒有目錄時視為 Edge 聲線', () => {
  assert.equal(voiceSourceOf([...engines, { id: 'googletts', voice_source: 'google_voice' }], 'googletts'), 'google_voice')
  assert.equal(voiceSourceOf(engines, 'unknown'), 'edge_voice', '未知引擎視為 Edge 聲線')
  assert.equal(voiceSourceOf(undefined, 'googletts'), 'edge_voice', '沒有目錄時不猜引擎名稱')
})

function runtimeStub() {
  const calls = []
  const speech = reactive({ tts: { engines: engines.map(item => ({ ...item, label: item.id })), edge_voices: [] } })
  return { calls, stub: { speech } }
}

async function loadEditor(stub) {
  return loadComponent(new URL('../src/components/AvatarProfileEditor.vue', import.meta.url), {
    '../composables/useRuntimeSettings': { useRuntimeSettings: () => stub },
    './KnowledgeSettings.vue': { default: { setup: () => () => h('div') } }
  })
}

function editorProfile(tts) {
  return reactive({ id: 'main', name: '接待員', engine: 'musetalk', avatar_id: 'a',
    assistant_profile: { assistant_name: '', system_prompt: '', restriction_prompt: '', forbidden_self_names: [], output_locale: 'zh-TW', enforce_output_locale: true }, llm: { endpoint: '', model: '' },
    reply_rules: {}, rag: {}, tools: { weather: false },
    tts: { voice_en_us: 'en-US-JennyNeural', ...tts } })
}

function previewStub() {
  const { calls, stub } = runtimeStub()
  const pending = []
  stub.previewProfileVoice = tts => {
    calls.push(['preview', { ...tts }])
    return new Promise((resolve, reject) => pending.push({ resolve, reject }))
  }
  return { calls, stub, pending }
}

test('設定檔編輯器試聽：以目前未儲存的 Edge 聲線合成，完成後自動播放，換聲線後舊樣本失效', async t => {
  const { calls, stub, pending } = previewStub()
  stub.speech.tts.edge_voices = [
    { id: 'zh-TW-HsiaoChenNeural', name: 'HsiaoChen' },
    { id: 'zh-TW-YunJheNeural', name: 'YunJhe' }
  ]
  const Editor = await loadEditor(stub)
  const profile = editorProfile({ type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural' })
  const view = mount(Editor, { modelValue: profile, initialSection: 'voice' })
  t.after(() => view.unmount())
  await settle()
  const preview = () => button(view.root, '試聽此設定檔的聲音')
  preview().props.onClick()
  await settle()
  assert.match(textContent(view.root), /合成試聽句中/)
  assert.equal(preview().props.disabled, true, '試聽進行中不可重複送出')
  assert.deepEqual(calls.find(c => c[0] === 'preview')[1], { ...profile.tts })
  pending[0].resolve('data:audio/wav;base64,AAAA')
  await settle()
  const audio = all(view.root, n => n.type === 'audio')
  assert.equal(audio.length, 1)
  assert.equal(audio[0].props.src, 'data:audio/wav;base64,AAAA')
  assert.ok(audio[0].props.autoplay !== undefined && audio[0].props.autoplay !== false, '合成完成後自動播放')

  profile.tts.ref_file = 'zh-TW-YunJheNeural'
  await settle()
  assert.equal(all(view.root, n => n.type === 'audio').length, 0)
})

test('設定檔編輯器試聽：失敗時顯示伺服器原因', async t => {
  const { calls, stub, pending } = previewStub()
  stub.speech.tts.edge_voices = [
    { id: 'zh-TW-HsiaoChenNeural', name: 'HsiaoChen' },
    { id: 'zh-TW-YunJheNeural', name: 'YunJhe' }
  ]
  const Editor = await loadEditor(stub)
  const profile = editorProfile({ type: 'edgetts', ref_file: 'zh-CN-XiaoxiaoNeural' })
  const view = mount(Editor, { modelValue: profile, initialSection: 'voice' })
  t.after(() => view.unmount())
  await settle()
  const label = all(view.root, n => n.type === 'label' && textContent(n).startsWith('聲線（台灣華語）'))[0]
  const select = all(label, n => n.type === 'select')[0]
  assert.deepEqual(all(select, n => n.type === 'option').map(n => n.props.value),
    ['', 'zh-TW-HsiaoChenNeural', 'zh-TW-YunJheNeural', 'zh-CN-XiaoxiaoNeural'])
  assert.equal(profile.tts.ref_file, 'zh-CN-XiaoxiaoNeural')
  select.props.onChange({ target: { value: 'zh-TW-YunJheNeural' } })
  await settle()
  button(view.root, '試聽此設定檔的聲音').props.onClick()
  await settle()
  assert.match(textContent(view.root), /合成試聽句中/)
  assert.equal(calls.find(c => c[0] === 'preview')[1].ref_file, 'zh-TW-YunJheNeural')
  pending[0].reject(new Error('TTS 連線或試聽失敗: offline'))
  await settle()
  const alert = all(view.root, n => n.props.role === 'alert' && textContent(n).includes('offline'))
  assert.equal(alert.length, 1)
  assert.equal(button(view.root, '試聽此設定檔的聲音').props.disabled, false)
})

test('設定檔編輯器：英文聲音從 Edge 清單選擇，保留既有的清單外聲線', async t => {
  const { stub } = runtimeStub()
  stub.speech.tts.edge_english_voices = [
    { id: 'en-US-JennyNeural', label: 'Jenny（美式女聲）' },
    { id: 'en-US-AriaNeural', label: 'Aria（美式女聲）' },
    { id: 'en-US-GuyNeural', label: 'Guy（美式男聲）' }
  ]
  const Editor = await loadEditor(stub)
  const profile = editorProfile({
    type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural', voice_en_us: 'en-GB-SoniaNeural'
  })
  const view = mount(Editor, { modelValue: profile, initialSection: 'voice' })
  t.after(() => view.unmount())
  await settle()
  const label = all(view.root, node => node.type === 'label' && textContent(node).startsWith('英文聲音'))[0]
  const select = all(label, node => node.type === 'select')[0]
  const options = () => all(select, node => node.type === 'option').map(node => node.props.value)
  assert.deepEqual(options(), ['', 'en-US-JennyNeural', 'en-US-AriaNeural', 'en-US-GuyNeural', 'en-GB-SoniaNeural'])
  assert.equal(profile.tts.voice_en_us, 'en-GB-SoniaNeural')

  select.props['onUpdate:modelValue']('en-US-AriaNeural')
  await settle()
  assert.equal(profile.tts.voice_en_us, 'en-US-AriaNeural')
  assert.equal(profile.tts.ref_file, 'zh-TW-HsiaoChenNeural')
  assert.deepEqual(options(), ['', 'en-US-JennyNeural', 'en-US-AriaNeural', 'en-US-GuyNeural'])
})

test('切到 Google Cloud TTS 會帶入預設雙語 Google 聲線與 speaking_rate 1.0，切回 Edge 時重設英文聲線', () => {
  const catalog = [...engines, { id: 'googletts', voice_source: 'google_voice' }]
  const tts = { type: 'edgetts', ref_file: 'zh-TW-HsiaoChenNeural', voice_en_us: 'en-US-JennyNeural' }
  switchTtsEngine(tts, 'googletts', catalog)
  assert.deepEqual(tts, {
    type: 'googletts',
    ref_file: 'cmn-TW-Wavenet-A',
    voice_en_us: 'en-US-Neural2-F',
    speaking_rate: 1.0
  })
  assert.equal(ttsVoiceProblem(tts, catalog), '')
  assert.match(ttsVoiceProblem({ ...tts, speaking_rate: 0.1 }, catalog), /0\.25.*4\.0/)
  assert.match(ttsVoiceProblem({ ...tts, speaking_rate: 4.5 }, catalog), /0\.25.*4\.0/)

  switchTtsEngine(tts, 'edgetts', catalog)
  assert.equal(tts.type, 'edgetts')
  assert.equal(tts.ref_file, 'zh-TW-HsiaoChenNeural')
  assert.equal(tts.voice_en_us, 'en-US-JennyNeural')

  const emptyEn = { type: 'googletts', ref_file: 'cmn-TW-Standard-A', voice_en_us: '' }
  switchTtsEngine(emptyEn, 'edgetts', catalog)
  assert.equal(emptyEn.voice_en_us, 'en-US-JennyNeural')

  const validEdgeEn = { type: 'googletts', ref_file: 'cmn-TW-Standard-A', voice_en_us: 'en-US-AriaNeural' }
  switchTtsEngine(validEdgeEn, 'edgetts', catalog)
  assert.equal(validEdgeEn.voice_en_us, 'en-US-AriaNeural')
})

test('設定檔編輯器：Google Cloud TTS 顯示雙語聲線（含階級與額度停用狀態）、語速控制與精簡憑證／額度提示', async t => {
  const { stub } = runtimeStub()
  stub.speech.tts.engines.push({ id: 'googletts', label: 'Google Cloud TTS (Paid API)', voice_source: 'google_voice' })
  stub.speech.tts.google_voices = [
    { id: 'cmn-TW-Wavenet-A', name: 'cmn-TW-Wavenet-A', gender: 'female', tier: 'wavenet', remaining_pct: 90, blocked: false },
    { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', tier: 'standard', remaining_pct: 3.1, blocked: true }
  ]
  stub.speech.tts.google_english_voices = [
    { id: 'en-US-Neural2-F', name: 'en-US-Neural2-F', gender: 'female', tier: 'neural2', remaining_pct: 15.0, blocked: false },
    { id: 'en-US-Standard-C', name: 'en-US-Standard-C', gender: 'female', tier: 'standard', remaining_pct: 3.1, blocked: true }
  ]
  stub.speech.tts.google_tts_credentials = { ready: false, source: 'none', reason: 'missing' }
  stub.speech.tts.google_tts_quota = {
    allow_overage: false,
    tiers: {
      wavenet: { tier: 'wavenet', free_limit: 4_000_000, used: 400_000, remaining_pct: 90, warning_active: false, hard_stop_active: false, manually_locked: false, blocked: false },
      standard: { tier: 'standard', free_limit: 4_000_000, used: 3_876_000, remaining_pct: 3.1, warning_active: true, hard_stop_active: true, manually_locked: false, blocked: true },
      neural2: { tier: 'neural2', free_limit: 1_000_000, used: 850_000, remaining_pct: 15.0, warning_active: true, hard_stop_active: false, manually_locked: false, blocked: false }
    }
  }
  const Editor = await loadEditor(stub)
  const profile = editorProfile({ type: 'googletts', ref_file: 'cmn-TW-Wavenet-A', voice_en_us: 'en-US-Neural2-F', speaking_rate: 1.0 })
  const view = mount(Editor, { modelValue: profile, initialSection: 'voice' })
  t.after(() => view.unmount())
  await settle()

  const text = textContent(view.root)
  assert.match(text, /憑證尚未就緒/)
  assert.match(text, /免費額度剩餘不足 20%|部分聲線階級已達 5%/)

  const zhSelect = all(all(view.root, n => n.type === 'label' && textContent(n).startsWith('聲線（Google Cloud'))[0], n => n.type === 'select')[0]
  const zhOptions = all(zhSelect, n => n.type === 'option').filter(n => n.props.value)
  assert.match(textContent(zhOptions[0]), /cmn-TW-Wavenet-A.*wavenet.*90\.0%/)
  assert.equal(Boolean(zhOptions[0].props.disabled), false)
  assert.match(textContent(zhOptions[1]), /cmn-TW-Standard-A.*standard.*3\.1%.*已停用/)
  assert.equal(Boolean(zhOptions[1].props.disabled), true)

  const enSelect = all(all(view.root, n => n.type === 'label' && textContent(n).startsWith('英文聲音'))[0], n => n.type === 'select')[0]
  const enOptions = all(enSelect, n => n.type === 'option').filter(n => n.props.value)
  assert.match(textContent(enOptions[0]), /en-US-Neural2-F.*neural2.*15\.0%/)
  assert.equal(Boolean(enOptions[1].props.disabled), true)

  const rateInput = all(view.root, n => n.type === 'input' && n.props.id === 'profile-tts-speaking-rate')[0]
  assert.ok(rateInput, 'Google TTS 應顯示 speaking_rate 語速輸入欄')
  assert.equal(Number(rateInput.props.min), 0.25)
  assert.equal(Number(rateInput.props.max), 4.0)
  rateInput.props.onInput({ target: { value: '1.25' } })
  await settle()
  assert.equal(profile.tts.speaking_rate, 1.25)
})
