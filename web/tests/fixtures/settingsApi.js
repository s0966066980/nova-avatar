// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Stubbed backend answers for rendering the settings center without a server.
// Values are long enough to exercise wrapping: several avatars, backgrounds,
// voice models and profiles with full prompts.

const longText = (seed, repeat) => Array.from({ length: repeat }, (_, i) => `${seed}第 ${i + 1} 段說明。`).join('')

const stage = {
  background_id: 'bg-1', caption_max_chars: 120, idle_reset_seconds: 60, clear_display_seconds: 15,
  idle_greeting_enabled: true, idle_greeting_seconds: 30,
  caption_x: 50, caption_y: 90, caption_width: 100,
  board_style: 'glass', board_width: 252, board_height: 300, board_transparency: 28,
  board_x: 100, board_y: 0, board_preset: 'tr', board_preview: true,
  board_open_x: 50, board_open_y: 8, mic_x: 50, mic_y: 62, mic_preset: 'custom',
  composer_enabled: true
}

const characters = Array.from({ length: 7 }, (_, i) => ({
  id: `avatar_${i + 1}`, type: 'musetalk', label: `接待數位人 ${i + 1} 號（綠幕長名稱測試）`, resolution: '1080x1920', fps: 25,
  preview_url: `/api/avatars/avatar_${i + 1}/preview`,
  green_screen: i % 2 === 0
}))

function profile(id, name, tts = 'matcha') {
  return {
    id, name, avatar_id: 'avatar_1', engine: 'musetalk',
    assistant_profile: {
      assistant_name: name, system_prompt: longText(`${name}的身分說明。`, 12),
      restriction_prompt: longText('限制說明。', 4), output_locale: 'zh-TW', enforce_output_locale: true,
      forbidden_self_names: ['AI', '機器人']
    },
    llm: {
      endpoint: 'local', model: 'local-model', response_max_chars: 120, max_tokens: 512,
      board_max_items: 8, reply_mode: 'streaming', semantic_wait_seconds: 0.5
    },
    reply_rules: { activation: longText('看板時機。', 3), speech: longText('口語規則。', 3), board: longText('看板內容。', 3) },
    tts: tts === 'matcha'
      ? { type: 'matcha', ref_file: 'zh-tw-hsiaochen-edge', voice_en_us: '' }
      : { type: 'edgetts', ref_file: 'zh-TW-HsiaoYuNeural', voice_en_us: 'en-US-JennyNeural' },
    rag: { enabled: false, dataset_ids: [], document_scope: 'all', document_ids: [] },
    greeting: {
      mode: 'scripts', prompt: '', min_chars: 20, max_chars: 60,
      scripts: [longText('歡迎來到展場。', 3), longText('需要協助嗎？', 3)], scripts_en: ['Welcome!']
    }
  }
}

// One main avatar and four specialists: enabled, enabled but incompatible
// (another TTS engine) and disabled, plus one profile outside the composition.
const member = (profileId, extra = {}) => ({
  profile_id: profileId, revision: 2, enabled: true, description: longText('專長介紹。', 3), rules: longText('交接規則。', 5),
  announcement: '稍等，我請專門數位人回答。', announcement_en: '', tools: { weather: { enabled: false, county: '', town: '' } }, ...extra
})
const library = {
  version: 2, revision: 15, profiles_revision: 9,
  profiles: [profile('main', '接待員'), profile('weather', '氣象員'), profile('guide', '展覽導覽員'),
    profile('transit', '交通導覽', 'edgetts'), profile('shop', '客服小幫手'), profile('english', 'English Host')],
  composition: {
    revision: 4, enabled: true,
    main: { profile_id: 'main', revision: 3, description: longText('一般接待。', 2), rules: longText('不屬於其他角色時交給接待員。', 2),
      announcement: '接下來請接待員為您說明。', announcement_en: 'Our host will help you next.' },
    members: [
      member('weather', { tools: { weather: { enabled: true, county: '臺北市', town: '中正區' } } }),
      member('guide'), member('transit'), member('shop', { enabled: false })
    ],
    transitions: {
      revision: 2, default: { kind: 'effect', effect: 'fade', duration: 0.6, asset_id: '' },
      overrides: [{ source: 'main', target: 'weather', kind: 'video', effect: 'fade', duration: 0.6, asset_id: 'clip_1' },
        { source: 'weather', target: 'shop', kind: 'effect', effect: 'zoom', duration: 1, asset_id: '' }]
    }
  }
}
const compatibility = { weather: [], guide: [], transit: ['即時組合需共用語音合成引擎，可分別設定聲線'], shop: [], english: [] }

