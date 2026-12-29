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
const DEFAULT_GREETING_MODE = 'scripts'
const MAX_GREETING_PROMPT_CHARS = 12000
const DEFAULT_WELCOME_MIN_CHARS = 20
const DEFAULT_WELCOME_MAX_CHARS = 60
const MIN_WELCOME_CHARS = 1
const MAX_WELCOME_CHARS = 500
const DEFAULT_RECOMMENDED_PROMPTS_COUNT = 4
const MIN_RECOMMENDED_PROMPTS_COUNT = 1
const MAX_RECOMMENDED_PROMPTS_COUNT = 4
const DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS = 24
const MIN_RECOMMENDED_PROMPTS_MAX_CHARS = 6
const MAX_RECOMMENDED_PROMPTS_MAX_CHARS = 200
const DEFAULT_RECOMMENDED_PROMPTS_USE_KB = true

const selectedWelcomeText = ref('')
const selectedWelcomeSpeak = ref(false)
const selectedWelcomeMode = ref(DEFAULT_GREETING_MODE)
const selectedWelcomePrompt = ref('')
const selectedWelcomeMinChars = ref(DEFAULT_WELCOME_MIN_CHARS)
const selectedWelcomeMaxChars = ref(DEFAULT_WELCOME_MAX_CHARS)
const selectedRecommendedPrompts = ref([])
const selectedRecommendedPromptsMode = ref(DEFAULT_GREETING_MODE)
const selectedRecommendedPromptsPrompt = ref('')
const selectedRecommendedPromptsCount = ref(DEFAULT_RECOMMENDED_PROMPTS_COUNT)
const selectedRecommendedPromptsMaxChars = ref(DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS)
const selectedRecommendedPromptsUseKb = ref(DEFAULT_RECOMMENDED_PROMPTS_USE_KB)

const previewingWelcome = ref(false)
const welcomePreviewError = ref('')
const welcomePreview = ref(null)
const previewingRecommendedPrompts = ref(false)
const recommendedPromptsPreviewError = ref('')
const recommendedPromptsPreview = ref(null)

function normalizeGreetingMode(value) {
  return String(value || '').trim() === 'ai' ? 'ai' : 'scripts'
}

function isIntInRange(value, min, max) {
  if (typeof value === 'boolean' || value === '' || value === null || value === undefined) return false
  const num = Number(value)
  return Number.isInteger(num) && num >= min && num <= max
}

function resolveInt(value, fallback) {
  if (value === undefined || value === null || value === '') return fallback
  return Number(value)
}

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

const stageWelcomeRangeError = computed(() => {
  if (
    !isIntInRange(selectedWelcomeMinChars.value, MIN_WELCOME_CHARS, MAX_WELCOME_CHARS) ||
    !isIntInRange(selectedWelcomeMaxChars.value, MIN_WELCOME_CHARS, MAX_WELCOME_CHARS)
  ) {
    return true
  }
  return Number(selectedWelcomeMinChars.value) > Number(selectedWelcomeMaxChars.value)
})

const stageWelcomePromptError = computed(() => {
  const prompt = selectedWelcomePrompt.value.trim()
  if (prompt.length > MAX_GREETING_PROMPT_CHARS) return true
  return selectedWelcomeMode.value === 'ai' && !prompt
})

const stageRecommendedPromptsError = computed(() => {
  const cleaned = normalizeRecommendedPrompts(selectedRecommendedPrompts.value)
  return cleaned.length > 4 || cleaned.some((item) => item.length > 200)
})

const stageRecommendedPromptsConfigError = computed(() => (
  !isIntInRange(selectedRecommendedPromptsCount.value, MIN_RECOMMENDED_PROMPTS_COUNT, MAX_RECOMMENDED_PROMPTS_COUNT) ||
  !isIntInRange(selectedRecommendedPromptsMaxChars.value, MIN_RECOMMENDED_PROMPTS_MAX_CHARS, MAX_RECOMMENDED_PROMPTS_MAX_CHARS)
))

const stageRecommendedPromptsPromptError = computed(() => {
  const prompt = selectedRecommendedPromptsPrompt.value.trim()
  if (prompt.length > MAX_GREETING_PROMPT_CHARS) return true
  return selectedRecommendedPromptsMode.value === 'ai' && !prompt
})

