// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// State and request plumbing shared by every settings module.

import { t } from '../composables/useI18n.js'
import { reactive } from 'vue'

export const QUALITY_DEFAULTS = {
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
}

export const runtime = reactive({
  pending_settings: { items: [], error: '' },
  llm: { model: '', endpoint: '' },
  stage: {
    background_id: '',
    caption_max_chars: 120,
    idle_reset_seconds: 60,
    idle_greeting_enabled: false,
    idle_greeting_seconds: 30,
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
    mic_preset: 'custom'
  },
  avatar: {
    type: '',
    avatar_id: ''
  },
  avatar_quality: QUALITY_DEFAULTS,
  musetalk_weights: { selected: '', items: [], archived: [] },
  face_detectors: [],
  characters: [],
  session_count: 0,
  model_ready: false
})

// Set by the store: reloads every setting after a change that other settings depend on.
export const hooks = { reload: async () => {} }

export async function parseJson(response) {
  let data = {}
  try {
    data = await response.json()
  } catch (error) {
    if (response.status === 404) {
      throw new Error(t('後端尚未更新設定介面，請重啟後端與前端服務'))
    }
    throw error
  }
  if (!response.ok || data.code !== 0) {
    const message = t(data.msg) || (
      response.status === 404
        ? t('後端尚未更新設定介面，請重啟後端與前端服務')
        : `HTTP ${response.status}`
    )
    const error = new Error(message)
    error.status = response.status
    error.payload = data
    throw error
  }
  if (data.pending_settings) runtime.pending_settings = data.pending_settings
  return data.pending ? { ...data.data, pending: true } : data.data
}