const session = (sessionid, role) => ({
  sessionid, role, locale: 'zh-TW', history_max_messages: 20, voice_zh_tw: 'zh-TW-HsiaoChenNeural',
  voice_en_us: 'en-US-JennyNeural', idle_reset_seconds: 15, full_reset_seconds: 60,
  profiles: [{ id: 'main', name: '接待員', memory: {
    retained_messages: 12, max_messages: 20, evicted_messages: 4, oldest_message_number: 5,
    oldest_message: { role: 'user', content: longText('請問展場怎麼走？', 4) },
    context: {
      estimated: false, input_tokens: 2100, reserved_output_tokens: 512, capacity: 8192, history_tokens: 1300,
      other_input_tokens: 800, remaining_tokens: 5580, usage_percent: 32, model: 'local-model', source: 'llama.cpp',
      observed_at: 1767225600
    }
  } }]
})

const responses = {
  '/api/session': { code: 0, data: { configured: true, authenticated: true } },
  '/health': { ready: true, model_ready: true, llm_full_gpu: true },
  '/api/settings': { code: 0, data: {
    llm: { model: 'local-model', endpoint: 'local', provider: 'llamacpp', system_prompt: '', reply_rules: { revision: 1, activation: '', speech: '', board: '' } },
    stage, avatar: { type: 'musetalk', avatar_id: 'avatar_1' }, characters,
    engines: [{ id: 'musetalk' }], ready: true, model_ready: true,
    vad: { supported: true, enabled: true, threshold: 0.5, min_silence_ms: 500, asr_mode: 'server' }
  } },
  '/api/llm/rules': { code: 0, data: { rules: { activation: '', speech: '', board: '' }, defaults: { activation: 'a', speech: 's', board: 'b' }, limits: {} } },
  '/api/llm/models': { code: 0, data: { endpoints: [{ name: 'local', label: 'llama.cpp', provider: 'llamacpp', base_url: 'http://127.0.0.1:8080/v1', models: ['local-model'] }] } },
  '/api/speech': { code: 0, data: {
    stt: {
      type: 'whisper', model_size: 'small', language: 'zh', device: 'auto',
      engines: [
        { id: 'whisper', label: 'Whisper（中英文）', description: longText('本機 Whisper 辨識。', 2), available: true, models: ['tiny', 'base', 'small', 'medium', 'large-v3'] }
      ],
      models_by_engine: { whisper: ['tiny', 'base', 'small', 'medium', 'large-v3'] }
    },
    tts: {
      engines: [
        { id: 'edgetts', label: 'Edge TTS（僅開發用）', description: '線上服務，僅供開發測試。', voice_source: 'edge_voice' },
        { id: 'matcha', label: 'Matcha-TTS (Research / Non-commercial)', description: '本機 CPU 合成，使用聲線模型。', voice_source: 'voice_model' },
        { id: 'googletts', label: 'Google Cloud TTS (Paid API)', description: '雲端商用 API，含本機免費額度護欄。', voice_source: 'google_voice' }
      ],
      google_voices: [
        { id: 'cmn-TW-Wavenet-A', name: 'cmn-TW-Wavenet-A', gender: 'female', tier: 'wavenet', remaining_pct: 92.5, blocked: false },
        { id: 'cmn-TW-Standard-A', name: 'cmn-TW-Standard-A', gender: 'female', tier: 'standard', remaining_pct: 100, blocked: false }
      ],
      google_english_voices: [
        { id: 'en-US-Neural2-F', name: 'en-US-Neural2-F', gender: 'female', tier: 'neural2', remaining_pct: 100, blocked: false }
      ],
      google_tts_credentials: { ready: true, source: 'file', reason: 'ok' },
      google_tts_quota: {
        schema_version: 1,
        month: '2026-12',
        timezone: 'America/Los_Angeles',
        allow_overage: false,
        next_reset_at: { utc: '2027-01-01T08:00:00+00:00', pacific: '2027-01-01T00:00:00-08:00', taipei: '2027-01-01T16:00:00+08:00' },
        tiers: {
          standard: { tier: 'standard', used: 0, free_limit: 4_000_000, remaining: 4_000_000, remaining_pct: 100, hard_stop_limit: 3_800_000, warning_active: false, hard_stop_active: false, manually_locked: false, blocked: false },
          wavenet: { tier: 'wavenet', used: 300_000, free_limit: 4_000_000, remaining: 3_700_000, remaining_pct: 92.5, hard_stop_limit: 3_800_000, warning_active: false, hard_stop_active: false, manually_locked: false, blocked: false },
          neural2: { tier: 'neural2', used: 0, free_limit: 1_000_000, remaining: 1_000_000, remaining_pct: 100, hard_stop_limit: 950_000, warning_active: false, hard_stop_active: false, manually_locked: false, blocked: false }
        }
      },
      voice_models: [{ id: 'zh-tw-hsiaochen-edge', name: '曉臻（Edge 蒸餾）', usage: 'Development only', languages: ['zh-TW', 'en-US'], source: 'distilled' }],
      notice: ''
    }
  } },
  '/api/vad': { code: 0, data: { supported: true, enabled: true, threshold: 0.5, min_silence_ms: 500, asr_mode: 'server' } },
  '/api/stage': { code: 0, data: stage, greetings: [{ status: 'waiting' }] },
  '/api/profiles': { code: 0, library, compatibility, greeting_profile: library.profiles[0],
    media: [{ id: 'clip_1', name: '雲層轉場（很長的影片名稱測試）.mp4', duration: 0.8 }],
    runtime: { enabled: true, phase: 'idle', profiles_applied: true, active_revision: 14, active_profile_id: 'main', weather_configured: false } },
  '/api/backgrounds': { code: 0, data: { background_id: 'bg-1', items: Array.from({ length: 9 }, (_, i) => ({
    id: `bg-${i + 1}`, label: `展場背景 ${i + 1}（很長的背景名稱用來測試截斷）`, kind: ['image', 'video', 'gif'][i % 3],
    preview_url: `/api/backgrounds/bg-${i + 1}/preview`
  })) } },
  '/api/backgrounds/deleted': { code: 0, data: { items: [{ archive_name: 'old-bg', label: '舊背景' }] } },
  '/api/avatars/deleted': { code: 0, data: { items: [{ archive_name: 'old-avatar', avatar_id: 'old_avatar' }] } },
  '/api/conversations': { code: 0, data: {
    sessions: [session(11, 'console'), session(12, 'stage')],
    voices: { 'zh-TW': [{ id: 'zh-TW-HsiaoChenNeural', label: '曉臻' }], 'en-US': [{ id: 'en-US-JennyNeural', label: 'Jenny' }] },
    defaults: { locale: 'zh-TW', history_max_messages: 20, voice_zh_tw: 'zh-TW-HsiaoChenNeural', voice_en_us: 'en-US-JennyNeural' },
    model_context: { capacity: 8192 }
  } },
  '/api/knowledge/status': { code: 0, data: {
    configured: true, ready: true, engine: 'Haystack + Qdrant',
    dataset_count: 2, document_count: 3, chunk_count: 14,
    embedding_model: 'bge-m3', embedding_dim: 1024, embedding_pooling: 'cls',
    embedding_url: 'http://127.0.0.1:11437/v1', embedding_owned: true, embedding_pid: 43210,
    storage_path: '/var/lib/nova-avatar/knowledge/qdrant', error: ''
  } },
  '/api/knowledge/datasets': { code: 0, data: {
    status: 'ready',
    datasets: [
      { id: 'ds-venue', name: '場域導覽資料', document_count: 2, chunk_count: 9, embedding_model: 'bge-m3', embedding_dim: 1024, needs_reindex: false },
      { id: 'ds-legacy', name: '舊版常見問題', document_count: 1, chunk_count: 5, embedding_model: 'old-embed-v1', embedding_dim: 768, needs_reindex: true }
    ]
  } },
  '/api/knowledge/datasets/ds-venue/documents': { code: 0, data: {
    dataset_id: 'ds-venue',
    documents: [
      { id: 'doc-md', dataset_id: 'ds-venue', name: '接待規範.md', status: 'ready', chunk_count: 5, size_bytes: 2048, error: '' },
      { id: 'doc-pdf', dataset_id: 'ds-venue', name: '展場樓層地圖.pdf', status: 'ready', chunk_count: 4, size_bytes: 184320, error: '' }
    ],
    total: 2, page: 1, page_size: 100, has_more: false
  } },
  '/api/knowledge/models': { code: 0, data: {
    active_model_id: 'bge-m3-f16',
    embedding_url: 'http://127.0.0.1:11437/v1',
    embedding_owned: true,
    embedding_pid: 43210,
    ready: true,
    error: '',
    models: [
      {
        id: 'bge-m3-f16', name: 'BGE-M3 (F16)', filename: 'bge-m3-f16.gguf',
        dim: 1024, pooling: 'cls', context_size: 2048, languages: '多語（繁中／英文）',
        license: 'MIT', size_label: '1.1 GB', source: 'curated',
        downloaded: true, active: true, download_status: 'ready',
        downloaded_bytes: 1181116006, total_bytes: 1181116006, error: '', repo_id: 'BAAI/bge-m3'
      },
      {
        id: 'nomic-embed-v1.5', name: 'Nomic Embed Text v1.5', filename: 'nomic-embed-text-v1.5.Q8_0.gguf',
        dim: 768, pooling: 'mean', context_size: 2048, languages: '英文為主',
        license: 'Apache-2.0', size_label: '146 MB', source: 'curated',
        downloaded: false, active: false, download_status: 'idle',
        downloaded_bytes: 0, total_bytes: 153092096, error: '', repo_id: 'nomic-ai/nomic-embed-text-v1.5-GGUF'
      },
      {
        id: 'local-custom', name: 'custom-embed.gguf', filename: 'custom-embed.gguf',
        dim: 768, pooling: 'mean', context_size: 2048, languages: '本機自訂',
        license: '自行確認', size_label: '320 MB', source: 'local',
        downloaded: true, active: false, download_status: 'ready',
        downloaded_bytes: 335544320, total_bytes: 335544320, error: '', repo_id: ''
      }
    ]
  } },
  '/api/tts/corpora': { code: 0, data: { corpora: [
    { slug: 'upload-20261124-101500-a1b2', source: 'self-recorded', counts: { pending: 3, confirmed: 35, excluded: 0, total: 38 }, usage_label: 'Research / Non-commercial' },
    { slug: 'edge-20261120-093000-c3d4', source: 'edge-test-teacher', counts: { pending: 0, confirmed: 220, excluded: 0, total: 220 }, usage_label: 'Development only' }
  ] } },
  '/api/tts/training': { code: 0, data: { job: null, settings: { min_free_vram_gb: 8, edge_clause: {
    reference: 'Microsoft Services Agreement §14(s)(iv)', effective: '2026-09-30',
    text: 'You may not use the AI services, or data from the AI services, to create, train, or improve (directly or indirectly) any AI technology'
  } }, preflight: { can_start: false, checks: [
    { id: 'admin', label: '管理者登入', status: 'pass', reason: '以管理者身分操作', detail: {} },
    { id: 'stage_connections', label: '舞台連線', status: 'fail', reason: '有 1 個舞台正在連線，請先關閉再重新檢查', detail: { count: 1 } },
    { id: 'free_vram', label: '剩餘顯存', status: 'fail', reason: '剩餘 6.1 GB，低於門檻 8 GB', detail: { free_gb: 6.1, threshold_gb: 8 } },
    { id: 'environment', label: '訓練環境', status: 'pass', reason: '訓練環境與底模權重已就緒', detail: {} },
    { id: 'corpus_size', label: '語料份量', status: 'warn', reason: '累計約 9 分鐘，少於快速測試的約 15 分鐘', detail: {} }
  ] } } }
}

// Paths the console sends to the backend; everything else is served by Vite.
export function isBackendPath(pathname) {
  return /^\/(api|health|human|humanaudio|asr|record|offer|interrupt_talk|is_speaking|set_audiotype|download|clear_history)(\/|$)/.test(pathname)
}

// A portrait placeholder for avatar, scene and background previews.
const previewImage = `<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920"><defs><linearGradient id="g" x2="0" y2="1"><stop offset="0" stop-color="#3b4a6b"/><stop offset="1" stop-color="#121826"/></linearGradient></defs><rect width="1080" height="1920" fill="url(#g)"/><ellipse cx="540" cy="760" rx="210" ry="260" fill="#8090b0"/><rect x="250" y="1080" width="580" height="840" rx="200" fill="#5d6b88"/></svg>`

// Returns { contentType, body } for a backend request.
export function settingsApi(pathname) {
  if (/\/(scene-)?preview$/.test(pathname)) return { contentType: 'image/svg+xml', body: previewImage }
  return { contentType: 'application/json', body: JSON.stringify(responses[pathname] || { code: 0, data: {} }) }
}