const stageGreetingInvalid = computed(() => (
  stageWelcomeError.value ||
  stageWelcomeRangeError.value ||
  stageWelcomePromptError.value ||
  stageRecommendedPromptsError.value ||
  stageRecommendedPromptsConfigError.value ||
  stageRecommendedPromptsPromptError.value
))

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
  !stageGreetingInvalid.value &&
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
    Number(selectedBoardTransparency.value) !== Number(runtime.stage.board_transparency ?? 28) ||
    Number(selectedBoardX.value) !== Number(runtime.stage.board_x ?? 100) ||
    Number(selectedBoardY.value) !== Number(runtime.stage.board_y ?? 0) ||
    selectedBoardPreset.value !== (runtime.stage.board_preset || 'tr') ||
    Boolean(selectedBoardPreview.value) !== Boolean(runtime.stage.board_preview) ||
    Number(selectedBoardOpenX.value) !== Number(runtime.stage.board_open_x ?? 50) ||
    Number(selectedBoardOpenY.value) !== Number(runtime.stage.board_open_y ?? 8) ||
    Number(selectedMicX.value) !== Number(runtime.stage.mic_x ?? 50) ||
    Number(selectedMicY.value) !== Number(runtime.stage.mic_y ?? 62) ||
    selectedMicPreset.value !== (runtime.stage.mic_preset || 'custom') ||
    selectedWelcomeText.value.trim() !== String(runtime.stage.welcome_text || '').trim() ||
    Boolean(selectedWelcomeSpeak.value) !== Boolean(runtime.stage.welcome_speak) ||
    normalizeGreetingMode(selectedWelcomeMode.value) !== normalizeGreetingMode(runtime.stage.welcome_mode) ||
    selectedWelcomePrompt.value.trim() !== String(runtime.stage.welcome_prompt || '').trim() ||
    Number(selectedWelcomeMinChars.value) !== Number(runtime.stage.welcome_min_chars ?? DEFAULT_WELCOME_MIN_CHARS) ||
    Number(selectedWelcomeMaxChars.value) !== Number(runtime.stage.welcome_max_chars ?? DEFAULT_WELCOME_MAX_CHARS) ||
    JSON.stringify(normalizeRecommendedPrompts(selectedRecommendedPrompts.value)) !== JSON.stringify(normalizeRecommendedPrompts(runtime.stage.recommended_prompts)) ||
    normalizeGreetingMode(selectedRecommendedPromptsMode.value) !== normalizeGreetingMode(runtime.stage.recommended_prompts_mode) ||
    selectedRecommendedPromptsPrompt.value.trim() !== String(runtime.stage.recommended_prompts_prompt || '').trim() ||
    Number(selectedRecommendedPromptsCount.value) !== Number(runtime.stage.recommended_prompts_count ?? DEFAULT_RECOMMENDED_PROMPTS_COUNT) ||
    Number(selectedRecommendedPromptsMaxChars.value) !== Number(runtime.stage.recommended_prompts_max_chars ?? DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS) ||
    Boolean(selectedRecommendedPromptsUseKb.value) !== Boolean(runtime.stage.recommended_prompts_use_kb ?? DEFAULT_RECOMMENDED_PROMPTS_USE_KB)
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
    welcome_mode: normalizeGreetingMode(data.stage?.welcome_mode),
    welcome_prompt: String(data.stage?.welcome_prompt || '').trim(),
    welcome_min_chars: resolveInt(data.stage?.welcome_min_chars, DEFAULT_WELCOME_MIN_CHARS),
    welcome_max_chars: resolveInt(data.stage?.welcome_max_chars, DEFAULT_WELCOME_MAX_CHARS),
    recommended_prompts: normalizeRecommendedPrompts(data.stage?.recommended_prompts).slice(0, 4),
    recommended_prompts_mode: normalizeGreetingMode(data.stage?.recommended_prompts_mode),
    recommended_prompts_prompt: String(data.stage?.recommended_prompts_prompt || '').trim(),
    recommended_prompts_count: resolveInt(data.stage?.recommended_prompts_count, DEFAULT_RECOMMENDED_PROMPTS_COUNT),
    recommended_prompts_max_chars: resolveInt(data.stage?.recommended_prompts_max_chars, DEFAULT_RECOMMENDED_PROMPTS_MAX_CHARS),
    recommended_prompts_use_kb: data.stage?.recommended_prompts_use_kb === undefined || data.stage?.recommended_prompts_use_kb === null
      ? DEFAULT_RECOMMENDED_PROMPTS_USE_KB
      : Boolean(data.stage.recommended_prompts_use_kb)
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
  selectedWelcomeMode.value = runtime.stage.welcome_mode
  selectedWelcomePrompt.value = runtime.stage.welcome_prompt
  selectedWelcomeMinChars.value = runtime.stage.welcome_min_chars
  selectedWelcomeMaxChars.value = runtime.stage.welcome_max_chars
  selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
  selectedRecommendedPromptsMode.value = runtime.stage.recommended_prompts_mode
  selectedRecommendedPromptsPrompt.value = runtime.stage.recommended_prompts_prompt
  selectedRecommendedPromptsCount.value = runtime.stage.recommended_prompts_count
  selectedRecommendedPromptsMaxChars.value = runtime.stage.recommended_prompts_max_chars
  selectedRecommendedPromptsUseKb.value = runtime.stage.recommended_prompts_use_kb
}

