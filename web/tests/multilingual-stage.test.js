// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'
import {
  STAGE_LOCALES,
  normalizeStageLocale,
  stageErrorGuidance,
  stageExportFailed,
  stageExportProgress,
  stageItemCount,
  stageText,
} from '../src/stageLocale.js'

const REQUIRED_LOCALES = ['zh-TW', 'en-US', 'ja-JP', 'ko-KR']

const CRITICAL_ERROR_CODES = [
  'context_capacity',
  'pipeline_error',
  'voice_unavailable',
  'english_requires_whisper',
  'english_requires_edge_tts',
  'locale_requires_whisper',
  'locale_requires_edge_tts',
  'google_credentials_not_ready',
  'llm_rate_limit',
  'llm_auth_error',
  'llm_model_not_found',
  'mic_permission_denied',
  'mic_insecure_context',
  'mic_unavailable',
  'speech_too_short',
  'audio_too_quiet',
  'empty_transcript',
  'transcript_low_confidence',
  'transcript_invalid_confidence',
  'unsupported_file',
  'page_limit',
  'invalid_pages',
  'file_size',
  'reference_limit',
  'encrypted_pdf',
  'session_quota',
  'pixel_limit',
  'analysis_capacity',
  'analysis_unreadable',
  'vision_unavailable',
  'prompt_send_failed',
  'tts_error',
  'playback_error',
]

const STAGE_UI_KEYS = [
  '數字人舞台',
  '選擇語言即可進入，瀏覽器會詢問麥克風權限。',
  '準備中',
  '收音',
  '回答看板',
  '關閉看板',
  '展開看板',
  '收合看板',
  '連線中',
  '自動收音',
  '自動收音・已暫停',
  '按鍵收音',
  '點一下插話',
  '已暫停收音，點一下恢復',
  '直接說話',
  '放開送出',
  '按住說話',
  '預覽',
  '重試',
  '重新連線',
  '正在建立與數字人的即時通道。',
  '連線中斷',
  '與數字人的通道已斷開。',
  '點擊開啟聲音',
  '正在切換語系…',
  '語系切換失敗，已保留原設定',
  '推薦提問',
  '舞台語系',
  '啟用麥克風',
]

test('STAGE_LOCALES 定義四種標準語系且 normalizeStageLocale 正規化未知語系為 zh-TW', () => {
  assert.deepEqual(
    STAGE_LOCALES.map((item) => item.code),
    REQUIRED_LOCALES
  )
  assert.deepEqual(
    STAGE_LOCALES.map((item) => item.label),
    ['繁體中文', 'English', '日本語', '한국어']
  )
  for (const code of REQUIRED_LOCALES) {
    assert.equal(normalizeStageLocale(code), code)
  }
  assert.equal(normalizeStageLocale('fr-FR'), 'zh-TW')
  assert.equal(normalizeStageLocale(''), 'zh-TW')
})

const SAME_SCRIPT_IN_JA = new Set(['準備中'])

test('stageLocale.js 提供完整四語 UI 字串與關鍵錯誤碼翻譯且無缺漏', () => {
  for (const key of STAGE_UI_KEYS) {
    const outputs = new Set(REQUIRED_LOCALES.map((locale) => stageText(key, locale)))
    const expectedMin = SAME_SCRIPT_IN_JA.has(key) ? 3 : 4
    assert.ok(outputs.size >= expectedMin, `UI key "${key}" should have at least ${expectedMin} distinct translations`)
    for (const locale of REQUIRED_LOCALES) {
      const translated = stageText(key, locale)
      assert.ok(translated && translated.trim().length > 0, `Empty translation for "${key}" in ${locale}`)
      if (locale === 'ko-KR' || (locale === 'ja-JP' && !SAME_SCRIPT_IN_JA.has(key))) {
        assert.notEqual(translated, key, `"${key}" in ${locale} must not fall back to zh-TW`)
      }
    }
  }

  for (const code of CRITICAL_ERROR_CODES) {
    for (const locale of REQUIRED_LOCALES) {
      const guidance = stageErrorGuidance(code, locale)
      assert.ok(guidance.message && guidance.message !== code, `Error "${code}" missing message in ${locale}`)
      assert.ok(guidance.actionLabel && guidance.actionLabel.trim().length > 0, `Error "${code}" missing actionLabel in ${locale}`)
    }
    assert.notEqual(
      stageErrorGuidance(code, 'ja-JP').message,
      stageErrorGuidance(code, 'zh-TW').message,
      `Error "${code}" in ja-JP must not fall back to zh-TW`
    )
    assert.notEqual(
      stageErrorGuidance(code, 'ko-KR').message,
      stageErrorGuidance(code, 'zh-TW').message,
      `Error "${code}" in ko-KR must not fall back to zh-TW`
    )
  }
})

