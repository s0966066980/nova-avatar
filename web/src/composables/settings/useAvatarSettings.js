// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { computed, reactive, ref } from 'vue'
import { parseDeferredJson, parseJson, pendingSettings, reloadRuntimeSettings, runtime } from './settingsApi.js'

const QUALITY_DEFAULTS = {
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

function mergeQuality(raw) {
  const value = raw || {}
  return {
    mouth_sharpen: Number(value.mouth_sharpen ?? QUALITY_DEFAULTS.mouth_sharpen),
    paste_interpolation: value.paste_interpolation || QUALITY_DEFAULTS.paste_interpolation,
    musetalk: { ...QUALITY_DEFAULTS.musetalk, ...(value.musetalk || {}) }
  }
}

const archivedCharacters = reactive({ items: [] })
const applyingAvatar = ref(false)
const selectedEngine = ref('')
const selectedAvatarId = ref('')
const faceDetectors = computed(() => (
  Array.isArray(runtime.avatar?.face_detectors) ? runtime.avatar.face_detectors : []
))
const selectedFaceDetector = ref('s3fd')

const filteredCharacters = computed(() => {
  if (!selectedEngine.value) return runtime.characters
  return runtime.characters.filter((item) => item.type === selectedEngine.value)
})

const avatarDirty = computed(() => (
  Boolean(selectedEngine.value && selectedAvatarId.value) &&
  (selectedEngine.value !== runtime.avatar.type || selectedAvatarId.value !== runtime.avatar.avatar_id)
))

const selectedEngineInfo = computed(() => {
  return runtime.engines.find((item) => item.id === selectedEngine.value) || null
})

const qualityDraft = reactive(mergeQuality())
const applyingQuality = ref(false)
const qualityError = ref('')

const selectedOutputHeight = ref(0)
const applyingVideo = ref(false)
const videoError = ref('')
const videoDirty = computed(() => selectedOutputHeight.value !== runtime.video.max_height)
const outputHeightOptions = computed(() => {
  const values = [...runtime.video.height_options]
  for (const height of [runtime.video.max_height, selectedOutputHeight.value]) {
    if (!values.includes(height)) values.unshift(height)
  }
  return values
})
const outputDimensions = computed(() => {
  const { source_width: width, source_height: height } = runtime.video
  if (!width || !height) return ''
  const limit = selectedOutputHeight.value
  if (!limit || limit >= height) return `${width} × ${height}`
  const outputHeight = Math.max(2, Math.floor(limit / 2) * 2)
  const outputWidth = Math.max(2, Math.floor(Math.round(width * outputHeight / height) / 2) * 2)
  return `${outputWidth} × ${outputHeight}`
})

function assignQualityDraft(value) {
  const merged = mergeQuality(value)
  qualityDraft.mouth_sharpen = merged.mouth_sharpen
  qualityDraft.paste_interpolation = merged.paste_interpolation
  Object.assign(qualityDraft.musetalk, merged.musetalk)
}

const qualityDirty = computed(() => (
  JSON.stringify(mergeQuality(qualityDraft)) !== JSON.stringify(mergeQuality(runtime.avatar_quality))
))

const importing = ref(false)
const importJob = ref(null)
const importError = ref('')

const musetalkWeights = reactive({
  active: '',
  items: [],
  archived: []
})
const selectedWeightsId = ref('')
const pendingWeightsId = ref('')
const applyingWeights = ref(false)
const uploadingWeights = ref(false)
const weightsError = ref('')
const weightsDirty = computed(() => (
  musetalkWeights.items.some((item) => item.id === selectedWeightsId.value) &&
  selectedWeightsId.value !== musetalkWeights.active
))

function assignMusetalkWeights(raw, { preserveSelection = false } = {}) {
  const value = raw && typeof raw === 'object' ? raw : {}
  const active = typeof value.active === 'string' ? value.active : ''
  const pending = typeof value.pending === 'string' ? value.pending : ''
  const items = Array.isArray(value.items) ? value.items : []
  const archived = Array.isArray(value.archived) ? value.archived : []
  musetalkWeights.active = active
  musetalkWeights.items = items
  musetalkWeights.archived = archived
  runtime.avatar.musetalk_weights = { active, pending, items, archived }
  if (!pendingSettings.items.includes('MuseTalk 權重')) {
    pendingWeightsId.value = ''
  } else if (typeof value.pending === 'string') {
    pendingWeightsId.value = pending
  }
  if (preserveSelection && items.some((item) => item.id === selectedWeightsId.value)) {
    return
  }
  selectedWeightsId.value = active
}

export function applyAvatarSnapshot(data) {
  const incomingAvatar = data.avatar || {}
  runtime.avatar = {
    type: incomingAvatar.type || '',
    avatar_id: incomingAvatar.avatar_id || '',
    face_detectors: Array.isArray(incomingAvatar.face_detectors) ? incomingAvatar.face_detectors : [],
    musetalk_weights: incomingAvatar.musetalk_weights || { active: '', items: [], archived: [] }
  }
  assignMusetalkWeights(runtime.avatar.musetalk_weights)
  Object.assign(runtime.video, data.video || {})
  selectedOutputHeight.value = runtime.video.max_height
  runtime.avatar_quality = mergeQuality(data.avatar_quality)
  assignQualityDraft(runtime.avatar_quality)
  runtime.engines = data.engines || []
  runtime.characters = data.characters || []
  runtime.session_count = data.session_count || 0
  runtime.switching = Boolean(data.switching)
  runtime.ready = Boolean(data.ready)
  runtime.model_ready = Boolean(data.model_ready)
  selectedEngine.value = runtime.avatar.type
  selectedAvatarId.value = runtime.avatar.avatar_id
  if (
    !selectedFaceDetector.value ||
    (runtime.avatar.face_detectors.length > 0 &&
      !runtime.avatar.face_detectors.some((item) => item.id === selectedFaceDetector.value && item.available !== false))
  ) {
    selectedFaceDetector.value = 's3fd'
  }
}

async function applyVideoSettings() {
  applyingVideo.value = true
  videoError.value = ''
  try {
    const data = await parseJson(await fetch('/api/avatar/output', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_height: selectedOutputHeight.value })
    }))
    Object.assign(runtime.video, data)
    selectedOutputHeight.value = data.max_height
    return data
  } catch (error) {
    videoError.value = error.message
    throw error
  } finally {
    applyingVideo.value = false
  }
}