function selectBoardPreset(preset) {
  selectedBoardPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedBoardX.value = point[0]
    selectedBoardY.value = point[1]
  }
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
        welcome_mode: normalizeGreetingMode(selectedWelcomeMode.value),
        welcome_prompt: selectedWelcomePrompt.value.trim(),
        welcome_min_chars: Number(selectedWelcomeMinChars.value),
        welcome_max_chars: Number(selectedWelcomeMaxChars.value),
        recommended_prompts: normalizeRecommendedPrompts(selectedRecommendedPrompts.value).slice(0, 4),
        recommended_prompts_mode: normalizeGreetingMode(selectedRecommendedPromptsMode.value),
        recommended_prompts_prompt: selectedRecommendedPromptsPrompt.value.trim(),
        recommended_prompts_count: Number(selectedRecommendedPromptsCount.value),
        recommended_prompts_max_chars: Number(selectedRecommendedPromptsMaxChars.value),
        recommended_prompts_use_kb: Boolean(selectedRecommendedPromptsUseKb.value)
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
    runtime.stage.welcome_mode = normalizeGreetingMode(data.welcome_mode ?? selectedWelcomeMode.value)
    runtime.stage.welcome_prompt = String(data.welcome_prompt ?? selectedWelcomePrompt.value).trim()
    runtime.stage.welcome_min_chars = resolveInt(data.welcome_min_chars, Number(selectedWelcomeMinChars.value))
    runtime.stage.welcome_max_chars = resolveInt(data.welcome_max_chars, Number(selectedWelcomeMaxChars.value))
    runtime.stage.recommended_prompts = normalizeRecommendedPrompts(data.recommended_prompts ?? selectedRecommendedPrompts.value).slice(0, 4)
    runtime.stage.recommended_prompts_mode = normalizeGreetingMode(data.recommended_prompts_mode ?? selectedRecommendedPromptsMode.value)
    runtime.stage.recommended_prompts_prompt = String(data.recommended_prompts_prompt ?? selectedRecommendedPromptsPrompt.value).trim()
    runtime.stage.recommended_prompts_count = resolveInt(data.recommended_prompts_count, Number(selectedRecommendedPromptsCount.value))
    runtime.stage.recommended_prompts_max_chars = resolveInt(data.recommended_prompts_max_chars, Number(selectedRecommendedPromptsMaxChars.value))
    runtime.stage.recommended_prompts_use_kb = data.recommended_prompts_use_kb === undefined || data.recommended_prompts_use_kb === null
      ? Boolean(selectedRecommendedPromptsUseKb.value)
      : Boolean(data.recommended_prompts_use_kb)
    selectedMicX.value = runtime.stage.mic_x
    selectedMicY.value = runtime.stage.mic_y
    selectedMicPreset.value = runtime.stage.mic_preset
    selectedWelcomeText.value = runtime.stage.welcome_text
    selectedWelcomeSpeak.value = runtime.stage.welcome_speak
    selectedWelcomeMode.value = runtime.stage.welcome_mode
    selectedWelcomePrompt.value = runtime.stage.welcome_prompt
    selectedWelcomeMinChars.value = runtime.stage.welcome_min_chars
    selectedWelcomeMaxChars.value = runtime.stage.welcome_max_chars
    selectedRecommendedPrompts.value = [...runtime.stage.recommended_prompts]
    selectedRecommendedPromptsMode.value = runtime.stage.recommended_prompts_mode
    selectedRecommendedPromptsPrompt.value = runtime.stage.recommended_prompts_prompt
    selectedRecommendedPromptsCount.value = runtime.stage.recommended_prompts_count
    selectedRecommendedPromptsMaxChars.value = runtime.stage.recommended_prompts_max_chars
    selectedRecommendedPromptsUseKb.value = runtime.stage.recommended_prompts_use_kb
    return data
  } catch (error) {
    stageError.value = error.message
    throw error
  } finally {
    applyingStage.value = false
  }
}

