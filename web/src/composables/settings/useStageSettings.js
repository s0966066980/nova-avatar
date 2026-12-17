// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { computed, reactive, ref } from 'vue'
import { composerDefaults, composerSettings } from '../../conversationAttachments.js'
import { parseJson, runtime } from './settingsApi.js'

const BOARD_PRESETS = {
  tl: [0, 0],
  tc: [50, 0],
  tr: [100, 0],
  ml: [0, 50],
  mc: [50, 50],
  mr: [100, 50],
  bl: [0, 100],
  bc: [50, 100],
  br: [100, 100]
}

const applyingStage = ref(false)
const backgrounds = reactive({ items: [], archivedItems: [], background_id: '', loading: false, busy: false, error: '' })
const stageError = ref('')

const selectedStageCaptionMaxChars = ref(120)
const selectedStageIdleResetSeconds = ref(3)
const composerDraft = reactive({ ...composerDefaults })
const selectedCaptionX = ref(50)
const selectedCaptionY = ref(90)
const selectedCaptionWidth = ref(100)
const selectedBoardStyle = ref('glass')
const selectedBoardWidth = ref(252)
const selectedBoardHeight = ref(300)
const selectedBoardTransparency = ref(28)
const selectedBoardX = ref(100)
const selectedBoardY = ref(0)
const selectedBoardPreset = ref('tr')
const selectedBoardPreview = ref(false)
const isStageConfiguring = ref(false)
const selectedBoardOpenX = ref(50)
const selectedBoardOpenY = ref(8)
const selectedMicX = ref(50)
const selectedMicY = ref(62)
const selectedMicPreset = ref('custom')
const selectedWelcomeText = ref('')
const selectedWelcomeSpeak = ref(false)
const selectedRecommendedPrompts = ref([])

function normalizeRecommendedPrompts(list) {
  return (Array.isArray(list) ? list : [])
    .map((item) => String(item || '').trim())
    .filter(Boolean)
}

function addRecommendedPrompt() {
  if (selectedRecommendedPrompts.value.length >= 4) return
  selectedRecommendedPrompts.value = [...selectedRecommendedPrompts.value, '']
}

function removeRecommendedPrompt(index) {
  selectedRecommendedPrompts.value = selectedRecommendedPrompts.value.filter((_, idx) => idx !== index)
}

const stageCaptionLengthError = computed(() => {
  const value = Number(selectedStageCaptionMaxChars.value)
  return !Number.isInteger(value) || value < 20 || value > 2000
})

const stageIdleResetError = computed(() => {
  const value = Number(selectedStageIdleResetSeconds.value)
  return !Number.isInteger(value) || value < 3 || value > 300
})

const stageWelcomeError = computed(() => selectedWelcomeText.value.trim().length > 500)

const stageRecommendedPromptsError = computed(() => {
  const cleaned = normalizeRecommendedPrompts(selectedRecommendedPrompts.value)
  return cleaned.length > 4 || cleaned.some((item) => item.length > 200)
})

const boardSizeError = computed(() => {
  const width = Number(selectedBoardWidth.value)
  const height = Number(selectedBoardHeight.value)
  const transparency = Number(selectedBoardTransparency.value)
  const x = Number(selectedBoardX.value)
  const y = Number(selectedBoardY.value)
  const captionX = Number(selectedCaptionX.value)
  const captionY = Number(selectedCaptionY.value)
  const captionWidth = Number(selectedCaptionWidth.value)
  return (
    !Number.isInteger(width) || width < 200 || width > 720 ||
    !Number.isInteger(height) || height < 180 || height > 720 ||
    !Number.isInteger(transparency) || transparency < 0 || transparency > 100 ||
    !Number.isInteger(x) || x < 0 || x > 100 ||
    !Number.isInteger(y) || y < 0 || y > 100 ||
    !Number.isInteger(captionX) || captionX < 0 || captionX > 100 ||
    !Number.isInteger(captionY) || captionY < 0 || captionY > 100 ||
    !Number.isInteger(captionWidth) || captionWidth < 40 || captionWidth > 100
  )
})