async function applyMouthQuality() {
  applyingQuality.value = true
  qualityError.value = ''
  try {
    const data = await parseJson(await fetch('/api/avatar/quality', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(mergeQuality(qualityDraft))
    }))
    runtime.avatar_quality = mergeQuality(data)
    assignQualityDraft(data)
    return data
  } catch (error) {
    qualityError.value = error.message
    throw error
  } finally {
    applyingQuality.value = false
  }
}

async function importCharacter({
  file,
  engine,
  avatarId,
  overwrite = false,
  greenScreen = true,
  faceDetector = 's3fd'
}) {
  if (!file) {
    throw new Error('請選擇影片檔案')
  }
  importing.value = true
  importError.value = ''
  importJob.value = { status: 'queued', progress: 0, message: '正在上傳影片' }
  try {
    const form = new FormData()
    form.append('type', engine)
    form.append('face_detector', faceDetector || 's3fd')
    form.append('green_screen', engine === 'musetalk' && greenScreen ? 'true' : 'false')
    if (avatarId) form.append('avatar_id', avatarId)
    if (overwrite) form.append('overwrite', 'true')
    form.append('quality', JSON.stringify(mergeQuality(qualityDraft)))
    form.append('video', file)

    const started = await parseJson(await fetch('/api/avatars/import', {
      method: 'POST',
      body: form
    }))
    importJob.value = started
    return await pollImportJob(started.id)
  } catch (error) {
    importError.value = error.message
    throw error
  } finally {
    importing.value = false
  }
}

async function deleteCharacter(avatarId) {
  const data = await parseJson(await fetch(`/api/avatars/${encodeURIComponent(avatarId)}`, { method: 'DELETE' }))
  await reloadRuntimeSettings()
  await loadArchivedCharacters()
  return data
}

async function loadArchivedCharacters() {
  const data = await parseJson(await fetch('/api/avatars/deleted'))
  archivedCharacters.items = data.items || []
  return data
}

