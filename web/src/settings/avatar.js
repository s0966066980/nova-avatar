// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Avatar settings: the character library and import, the import's mouth quality and the MuseTalk weights.
// The store in composables/useRuntimeSettings.js composes this with the other settings.

import { t } from '../composables/useI18n.js'
import { computed, reactive, ref } from 'vue'
import { QUALITY_DEFAULTS, hooks, parseJson, runtime } from './shared.js'

export const archivedCharacters = reactive({ items: [] })

export const selectedAvatarId = ref('')

export function mergeQuality(raw) {
  const value = raw || {}
  return {
    mouth_sharpen: Number(value.mouth_sharpen ?? QUALITY_DEFAULTS.mouth_sharpen),
    paste_interpolation: value.paste_interpolation || QUALITY_DEFAULTS.paste_interpolation,
    musetalk: { ...QUALITY_DEFAULTS.musetalk, ...(value.musetalk || {}) }
  }
}

export const qualityDraft = reactive(mergeQuality())

export function assignQualityDraft(value) {
  const merged = mergeQuality(value)
  qualityDraft.mouth_sharpen = merged.mouth_sharpen
  qualityDraft.paste_interpolation = merged.paste_interpolation
  Object.assign(qualityDraft.musetalk, merged.musetalk)
}

export const selectedWeights = ref('')

export const applyingWeights = ref(false)

export const weightsDirty = computed(() => selectedWeights.value !== runtime.musetalk_weights.selected)

export function assignWeights(data) {
  runtime.musetalk_weights = { selected: data?.selected || '', items: data?.items || [], archived: data?.archived || [], can_upload: data?.can_upload === true }
  selectedWeights.value = runtime.musetalk_weights.selected
}

export async function loadMuseTalkWeights() {
  assignWeights(await parseJson(await fetch('/api/avatar/weights')))
}

export async function applyMuseTalkWeights() {
  applyingWeights.value = true
  try {
    const data = await parseJson(await fetch('/api/avatar/weights', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ weights: selectedWeights.value })
    }))
    if (data.pending) return data
    assignWeights(data)
    if (runtime.avatar.type === 'musetalk') runtime.model_ready = true
    return data
  } finally {
    applyingWeights.value = false
  }
}

export const uploadingWeights = ref(false)

export async function uploadMuseTalkWeights({ name, description, unet, config }) {
  uploadingWeights.value = true
  try {
    const form = new FormData()
    form.append('name', name)
    form.append('description', description)
    form.append('config', config)
    form.append('unet', unet)
    refreshWeights(await parseJson(await fetch('/api/avatar/weights/upload', { method: 'POST', body: form })))
  } finally {
    uploadingWeights.value = false
  }
}

export async function deleteMuseTalkWeights(id) {
  refreshWeights(await parseJson(await fetch(`/api/avatar/weights/${encodeURIComponent(id)}`, { method: 'DELETE' })))
}

export async function restoreMuseTalkWeights(archiveName) {
  const url = `/api/avatar/weights/deleted/${encodeURIComponent(archiveName)}/restore`
  refreshWeights(await parseJson(await fetch(url, { method: 'POST' })))
}

export async function purgeMuseTalkWeights(archiveName) {
  const url = `/api/avatar/weights/deleted/${encodeURIComponent(archiveName)}`
  refreshWeights(await parseJson(await fetch(url, { method: 'DELETE' })))
}

// Adding or removing a set must not discard a choice that is not applied yet.
function refreshWeights(data) {
  const choice = selectedWeights.value
  assignWeights(data)
  if (runtime.musetalk_weights.items.some(item => item.id === choice)) selectedWeights.value = choice
}

export const importing = ref(false)

export async function importCharacter({ file, engine, avatarId, overwrite = false, greenScreen = true, faceDetector = 's3fd' }) {
  if (!file) {
    throw new Error(t('請選擇影片檔案'))
  }
  importing.value = true
  try {
    const form = new FormData()
    form.append('type', engine)
    form.append('green_screen', engine === 'musetalk' && greenScreen ? 'true' : 'false')
    form.append('face_detector', faceDetector)
    if (avatarId) form.append('avatar_id', avatarId)
    if (overwrite) form.append('overwrite', 'true')
    form.append('quality', JSON.stringify(mergeQuality(qualityDraft)))
    // The server validates every field before storing the upload, so the video goes last.
    form.append('video', file)

    const started = await parseJson(await fetch('/api/avatars/import', {
      method: 'POST',
      body: form
    }))
    return await pollImportJob(started.id)
  } finally {
    importing.value = false
  }
}

export async function deleteCharacter(avatarId) {
  const data = await parseJson(await fetch(`/api/avatars/${encodeURIComponent(avatarId)}`, { method: 'DELETE' }))
  await hooks.reload()
  await loadArchivedCharacters()
  return data
}

export async function loadArchivedCharacters() {
  const data = await parseJson(await fetch('/api/avatars/deleted'))
  archivedCharacters.items = data.items || []
  return data
}

export async function restoreCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}/restore`, {
    method: 'POST'
  }))
  await Promise.all([hooks.reload(), loadArchivedCharacters()])
  return data
}

export async function permanentlyDeleteCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}`, {
    method: 'DELETE'
  }))
  await loadArchivedCharacters()
  return data
}

export async function pollImportJob(jobId) {
  const started = Date.now()
  while (Date.now() - started < 30 * 60 * 1000) {
    const data = await parseJson(await fetch(`/api/avatars/import/${jobId}`))
    if (data.status === 'done') {
      return data
    }
    if (data.status === 'failed') {
      throw new Error(t(data.error || data.message || '製作失敗'))
    }
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  throw new Error(t('製作超時，請檢視後端日誌'))
}