const stageDirty = computed(() => (
  !stageCaptionLengthError.value &&
  !stageIdleResetError.value &&
  !stageWelcomeError.value &&
  !stageRecommendedPromptsError.value &&
  !boardSizeError.value &&
  (
    Object.keys(composerDefaults).some(key => composerDraft[key] !== (runtime.stage[key] ?? composerDefaults[key])) ||
    Number(selectedStageCaptionMaxChars.value) !== Number(runtime.stage.caption_max_chars || 120) ||
    Number(selectedStageIdleResetSeconds.value) !== Number(runtime.stage.idle_reset_seconds || 10) ||
    Number(selectedCaptionX.value) !== Number(runtime.stage.caption_x ?? 50) ||
    Number(selectedCaptionY.value) !== Number(runtime.stage.caption_y ?? 90) ||
    Number(selectedCaptionWidth.value) !== Number(runtime.stage.caption_width ?? 100) ||
    selectedBoardStyle.value !== (runtime.stage.board_style || 'glass') ||
    Number(selectedBoardWidth.value) !== Number(runtime.stage.board_width || 252) ||
    Number(selectedBoardHeight.value) !== Number(runtime.stage.board_height || 300) ||
    Number(selectedBoardTransparency.value) !== Number(runtime.stage.board_transparency || 28) ||
    Number(selectedBoardX.value) !== Number(runtime.stage.board_x || 100) ||
    Number(selectedBoardY.value) !== Number(runtime.stage.board_y || 0) ||
    selectedBoardPreset.value !== (runtime.stage.board_preset || 'tr') ||
    Boolean(selectedBoardPreview.value) !== Boolean(runtime.stage.board_preview) ||
    Number(selectedBoardOpenX.value) !== Number(runtime.stage.board_open_x ?? 50) ||
    Number(selectedBoardOpenY.value) !== Number(runtime.stage.board_open_y ?? 8) ||
    Number(selectedMicX.value) !== Number(runtime.stage.mic_x ?? 50) ||
    Number(selectedMicY.value) !== Number(runtime.stage.mic_y ?? 62) ||
    selectedMicPreset.value !== (runtime.stage.mic_preset || 'custom') ||
    selectedWelcomeText.value.trim() !== String(runtime.stage.welcome_text || '').trim() ||
    Boolean(selectedWelcomeSpeak.value) !== Boolean(runtime.stage.welcome_speak) ||
    JSON.stringify(normalizeRecommendedPrompts(selectedRecommendedPrompts.value)) !== JSON.stringify(normalizeRecommendedPrompts(runtime.stage.recommended_prompts))
  )
))

export function applyStageSnapshot(data) {
  Object.assign(composerDraft, composerSettings(data.stage))
  runtime.stage = {
    ...composerSettings(data.stage),
    background_id: data.stage?.background_id || '',
    caption_max_chars: Number(data.stage?.caption_max_chars || 120),
    idle_reset_seconds: Number(data.stage?.idle_reset_seconds || 10),
    caption_x: Number(data.stage?.caption_x ?? 50),
    caption_y: Number(data.stage?.caption_y ?? 90),
    caption_width: Number(data.stage?.caption_width ?? 100),
    board_style: data.stage?.board_style || 'glass',
    board_width: Number(data.stage?.board_width || 252),
    board_height: Number(data.stage?.board_height || 300),
    board_transparency: Number(data.stage?.board_transparency ?? 28),
    board_x: Number(data.stage?.board_x ?? 100),
    board_y: Number(data.stage?.board_y ?? 0),
    board_preset: data.stage?.board_preset || 'tr',
    board_preview: Boolean(data.stage?.board_preview),
    board_open_x: Number(data.stage?.board_open_x ?? 50),
    board_open_y: Number(data.stage?.board_open_y ?? 8),
    mic_x: Number(data.stage?.mic_x ?? 50),
    mic_y: Number(data.stage?.mic_y ?? 62),
    mic_preset: data.stage?.mic_preset || 'custom',
    welcome_text: String(data.stage?.welcome_text || '').trim(),
    welcome_speak: Boolean(data.stage?.welcome_speak),
    recommended_prompts: normalizeRecommendedPrompts(data.stage?.recommended_prompts).slice(0, 4)
  }
  selectedStageCaptionMaxChars.value = runtime.stage.caption_max_chars
  selectedStageIdleResetSeconds.value = runtime.stage.idle_reset_seconds
  selectedCaptionX.value = runtime.stage.caption_x
  selectedCaptionY.value = runtime.stage.caption_y
  selectedCaptionWidth.value = runtime.stage.caption_width
  selectedBoardStyle.value = runtime.stage.board_style
  selectedBoardWidth.value = runtime.stage.board_width
  selectedBoardHeight.value = runtime.stage.board_height
  selectedBoardTransparency.value = runtime.stage.board_transparency
  selectedBoardX.value = runtime.stage.board_x
  selectedBoardY.value = runtime.stage.board_y
  selectedBoardPreset.value = runtime.stage.board_preset
  selectedBoardPreview.value = runtime.stage.board_preview
  selectedBoardOpenX.value = runtime.stage.board_open_x
  selectedBoardOpenY.value = runtime.stage.board_open_y
  selectedMicX.value = runtime.stage.mic_x
  selectedMicY.value = runtime.stage.mic_y
  selectedMicPreset.value = runtime.stage.mic_preset
  selectedWelcomeText.value = runtime.stage.welcome_text
  selectedWelcomeSpeak.value = runtime.stage.welcome_speak
  selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
}