async function restoreCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}/restore`, {
    method: 'POST'
  }))
  await Promise.all([reloadRuntimeSettings(), loadArchivedCharacters()])
  return data
}

async function permanentlyDeleteCharacter(archiveName) {
  const data = await parseJson(await fetch(`/api/avatars/deleted/${encodeURIComponent(archiveName)}`, {
    method: 'DELETE'
  }))
  await loadArchivedCharacters()
  return data
}

async function pollImportJob(jobId) {
  const started = Date.now()
  while (Date.now() - started < 30 * 60 * 1000) {
    const data = await parseJson(await fetch(`/api/avatars/import/${jobId}`))
    importJob.value = data
    if (data.status === 'done') {
      return data
    }
    if (data.status === 'failed') {
      throw new Error(data.error || data.message || '製作失敗')
    }
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  throw new Error('製作超時，請檢視後端日誌')
}

async function applyAvatar(engine = selectedEngine.value, avatarId = selectedAvatarId.value) {
  applyingAvatar.value = true
  try {
    const result = await parseDeferredJson(await fetch('/api/avatar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: engine, avatar_id: avatarId })
    }))
    const data = result.data || {}
    if (result.pending) {
      return { ...data, pending: true, msg: result.msg }
    }
    runtime.avatar.type = data.type
    runtime.avatar.avatar_id = data.avatar_id
    runtime.model_ready = true
    selectedEngine.value = data.type
    selectedAvatarId.value = data.avatar_id
    return data
  } finally {
    applyingAvatar.value = false
  }
}

async function applyMusetalkWeights(weightsId = selectedWeightsId.value) {
  applyingWeights.value = true
  weightsError.value = ''
  try {
    const result = await parseDeferredJson(await fetch('/api/avatar/musetalk/weights', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ weights: weightsId })
    }))
    if (result.data) {
      assignMusetalkWeights(result.data, { preserveSelection: result.pending })
    }
    if (result.pending) {
      pendingWeightsId.value = weightsId
      return { ...(result.data || {}), pending: true, msg: result.msg }
    }
    pendingWeightsId.value = ''
    return result.data
  } catch (error) {
    weightsError.value = error.message
    throw error
  } finally {
    applyingWeights.value = false
  }
}

async function uploadMusetalkWeights({ name, description = '', config, unet }) {
  uploadingWeights.value = true
  weightsError.value = ''
  try {
    const form = new FormData()
    form.append('name', String(name || '').trim())
    form.append('description', String(description || '').trim())
    form.append('config', config)
    form.append('unet', unet)
    const data = await parseJson(await fetch('/api/avatar/musetalk/weights/upload', {
      method: 'POST',
      body: form
    }))
    assignMusetalkWeights(data, { preserveSelection: true })
    return data
  } catch (error) {
    weightsError.value = error.message
    throw error
  } finally {
    uploadingWeights.value = false
  }
}

async function deleteMusetalkWeights(weightsId) {
  weightsError.value = ''
  try {
    const data = await parseJson(await fetch(`/api/avatar/musetalk/weights/${encodeURIComponent(weightsId)}`, {
      method: 'DELETE'
    }))
    assignMusetalkWeights(data, { preserveSelection: selectedWeightsId.value !== weightsId })
    if (pendingWeightsId.value === weightsId) {
      pendingWeightsId.value = ''
    }
    return data
  } catch (error) {
    weightsError.value = error.message
    throw error
  }
}

async function loadArchivedMusetalkWeights() {
  const data = await parseJson(await fetch('/api/avatar/musetalk/weights/deleted'))
  musetalkWeights.archived = Array.isArray(data?.items) ? data.items : []
  runtime.avatar.musetalk_weights = {
    active: musetalkWeights.active,
    items: musetalkWeights.items,
    archived: musetalkWeights.archived
  }
  return data
}

async function restoreMusetalkWeights(archiveName) {
  weightsError.value = ''
  try {
    const data = await parseJson(await fetch(`/api/avatar/musetalk/weights/deleted/${encodeURIComponent(archiveName)}/restore`, {
      method: 'POST'
    }))
    assignMusetalkWeights(data, { preserveSelection: true })
    return data
  } catch (error) {
    weightsError.value = error.message
    throw error
  }
}

async function purgeMusetalkWeights(archiveName) {
  weightsError.value = ''
  try {
    const data = await parseJson(await fetch(`/api/avatar/musetalk/weights/deleted/${encodeURIComponent(archiveName)}`, {
      method: 'DELETE'
    }))
    assignMusetalkWeights(data, { preserveSelection: true })
    return data
  } catch (error) {
    weightsError.value = error.message
    throw error
  }
}

function selectEngine(engineId) {
  selectedEngine.value = engineId
  const candidates = runtime.characters.filter((item) => item.type === engineId)
  if (candidates.length === 0) {
    selectedAvatarId.value = ''
    return
  }
  if (!candidates.some((item) => item.id === selectedAvatarId.value)) {
    selectedAvatarId.value = candidates[0].id
  }
}

function selectCharacter(avatarId) {
  const character = runtime.characters.find((item) => item.id === avatarId)
  if (!character) return
  selectedEngine.value = character.type
  selectedAvatarId.value = character.id
}

export function useAvatarSettings() {
  return {
    applyingAvatar,
    archivedCharacters,
    loadArchivedCharacters,
    deleteCharacter,
    restoreCharacter,
    permanentlyDeleteCharacter,
    selectedEngine,
    selectedAvatarId,
    faceDetectors,
    selectedFaceDetector,
    filteredCharacters,
    avatarDirty,
    selectedEngineInfo,
    applyAvatar,
    applyVideoSettings,
    applyMouthQuality,
    selectedOutputHeight,
    outputHeightOptions,
    outputDimensions,
    videoDirty,
    applyingVideo,
    videoError,
    qualityDraft,
    qualityDirty,
    applyingQuality,
    qualityError,
    importCharacter,
    importing,
    importJob,
    importError,
    selectEngine,
    selectCharacter,
    musetalkWeights,
    selectedWeightsId,
    pendingWeightsId,
    applyingWeights,
    uploadingWeights,
    weightsError,
    weightsDirty,
    applyMusetalkWeights,
    uploadMusetalkWeights,
    deleteMusetalkWeights,
    loadArchivedMusetalkWeights,
    restoreMusetalkWeights,
    purgeMusetalkWeights
  }
}
