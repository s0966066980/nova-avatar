// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { composerSettings } from '../conversationAttachments.js'
import { ref, watch } from 'vue'
import { hooks, parseJson, runtime } from '../settings/shared.js'
import {
  backgrounds,
  selectedStageCaptionMaxChars,
  selectedVisitorResetSeconds,
  selectedClearDisplaySeconds,
  composerDraft,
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
  stageCaptionLengthError,
  visitorResetError,
  visitorError,
  visitorDirty,
  applyVisitorSettings,
  boardSizeError,
  stageDirty,
  selectBoardPreset,
  selectMicPreset,
  markMicPositionCustom,
  applyStageSettings,
  loadBackgrounds,
  deleteBackground,
  restoreBackground,
  uploadBackground,
  selectBackground
} from '../settings/stage.js'
import {
  archivedCharacters,
  selectedAvatarId,
  mergeQuality,
  qualityDraft,
  assignQualityDraft,
  selectedWeights,
  applyingWeights,
  weightsDirty,
  assignWeights,
  loadMuseTalkWeights,
  applyMuseTalkWeights,
  uploadingWeights,
  uploadMuseTalkWeights,
  deleteMuseTalkWeights,
  restoreMuseTalkWeights,
  purgeMuseTalkWeights,
  importing,
  importCharacter,
  deleteCharacter,
  loadArchivedCharacters,
  restoreCharacter,
  permanentlyDeleteCharacter
} from '../settings/avatar.js'
import {
  vad,
  vadDraft,
  speech,
  sttDraft,
  applyingStt,
  vadDirty,
  sttDirty,
  sttEngineOptions,
  selectedSttEngine,
  sttModelOptions,
  applyVadSnapshot,
  applySpeechSnapshot,
  loadSpeechSettings,
  applySttSettings,
  pronunciationDraft,
  pronunciationDirty,
  pronunciationError,
  applyPronunciations,
  previewProfileVoice,
  loadVadSettings,
  applyVadSettings,
  refreshingGoogleVoices,
  refreshGoogleTtsVoices
} from '../settings/speech.js'

const loadingSettings = ref(false)
const settingsError = ref('')
watch(() => sttDraft.type, () => {
  if (sttModelOptions.value.length && !sttModelOptions.value.includes(sttDraft.model_size)) {
    sttDraft.model_size = sttModelOptions.value[0]
  }
})

function applySnapshot(data) {
  runtime.pending_settings = data.pending_settings || { items: [], error: '' }
  runtime.llm = data.llm
  Object.assign(composerDraft, composerSettings(data.stage))
  runtime.stage = {
    ...composerSettings(data.stage),
    background_id: data.stage?.background_id || '',
    caption_max_chars: Number(data.stage?.caption_max_chars || 120),
    idle_reset_seconds: Number(data.stage?.idle_reset_seconds || 60),
    idle_greeting_enabled: Boolean(data.stage?.idle_greeting_enabled),
    idle_greeting_seconds: Number(data.stage?.idle_greeting_seconds ?? 30),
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
    mic_preset: data.stage?.mic_preset || 'custom'
  }
  runtime.avatar = data.avatar
  runtime.avatar_quality = mergeQuality(data.avatar_quality)
  assignQualityDraft(runtime.avatar_quality)
  assignWeights(data.musetalk_weights)
  runtime.face_detectors = data.face_detectors || []
  runtime.characters = data.characters || []
  runtime.session_count = data.session_count || 0
  runtime.model_ready = Boolean(data.model_ready)
  applyVadSnapshot(data.vad)
  applySpeechSnapshot(data.speech)
  selectedAvatarId.value = data.avatar?.avatar_id || ''
  selectedStageCaptionMaxChars.value = runtime.stage.caption_max_chars
  selectedVisitorResetSeconds.value = runtime.stage.idle_reset_seconds
  selectedClearDisplaySeconds.value = Number(data.stage?.clear_display_seconds ?? 15)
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
}

async function loadRuntimeSettings() {
  loadingSettings.value = true
  settingsError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings'))
    applySnapshot(data)
    return data
  } catch (error) {
    settingsError.value = error.message
    throw error
  } finally {
    loadingSettings.value = false
  }
}

// Characters are deleted and restored by the avatar settings; they reload everything afterwards.
hooks.reload = loadRuntimeSettings

export function useRuntimeSettings() {
  return {
    runtime,
    loadingSettings,
    backgrounds,
    loadBackgrounds,
    uploadBackground,
    selectBackground,
    deleteBackground,
    restoreBackground,
    deleteCharacter,
    archivedCharacters,
    loadArchivedCharacters,
    restoreCharacter,
    permanentlyDeleteCharacter,
    settingsError,
    selectedAvatarId,
    selectedStageCaptionMaxChars,
    selectedVisitorResetSeconds,
    selectedClearDisplaySeconds,
    visitorResetError,
    visitorDirty,
    visitorError,
    applyVisitorSettings,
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
    boardSizeError,
    selectBoardPreset,
    selectMicPreset,
    markMicPositionCustom,
    stageCaptionLengthError,
    stageDirty,
    composerDraft,
    loadRuntimeSettings,
    applyStageSettings,
    selectedWeights,
    applyingWeights,
    weightsDirty,
    loadMuseTalkWeights,
    applyMuseTalkWeights,
    uploadingWeights,
    uploadMuseTalkWeights,
    deleteMuseTalkWeights,
    restoreMuseTalkWeights,
    purgeMuseTalkWeights,
    qualityDraft,
    importCharacter,
    importing,
    vad,
    vadDraft,
    vadDirty,
    loadVadSettings,
    applyVadSettings,
    speech,
    sttDraft,
    sttDirty,
    sttEngineOptions,
    selectedSttEngine,
    sttModelOptions,
    previewProfileVoice,
    applyingStt,
    loadSpeechSettings,
    applySttSettings,
    pronunciationDraft,
    pronunciationDirty,
    pronunciationError,
    applyPronunciations,
    refreshingGoogleVoices,
    refreshGoogleTtsVoices
  }
}