function selectBoardPreset(preset) {
  selectedBoardPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedBoardX.value = point[0]
    selectedBoardY.value = point[1]
  }
}

function markBoardPositionCustom() {
  selectedBoardPreset.value = 'custom'
}

function selectMicPreset(preset) {
  selectedMicPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedMicX.value = point[0]
    selectedMicY.value = point[1]
  }
}

function markMicPositionCustom() {
  selectedMicPreset.value = 'custom'
}

async function applyStageSettings(captionMaxChars = selectedStageCaptionMaxChars.value) {
  applyingStage.value = true
  stageError.value = ''
  try {
    const data = await parseJson(await fetch('/api/stage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...composerDraft,
        caption_max_chars: Number(captionMaxChars),
        idle_reset_seconds: Number(selectedStageIdleResetSeconds.value),
        caption_x: Number(selectedCaptionX.value),
        caption_y: Number(selectedCaptionY.value),
        caption_width: Number(selectedCaptionWidth.value),
        board_style: selectedBoardStyle.value,
        board_width: Number(selectedBoardWidth.value),
        board_height: Number(selectedBoardHeight.value),
        board_transparency: Number(selectedBoardTransparency.value),
        board_x: Number(selectedBoardX.value),
        board_y: Number(selectedBoardY.value),
        board_preset: selectedBoardPreset.value,
        board_preview: Boolean(selectedBoardPreview.value),
        board_open_x: Number(selectedBoardOpenX.value),
        board_open_y: Number(selectedBoardOpenY.value),
        mic_x: Number(selectedMicX.value),
        mic_y: Number(selectedMicY.value),
        mic_preset: selectedMicPreset.value,
        welcome_text: selectedWelcomeText.value.trim(),
        welcome_speak: Boolean(selectedWelcomeSpeak.value),
        recommended_prompts: normalizeRecommendedPrompts(selectedRecommendedPrompts.value).slice(0, 4)
      })
    }))
    Object.assign(runtime.stage, composerSettings(data))
    Object.assign(composerDraft, composerSettings(data))
    runtime.stage.caption_max_chars = Number(data.caption_max_chars)
    runtime.stage.idle_reset_seconds = Number(data.idle_reset_seconds ?? selectedStageIdleResetSeconds.value)
    runtime.stage.caption_x = Number(data.caption_x ?? selectedCaptionX.value)
    runtime.stage.caption_y = Number(data.caption_y ?? selectedCaptionY.value)
    runtime.stage.caption_width = Number(data.caption_width ?? selectedCaptionWidth.value)
    runtime.stage.board_style = data.board_style
    runtime.stage.board_width = Number(data.board_width)
    runtime.stage.board_height = Number(data.board_height)
    runtime.stage.board_transparency = Number(data.board_transparency)
    runtime.stage.board_x = Number(data.board_x)
    runtime.stage.board_y = Number(data.board_y)
    runtime.stage.board_preset = data.board_preset
    runtime.stage.board_preview = Boolean(data.board_preview)
    runtime.stage.board_open_x = Number(data.board_open_x)
    runtime.stage.board_open_y = Number(data.board_open_y)
    selectedStageCaptionMaxChars.value = runtime.stage.caption_max_chars
    selectedStageIdleResetSeconds.value = runtime.stage.idle_reset_seconds
    selectedCaptionX.value = runtime.stage.caption_x
    selectedCaptionY.value = runtime.stage.caption_y
    selectedCaptionWidth.value = runtime.stage.caption_width
    selectedBoardStyle.value = runtime.stage.board_style
    selectedBoardWidth.value = runtime.stage.board_width
    selectedBoardHeight.value = runtime.stage.board_height
    selectedBoardTransparency.value = runtime.stage.board_transparency
    selectedBoardX.value = runtime.stage.board_x
    selectedBoardY.value = runtime.stage.board_y
    selectedBoardPreset.value = runtime.stage.board_preset
    selectedBoardPreview.value = runtime.stage.board_preview
    selectedBoardOpenX.value = runtime.stage.board_open_x
    selectedBoardOpenY.value = runtime.stage.board_open_y
    runtime.stage.mic_x = Number(data.mic_x)
    runtime.stage.mic_y = Number(data.mic_y)
    runtime.stage.mic_preset = data.mic_preset
    runtime.stage.welcome_text = String(data.welcome_text ?? selectedWelcomeText.value).trim()
    runtime.stage.welcome_speak = Boolean(data.welcome_speak ?? selectedWelcomeSpeak.value)
    runtime.stage.recommended_prompts = normalizeRecommendedPrompts(data.recommended_prompts ?? selectedRecommendedPrompts.value).slice(0, 4)
    selectedMicX.value = runtime.stage.mic_x
    selectedMicY.value = runtime.stage.mic_y
    selectedMicPreset.value = runtime.stage.mic_preset
    selectedWelcomeText.value = runtime.stage.welcome_text
    selectedWelcomeSpeak.value = runtime.stage.welcome_speak
    selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
    return data
  } catch (error) {
    stageError.value = error.message
    throw error
  } finally {
    applyingStage.value = false
  }
}

