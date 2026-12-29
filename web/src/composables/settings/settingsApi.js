// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { reactive, ref } from 'vue'

export const runtime = reactive({
  llm: {
    model: '',
    base_url: '',
    provider: 'ollama',
    cloud_preset: 'gemini',
    key_configured: false,
    expected_env_var: 'NOVA_GEMINI_API_KEY',
    key_source: '',
    system_prompt: '',
    assistant_profile: {
      assistant_name: '',
      system_prompt: '',
      restriction_prompt: '',
      output_locale: 'zh-TW',
      enforce_output_locale: true,
      forbidden_self_names: []
    },
    response_max_chars: 120,
    board_max_items: 8,
    semantic_wait_seconds: 0.5,
    reply_rules: { revision: 1, activation: '', speech: '', board: '' }
  },
  stage: {
    background_id: '',
    caption_max_chars: 120,
    idle_reset_seconds: 10,
    caption_x: 50,
    caption_y: 90,
    caption_width: 100,
    board_style: 'glass',
    board_width: 252,
    board_height: 300,
    board_transparency: 28,
    board_x: 100,
    board_y: 0,
    board_preset: 'tr',
    board_preview: false,
    board_open_x: 50,
    board_open_y: 8,
    mic_x: 50,
    mic_y: 62,
    mic_preset: 'custom',
    welcome_text: '',
    welcome_speak: false,
    welcome_mode: 'scripts',
    welcome_prompt: '',
    welcome_min_chars: 20,
    welcome_max_chars: 60,
    recommended_prompts: [],
    recommended_prompts_mode: 'scripts',
    recommended_prompts_prompt: '',
    recommended_prompts_count: 4,
    recommended_prompts_max_chars: 24,
    recommended_prompts_use_kb: true
  },
  avatar: {
    type: '',
    avatar_id: '',
    face_detectors: [],
    musetalk_weights: { active: '', items: [], archived: [] }
  },
  video: {
    max_height: 0,
    height_options: [450, 540, 720, 960, 1280, 1920, 0],
    source_width: null,
    source_height: null,
    output_width: null,
    output_height: null
  },
  avatar_quality: {
    mouth_sharpen: 0.5,
    paste_interpolation: 'lanczos',
    musetalk: {
      bbox_shift: 0,
      extra_margin: 10,
      parsing_mode: 'jaw',
      left_cheek_width: 90,
      right_cheek_width: 90,
      upper_boundary_ratio: 0.5,
      expand: 1.5,
      mask_blur_ratio: 0.05
    }
  },
  engines: [],
  characters: [],
  session_count: 0,
  switching: false,
  ready: false,
  model_ready: false
})

export const loadingSettings = ref(false)
export const settingsError = ref('')
export const pendingSettings = reactive({ items: [], error: '' })

export function applyPendingSettings(raw) {
  const value = raw && typeof raw === 'object' ? raw : {}
  pendingSettings.items = Array.isArray(value.items) ? [...value.items] : []
  pendingSettings.error = typeof value.error === 'string' ? value.error : ''
}

let runtimeLoader = null

export function setRuntimeLoader(loader) {
  runtimeLoader = loader
}

export async function reloadRuntimeSettings(options) {
  if (typeof runtimeLoader === 'function') {
    return runtimeLoader(options)
  }
  return null
}

export async function parseDeferredJson(response) {
  let payload = {}
  try {
    payload = await response.json()
  } catch (error) {
    if (response.status === 404) {
      throw new Error('後端尚未更新設定介面，請重啟後端與前端服務')
    }
    throw error
  }
  if (!response.ok || payload.code !== 0) {
    const message = payload.msg || (
      response.status === 404
        ? '後端尚未更新設定介面，請重啟後端與前端服務'
        : `HTTP ${response.status}`
    )
    const error = new Error(message)
    error.status = response.status
    error.payload = payload
    throw error
  }
  const pending = response.status === 202 || Boolean(payload.pending)
  if (payload.pending_settings) {
    applyPendingSettings(payload.pending_settings)
  }
  return {
    data: payload.data,
    pending,
    msg: payload.msg || '',
    pending_settings: payload.pending_settings || null
  }
}

export async function parseJson(response) {
  const result = await parseDeferredJson(response)
  return result.data
}

export function pendingNotification(title, data) {
  return {
    type: 'info',
    title,
    message: data?.msg || '設定已儲存，待控制台與舞台皆斷線後套用'
  }
}
