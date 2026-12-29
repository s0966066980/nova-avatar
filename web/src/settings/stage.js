// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Stage settings: the questions behind the pictures, boards and visitor timing, and the stage backgrounds.
// The store in composables/useRuntimeSettings.js composes this with the other settings.

import { t } from '../composables/useI18n.js'
import { computed, reactive, ref } from 'vue'
import { parseJson, runtime } from './shared.js'
import { composerDefaults, composerSettings } from '../conversationAttachments.js'

export const backgrounds = reactive({ items: [], archivedItems: [], background_id: '', loading: false, busy: false, error: '' })

export const selectedVisitorResetSeconds = ref(60)

export const selectedClearDisplaySeconds = ref(15)

export const composerDraft = reactive({ ...composerDefaults })

// 點圖提問：各版本的四張圖，以及使用中的版本。
export const askDraft = reactive({ sets: [], active: 0 })

const askSnapshot = (sets, active) => JSON.stringify([sets, active])

export function assignAskSets(stage) {
  runtime.stage.ask_sets = stage?.ask_sets || []
  runtime.stage.ask_set = stage?.ask_set || 0
  askDraft.sets = JSON.parse(JSON.stringify(runtime.stage.ask_sets))
  askDraft.active = runtime.stage.ask_set
}

export const askError = computed(() => (askDraft.sets.some(set =>
  !set.name.trim() || set.items.some(item => !item.question.trim()))
  ? t('點圖提問的版本名稱與四個問句都要填寫。') : ''))

export const selectedBoardStyle = ref('glass')

export const selectedBoardWidth = ref(252)

export const selectedBoardHeight = ref(300)

export const selectedBoardTransparency = ref(28)

export const selectedBoardX = ref(100)

export const selectedBoardY = ref(0)

export const selectedBoardPreset = ref('tr')

export const selectedBoardPreview = ref(false)

export const isStageConfiguring = ref(false)

export const selectedBoardOpenX = ref(50)

export const selectedBoardOpenY = ref(8)

export const BOARD_PRESETS = {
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

export const visitorResetError = computed(() => {
  const value = Number(selectedVisitorResetSeconds.value)
  return !Number.isInteger(value) || value < 3 || value > 300 || !Number.isInteger(selectedClearDisplaySeconds.value) || selectedClearDisplaySeconds.value < 1 || selectedClearDisplaySeconds.value > value
})

export const visitorError = ref('')

export const visitorDirty = computed(() => !visitorResetError.value && (selectedVisitorResetSeconds.value !== runtime.stage.idle_reset_seconds || selectedClearDisplaySeconds.value !== runtime.stage.clear_display_seconds))

export async function applyVisitorSettings() {
  if (visitorResetError.value) throw new Error(t('訪客對話重置時間必須介於 3–300 秒。'))
  visitorError.value = ''
  try {
    const data = await parseJson(await fetch('/api/stage', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ idle_reset_seconds: selectedVisitorResetSeconds.value, clear_display_seconds: selectedClearDisplaySeconds.value })
    }))
    runtime.stage.clear_display_seconds = Number(data.clear_display_seconds)
    runtime.stage.idle_reset_seconds = Number(data.idle_reset_seconds)
    selectedVisitorResetSeconds.value = runtime.stage.idle_reset_seconds
    selectedClearDisplaySeconds.value = Number(data.clear_display_seconds ?? 15)
    return data
  } catch (error) { visitorError.value = error.message; throw error }
}

export const boardSizeError = computed(() => {
  const width = Number(selectedBoardWidth.value)
  const height = Number(selectedBoardHeight.value)
  const transparency = Number(selectedBoardTransparency.value)
  const x = Number(selectedBoardX.value)
  const y = Number(selectedBoardY.value)
  return (
    !Number.isInteger(width) || width < 200 || width > 720 ||
    !Number.isInteger(height) || height < 180 || height > 720 ||
    !Number.isInteger(transparency) || transparency < 0 || transparency > 100 ||
    !Number.isInteger(x) || x < 0 || x > 100 ||
    !Number.isInteger(y) || y < 0 || y > 100
  )
})