async function loadBackgrounds() {
  backgrounds.loading = true
  backgrounds.error = ''
  try {
    const [activeResponse, archivedResponse] = await Promise.all([
      fetch('/api/backgrounds'),
      fetch('/api/backgrounds/deleted')
    ])
    const [data, archived] = await Promise.all([
      parseJson(activeResponse),
      parseJson(archivedResponse)
    ])
    backgrounds.items = data.items || []
    backgrounds.archivedItems = archived.items || []
    backgrounds.background_id = data.background_id || ''
    return data
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.loading = false
  }
}

async function deleteBackground(backgroundId) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const result = await parseJson(await fetch(`/api/backgrounds/${encodeURIComponent(backgroundId)}`, {
      method: 'DELETE'
    }))
    await loadBackgrounds()
    return result
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function restoreBackground(archiveName) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const result = await parseJson(await fetch(`/api/backgrounds/deleted/${encodeURIComponent(archiveName)}/restore`, {
      method: 'POST'
    }))
    await loadBackgrounds()
    return result
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function uploadBackground(file) {
  if (!file) throw new Error('請先選擇背景檔案')
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const form = new FormData()
    form.append('background', file)
    const item = await parseJson(await fetch('/api/backgrounds', { method: 'POST', body: form }))
    await loadBackgrounds()
    return item
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

async function selectBackground(backgroundId) {
  backgrounds.busy = true
  backgrounds.error = ''
  try {
    const data = await parseJson(await fetch('/api/background', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ background_id: backgroundId })
    }))
    backgrounds.background_id = data.background_id || ''
    runtime.stage.background_id = backgrounds.background_id
    return data
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds.busy = false
  }
}

export function useStageSettings() {
  return {
    applyingStage,
    backgrounds,
    loadBackgrounds,
    uploadBackground,
    selectBackground,
    deleteBackground,
    restoreBackground,
    stageError,
    selectedStageCaptionMaxChars,
    selectedStageIdleResetSeconds,
    stageIdleResetError,
    selectedCaptionX,
    selectedCaptionY,
    selectedCaptionWidth,
    selectedBoardStyle,
    selectedBoardWidth,
    selectedBoardHeight,
    selectedBoardTransparency,
    selectedBoardX,
    selectedBoardY,
    selectedBoardPreset,
    selectedBoardPreview,
    isStageConfiguring,
    selectedBoardOpenX,
    selectedBoardOpenY,
    selectedMicX,
    selectedMicY,
    selectedMicPreset,
    selectedWelcomeText,
    selectedWelcomeSpeak,
    selectedRecommendedPrompts,
    stageWelcomeError,
    stageRecommendedPromptsError,
    addRecommendedPrompt,
    removeRecommendedPrompt,
    boardSizeError,
    selectBoardPreset,
    markBoardPositionCustom,
    selectMicPreset,
    markMicPositionCustom,
    stageCaptionLengthError,
    stageDirty,
    composerDraft,
    applyStageSettings
  }
}