test('stageItemCount 依四種語系格式化看板項目數量', () => {
  assert.equal(stageItemCount(0, 'zh-TW'), '0 項')
  assert.equal(stageItemCount(1, 'en-US'), '1 item')
  assert.equal(stageItemCount(3, 'en-US'), '3 items')
  assert.equal(stageItemCount(2, 'ja-JP'), '2 件')
  assert.equal(stageItemCount(2, 'ko-KR'), '2개')
})

const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
const stageScript = stageHtml.match(/<script type="module">([\s\S]*?)<\/script>/)?.[1] || ''

function stageMultilingualHarness() {
  const elements = new Map()
  const entryButtons = REQUIRED_LOCALES.map((code) => ({
    dataset: { locale: code },
    onclick: null,
  }))
  const makeNode = (id = '', tagName = 'div') => {
    const handlers = new Map()
    return {
      id,
      tagName,
      hidden: id === 'audioUnlock' || id === 'recommendedPrompts' || id === 'stageNotice' || id === 'stageNoticeAction',
      disabled: id === 'mic',
      value: id === 'stageLocale' ? 'zh-TW' : '',
      muted: false,
      volume: 1,
      paused: true,
      srcObject: null,
      dataset: {},
      attributes: {},
      style: { setProperty() {} },
      className: '',
      classList: { add() {}, remove() {}, toggle() {} },
      children: [],
      textContent: '',
      appendChild(child) { this.children.push(child); return child },
      append(...items) { this.children.push(...items) },
      clientWidth: 360,
      clientHeight: 640,
      addEventListener(type, handler) { handlers.set(type, handler) },
      dispatch(type) { handlers.get(type)?.({ preventDefault() {} }) },
      setAttribute(k, v) { this.attributes[k] = String(v) },
      querySelectorAll(sel) {
        if (id === 'entryLanguages' && sel === '[data-locale]') return entryButtons
        return []
      },
      async play() { this.paused = false },
    }
  }
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, makeNode(id))
    return elements.get(id)
  }

  let channel = null
  let peer = null
  const sentMessages = []
  const offers = []
  const docLang = { lang: 'zh-TW' }

  class Peer {
    constructor() { this.connectionState = 'new'; peer = this }
    createDataChannel() {
      channel = {
        readyState: 'open',
        send(payload) { sentMessages.push(JSON.parse(payload)) },
        close() {},
      }
      return channel
    }
    addTrack() {}
    addTransceiver() {}
    getTransceivers() { return [{ receiver: { track: { kind: 'audio' } }, sender: { replaceTrack: async () => {} } }] }
    async createOffer() { return { sdp: 'offer', type: 'offer' } }
    async setLocalDescription(v) { this.localDescription = v }
    async setRemoteDescription() {}
    close() {}
  }

  let composerStateRef = null
  const context = {
    STAGE_LOCALES, normalizeStageLocale, stageText, stageItemCount, stageErrorGuidance,
    stageExportProgress, stageExportFailed,
    newClientId: () => 'stage-ml-test',
    releaseSession: async () => {},
    avatarIsReady: async () => true,
    downloadMedia: async () => {},
    configureReplyPlayout: () => () => {},
    mountPresentation: () => {},
    presentationPlayer: () => ({ dispose() {}, receive() {} }),
    exportSceneRecording: async () => ({}),
    document: {
      getElementById: (id) => id === 'scene-record-controls' ? null : element(id),
      createElement: (tag) => makeNode('', tag),
      documentElement: {
        setAttribute(k, v) { if (k === 'lang') docLang.lang = String(v) },
      },
      title: '',
    },
    window: { ResizeObserver: null, isSecureContext: true },
    isSecureContext: true,
    navigator: { mediaDevices: { getUserMedia: async () => ({ getAudioTracks: () => [{ enabled: true, stop() {} }], getTracks: () => [] }) } },
    RTCPeerConnection: Peer,
    RTCSessionDescription: class { constructor(v) { Object.assign(this, v) } },
    MediaStream: class { getTracks() { return [] } addTrack() {} },
    StageCaptionWindow: class {},
    StageCaptionView: class {
      constructor({ container }) { this.container = container }
      append(text) { this.container.textContent += text }
      clear() { this.container.textContent = '' }
      destroy() {}
    },
    shouldFadeStageReply: () => false,
    boardReopenPresentation: () => ({ icon: '▣', label: '展開看板', compact: false }),
    placeStageCaption: () => ({ x: 50, y: 90, width: 100 }),
    previewScale: () => 1,
    STAGE_CAPTION_RATIO: 0.2,
    STAGE_BOARD_PREVIEW_ITEMS: [],
    STAGE_BOARD_PREVIEW_TITLE: '',
    placeStageBoard: () => ({ left: 0, top: 0, width: 200, height: 200, maxHeight: 200, maxWidth: 200, inset: 12, captionH: 100 }),
    composerSettings: () => ({}),
    DEFAULT_STAGE_CAPTION_MAX_CHARS: 120,
    createApp: () => ({ mount() {} }),
    h: () => ({}),
    reactive: (obj) => { composerStateRef = obj; return obj },
    AudioContext: class { resume() { return Promise.resolve() } },
    fetch: async (url, options = {}) => {
      if (url === '/api/vad') return { ok: true, json: async () => ({ code: 0, data: { enabled: true, asr_mode: 'server' } }) }
      if (url === '/api/stage/settings') return { ok: true, json: async () => ({ code: 0, data: { welcome_text: '自訂歡迎詞', welcome_speak: false } }) }
      if (url === '/offer') {
        offers.push(JSON.parse(options.body))
        return { ok: true, json: async () => ({ sdp: 'ans', type: 'answer', sessionid: 42 }) }
      }
      return { ok: true, json: async () => ({ code: 0, data: {} }) }
    },
    setTimeout, clearTimeout, setInterval: () => 0, clearInterval, queueMicrotask, console,
    addEventListener() {},
  }
  const runnable = stageScript.replace(/import\s+[\s\S]*?from\s+['"][^'"]+['"];?/g, '')
  vm.runInNewContext(runnable, context)
  return {
    element, entryButtons, sentMessages, offers, docLang,
    getComposerLocale: () => composerStateRef?.locale,
    getChannel: () => channel,
    markConnected: () => {
      if (peer) {
        peer.connectionState = 'connected'
        peer.onconnectionstatechange?.()
      }
      channel?.onopen?.()
    },
  }
}