async function previewStageWelcome(locale) {
  previewingWelcome.value = true
  welcomePreviewError.value = ''
  try {
    const cleanLocale = String(locale || '').trim()
    const payload = {
      welcome_mode: normalizeGreetingMode(selectedWelcomeMode.value),
      welcome_text: selectedWelcomeText.value.trim(),
      welcome_prompt: selectedWelcomePrompt.value.trim(),
      welcome_min_chars: Number(selectedWelcomeMinChars.value),
      welcome_max_chars: Number(selectedWelcomeMaxChars.value)
    }
    if (cleanLocale) payload.locale = cleanLocale
    const data = await parseJson(await fetch('/api/stage/welcome/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    const normalized = {
      text: String(data?.text ?? ''),
      length: Number(data?.length ?? 0),
      in_range: Boolean(data?.in_range),
      attempts: Number(data?.attempts ?? 1),
      mode: normalizeGreetingMode(data?.mode ?? selectedWelcomeMode.value)
    }
    welcomePreview.value = normalized
    return normalized
  } catch (error) {
    welcomePreviewError.value = error.message
    throw error
  } finally {
    previewingWelcome.value = false
  }
}

async function previewRecommendedPrompts(locale) {
  previewingRecommendedPrompts.value = true
  recommendedPromptsPreviewError.value = ''
  try {
    const cleanLocale = String(locale || '').trim()
    const payload = {
      recommended_prompts_mode: normalizeGreetingMode(selectedRecommendedPromptsMode.value),
      recommended_prompts: normalizeRecommendedPrompts(selectedRecommendedPrompts.value).slice(0, 4),
      recommended_prompts_prompt: selectedRecommendedPromptsPrompt.value.trim(),
      recommended_prompts_count: Number(selectedRecommendedPromptsCount.value),
      recommended_prompts_max_chars: Number(selectedRecommendedPromptsMaxChars.value),
      recommended_prompts_use_kb: Boolean(selectedRecommendedPromptsUseKb.value)
    }
    if (cleanLocale) payload.locale = cleanLocale
    const data = await parseJson(await fetch('/api/stage/recommended-prompts/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    const items = normalizeRecommendedPrompts(data?.items).slice(0, 4)
    const normalized = {
      items,
      count: Number(data?.count ?? items.length),
      attempts: Number(data?.attempts ?? 1),
      used_kb: Boolean(data?.used_kb),
      kb_names: Array.isArray(data?.kb_names)
        ? data.kb_names.map((name) => String(name || '').trim()).filter(Boolean)
        : [],
      mode: normalizeGreetingMode(data?.mode ?? selectedRecommendedPromptsMode.value)
    }
    recommendedPromptsPreview.value = normalized
    return normalized
  } catch (error) {
    recommendedPromptsPreviewError.value = error.message
    throw error
  } finally {
    previewingRecommendedPrompts.value = false
  }
}

function promoteWelcomePreviewToFixed() {
  const text = String(welcomePreview.value?.text || '').trim()
  if (!text) return false
  selectedWelcomeText.value = text
  selectedWelcomeMode.value = 'scripts'
  return true
}

function promoteRecommendedPromptsPreviewToFixed() {
  const items = normalizeRecommendedPrompts(recommendedPromptsPreview.value?.items).slice(0, 4)
  if (!items.length) return false
  selectedRecommendedPrompts.value = items
  selectedRecommendedPromptsMode.value = 'scripts'
  return true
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
    selectedWelcomeMode,
    selectedWelcomePrompt,
    selectedWelcomeMinChars,
    selectedWelcomeMaxChars,
    selectedRecommendedPrompts,
    selectedRecommendedPromptsMode,
    selectedRecommendedPromptsPrompt,
    selectedRecommendedPromptsCount,
    selectedRecommendedPromptsMaxChars,
    selectedRecommendedPromptsUseKb,
    stageWelcomeError,
    stageWelcomeRangeError,
    stageWelcomePromptError,
    stageRecommendedPromptsError,
    stageRecommendedPromptsConfigError,
    stageRecommendedPromptsPromptError,
    stageGreetingInvalid,
    previewingWelcome,
    welcomePreviewError,
    welcomePreview,
    previewingRecommendedPrompts,
    recommendedPromptsPreviewError,
    recommendedPromptsPreview,
    previewStageWelcome,
    previewRecommendedPrompts,
    promoteWelcomePreviewToFixed,
    promoteRecommendedPromptsPreviewToFixed,
    addRecommendedPrompt,
    removeRecommendedPrompt,
    selectBoardPreset,
    selectMicPreset,
    markMicPositionCustom,
    stageDirty,
    composerDraft,
    applyStageSettings
  }
}