export const stageDirty = computed(() => (
    Object.keys(composerDefaults).some(key => composerDraft[key] !== (runtime.stage[key] ?? composerDefaults[key])) ||
  askSnapshot(askDraft.sets, askDraft.active) !== askSnapshot(runtime.stage.ask_sets || [], runtime.stage.ask_set || 0) ||
  !boardSizeError.value &&
  (
    selectedBoardStyle.value !== (runtime.stage.board_style || 'glass') ||
    Number(selectedBoardWidth.value) !== Number(runtime.stage.board_width ?? 252) ||
    Number(selectedBoardHeight.value) !== Number(runtime.stage.board_height ?? 300) ||
    Number(selectedBoardTransparency.value) !== Number(runtime.stage.board_transparency ?? 28) ||
    Number(selectedBoardX.value) !== Number(runtime.stage.board_x ?? 100) ||
    Number(selectedBoardY.value) !== Number(runtime.stage.board_y ?? 0) ||
    selectedBoardPreset.value !== (runtime.stage.board_preset || 'tr') ||
    Boolean(selectedBoardPreview.value) !== Boolean(runtime.stage.board_preview) ||
    Number(selectedBoardOpenX.value) !== Number(runtime.stage.board_open_x ?? 50) ||
    Number(selectedBoardOpenY.value) !== Number(runtime.stage.board_open_y ?? 8)
  )
))

export function selectBoardPreset(preset) {
  selectedBoardPreset.value = preset
  const point = BOARD_PRESETS[preset]
  if (point) {
    selectedBoardX.value = point[0]
    selectedBoardY.value = point[1]
  }
}

export async function applyStageSettings() {
  const data = await parseJson(await fetch('/api/stage', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...composerDraft,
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
      ask_sets: askDraft.sets,
      ask_set: askDraft.active
    })
  }))
  Object.assign(runtime.stage, composerSettings(data))
  Object.assign(composerDraft, composerSettings(data))
  assignAskSets(data)
  runtime.stage.idle_reset_seconds = Number(data.idle_reset_seconds ?? selectedVisitorResetSeconds.value)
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
  return data
}

async function trackBackgrounds(flag, work) {
  backgrounds[flag] = true
  backgrounds.error = ''
  try {
    return await work()
  } catch (error) {
    backgrounds.error = error.message
    throw error
  } finally {
    backgrounds[flag] = false
  }
}

export const loadBackgrounds = () => trackBackgrounds('loading', async () => {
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
})

export const deleteBackground = (backgroundId) => trackBackgrounds('busy', async () => {
  const result = await parseJson(await fetch(`/api/backgrounds/${encodeURIComponent(backgroundId)}`, {
    method: 'DELETE'
  }))
  await loadBackgrounds()
  return result
})

export const restoreBackground = (archiveName) => trackBackgrounds('busy', async () => {
  const result = await parseJson(await fetch(`/api/backgrounds/deleted/${encodeURIComponent(archiveName)}/restore`, {
    method: 'POST'
  }))
  await loadBackgrounds()
  return result
})

export async function uploadBackground(file) {
  if (!file) throw new Error(t('請先選擇背景檔案'))
  return trackBackgrounds('busy', async () => {
    const form = new FormData()
    form.append('background', file)
    const item = await parseJson(await fetch('/api/backgrounds', { method: 'POST', body: form }))
    await loadBackgrounds()
    return item
  })
}

export const selectBackground = (backgroundId) => trackBackgrounds('busy', async () => {
  const data = await parseJson(await fetch('/api/background', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ background_id: backgroundId })
  }))
  backgrounds.background_id = data.background_id || ''
  runtime.stage.background_id = backgrounds.background_id
  return data
})