test('stage.html 包含四語系進場按鈕與工具列切換選單，且無二元 en-US 硬編碼', () => {
  for (const { code, label } of STAGE_LOCALES) {
    const buttonLabel = code === 'zh-TW' ? '中文' : label
    assert.match(stageHtml, new RegExp(`<option value="${code}">${label}</option>`))
    assert.match(stageHtml, new RegExp(`data-locale="${code}"[^>]*>${buttonLabel}</button>`))
  }
  assert.doesNotMatch(stageScript, /stageLocale\s*===\s*'en-US'/)
})

test('stage.html 支援四語進場與連線後即時切換（不翻譯已播內容與歡迎詞）', async () => {
  const stage = stageMultilingualHarness()
  const jaBtn = stage.entryButtons.find((btn) => btn.dataset.locale === 'ja-JP')
  assert.ok(jaBtn?.onclick)
  await jaBtn.onclick()

  assert.equal(stage.docLang.lang, 'ja-JP')
  assert.equal(stage.getComposerLocale(), 'ja-JP')
  assert.equal(stage.offers.at(-1)?.locale, 'ja-JP')
  assert.equal(stage.element('stageLocale').attributes['aria-label'], 'ステージ言語')

  // Simulate live session + existing played content
  stage.markConnected()
  stage.element('said').textContent = '先前的提問'
  stage.element('reply').textContent = '自訂歡迎詞'
  stage.element('stageLocale').value = 'ko-KR'
  stage.element('stageLocale').onchange()
  assert.ok(
    stage.sentMessages.some((msg) => msg.type === 'conversation_settings' && msg.settings?.locale === 'ko-KR'),
    'should send conversation_settings for ko-KR'
  )
  stage.getChannel().onmessage({ data: JSON.stringify({ seq: 1, type: 'conversation_settings', locale: 'ko-KR' }) })

  assert.equal(stage.docLang.lang, 'ko-KR')
  assert.equal(stage.getComposerLocale(), 'ko-KR')
  assert.equal(stage.element('stageLocale').attributes['aria-label'], '스테이지 언어')
  assert.equal(stage.element('said').textContent, '先前的提問')
  assert.equal(stage.element('reply').textContent, '自訂歡迎詞')
})

async function withMultilingualSpeechFetch(run) {
  const originalFetch = globalThis.fetch
  const originalAudio = globalThis.Audio
  const requests = []
  const playedAudio = []
  let convDefaults = {
    locale: 'ja-JP',
    history_max_messages: 20,
    voice_zh_tw: 'zh-TW-HsiaoChenNeural',
    voice_en_us: 'en-US-JennyNeural',
    voice_ja_jp: 'ja-JP-NanamiNeural',
    voice_ko_kr: 'ko-KR-SunHiNeural',
  }
  const edgeVoices = {
    'zh-TW': [{ id: 'zh-TW-HsiaoChenNeural', label: '曉臻' }],
    'en-US': [{ id: 'en-US-JennyNeural', label: 'Jenny' }],
    'ja-JP': [{ id: 'ja-JP-NanamiNeural', label: 'Nanami' }, { id: 'ja-JP-KeitaNeural', label: 'Keita' }],
    'ko-KR': [{ id: 'ko-KR-SunHiNeural', label: 'SunHi' }, { id: 'ko-KR-InJoonNeural', label: 'InJoon' }],
  }
  const googleVoices = {
    'zh-TW': [{ id: 'cmn-TW-Standard-A', label: 'cmn-TW-Standard-A' }],
    'en-US': [{ id: 'en-US-Standard-C', label: 'en-US-Standard-C' }],
    'ja-JP': [{ id: 'ja-JP-Standard-A', label: 'ja-JP-Standard-A' }, { id: 'ja-JP-Neural2-B', label: 'ja-JP-Neural2-B' }],
    'ko-KR': [{ id: 'ko-KR-Standard-A', label: 'ko-KR-Standard-A' }, { id: 'ko-KR-Neural2-A', label: 'ko-KR-Neural2-A' }],
  }

  globalThis.Audio = class {
    constructor(src) { this.src = src }
    async play() { playedAudio.push(this.src) }
  }

  globalThis.fetch = async (url, options = {}) => {
    const method = (options.method || 'GET').toUpperCase()
    const body = options.body ? JSON.parse(options.body) : null
    requests.push({ url, method, body })

    if (url === '/api/speech' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            stt: { type: 'whisper', model_size: 'base', language: 'auto', device: 'auto' },
            tts: {
              type: 'edgetts',
              ref_file: convDefaults.voice_zh_tw,
              voice_zh_tw: convDefaults.voice_zh_tw,
              voice_en_us: convDefaults.voice_en_us,
              voice_ja_jp: convDefaults.voice_ja_jp,
              voice_ko_kr: convDefaults.voice_ko_kr,
              edge_voices_zh_tw: edgeVoices['zh-TW'],
              edge_voices_en_us: edgeVoices['en-US'],
              edge_voices_ja_jp: edgeVoices['ja-JP'],
              edge_voices_ko_kr: edgeVoices['ko-KR'],
              google_credentials_ready: true,
              google_voices_zh_tw: googleVoices['zh-TW'],
              google_voices_en_us: googleVoices['en-US'],
              google_voices_ja_jp: googleVoices['ja-JP'],
              google_voices_ko_kr: googleVoices['ko-KR'],
            },
          },
        }),
      }
    }
    if (url === '/api/conversations' && method === 'GET') {
      return {
        ok: true,
        status: 200,
        json: async () => ({ code: 0, data: { defaults: convDefaults, voices: edgeVoices, sessions: [] } }),
      }
    }
    if (url === '/api/conversations/defaults' && method === 'POST') {
      convDefaults = { ...convDefaults, ...body }
      return { ok: true, status: 200, json: async () => ({ code: 0, data: convDefaults }) }
    }
    if (url === '/api/speech/tts' && method === 'POST') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            type: body.type,
            ref_file: body.ref_file,
            voice_zh_tw: body.voice_zh_tw || convDefaults.voice_zh_tw,
            voice_en_us: body.voice_en_us || convDefaults.voice_en_us,
            voice_ja_jp: body.voice_ja_jp || convDefaults.voice_ja_jp,
            voice_ko_kr: body.voice_ko_kr || convDefaults.voice_ko_kr,
            preview_audio: `data:audio/wav;base64,PREVIEW_${body.ref_file}`,
          },
        }),
      }
    }
    if (url === '/api/tts/google/voices/refresh' && method === 'POST') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            zh_tw: googleVoices['zh-TW'],
            en_us: googleVoices['en-US'],
            ja_jp: googleVoices['ja-JP'],
            ko_kr: googleVoices['ko-KR'],
            source: 'api',
            credentials: { ready: true },
          },
        }),
      }
    }
    throw new Error(`Unexpected request: ${method} ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await run({ settings, requests, playedAudio })
  } finally {
    globalThis.fetch = originalFetch
    globalThis.Audio = originalAudio
  }
}

test('useRuntimeSettings 支援四語預設語系、四語聲線資料驅動清單、保存與試聽', async () => {
  await withMultilingualSpeechFetch(async ({ settings, requests, playedAudio }) => {
    await settings.loadSpeechSettings()
    assert.equal(settings.defaultLocale.value, 'ja-JP')
    assert.equal(settings.ttsDraft.voice_ja_jp, 'ja-JP-NanamiNeural')
    assert.equal(settings.ttsDraft.voice_ko_kr, 'ko-KR-SunHiNeural')

    assert.equal(settings.ttsLocaleVoiceRows.value.length, 4)
    assert.deepEqual(
      settings.ttsLocaleVoiceRows.value.map((row) => row.code),
      REQUIRED_LOCALES
    )
    assert.equal(settings.ttsLocaleVoiceRows.value[2].options.length, 2)
    assert.equal(settings.ttsLocaleVoiceRows.value[3].options.length, 2)

    await settings.saveDefaultLocale('ko-KR')
    assert.equal(settings.defaultLocale.value, 'ko-KR')
    const localePost = requests.find((r) => r.url === '/api/conversations/defaults' && r.method === 'POST')
    assert.equal(localePost.body.locale, 'ko-KR')

    settings.ttsDraft.voice_ja_jp = 'ja-JP-KeitaNeural'
    settings.ttsDraft.voice_ko_kr = 'ko-KR-InJoonNeural'
    assert.equal(settings.ttsDirty.value, true)

    await settings.previewLocaleVoice('ja-JP')
    const previewPost = requests.find((r) => r.url === '/api/speech/tts' && r.body?.ref_file === 'ja-JP-KeitaNeural')
    assert.ok(previewPost, 'previewLocaleVoice should POST /api/speech/tts with selected ja-JP voice')
    assert.equal(previewPost.body.preview_only, true)
    assert.ok(playedAudio.includes('data:audio/wav;base64,PREVIEW_ja-JP-KeitaNeural'))

    await settings.applyTtsSettings()
    const ttsPost = requests.filter((r) => r.url === '/api/speech/tts' && r.method === 'POST').at(-1)
    assert.equal(ttsPost.body.voice_ja_jp, 'ja-JP-KeitaNeural')
    assert.equal(ttsPost.body.voice_ko_kr, 'ko-KR-InJoonNeural')

    const convPost = requests.filter((r) => r.url === '/api/conversations/defaults' && r.method === 'POST').at(-1)
    assert.equal(convPost.body.locale, 'ko-KR')
    assert.equal(convPost.body.voice_ja_jp, 'ja-JP-KeitaNeural')
    assert.equal(convPost.body.voice_ko_kr, 'ko-KR-InJoonNeural')

    await settings.refreshGoogleTtsVoices()
    assert.equal(settings.speech.tts.google_voices_ja_jp.length, 2)
    assert.equal(settings.speech.tts.google_voices_ko_kr.length, 2)
  })
})

test('SettingsPanel.vue 以資料驅動清單渲染新對話預設語系與四語預設聲線＋試聽按鈕', () => {
  const panel = readFileSync(new URL('../src/components/settings/SpeechSettingsTab.vue', import.meta.url), 'utf8')
  assert.match(panel, /id="conversation-default-locale"/)
  assert.match(panel, /v-for="row in ttsLocaleVoiceRows"/)
  assert.match(panel, /handlePreviewLocaleVoice\(row\.code\)/)
  assert.match(panel, /<option value="ja">/)
  assert.match(panel, /<option value="ko">/)
  assert.match(panel, /<option value="melotts">/)
  assert.doesNotMatch(panel, /id="tts-voice-ja-jp"/)
  assert.doesNotMatch(panel, /id="tts-voice-ko-kr"/)
})
