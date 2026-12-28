// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import {
  applyPendingSettings,
  loadingSettings,
  parseJson,
  pendingSettings,
  runtime,
  setRuntimeLoader,
  settingsError
} from './settings/settingsApi.js'
import {
  applySpeechSnapshot,
  applyVadSnapshot,
  syncConversationVoiceDefaults,
  useSpeechSettings
} from './settings/useSpeechSettings.js'
import { applyLlmSnapshot, useLlmSettings } from './settings/useLlmSettings.js'
import { applyAvatarSnapshot, useAvatarSettings } from './settings/useAvatarSettings.js'
import { applyStageSnapshot, useStageSettings } from './settings/useStageSettings.js'

const llmSettings = useLlmSettings()
const avatarSettings = useAvatarSettings()
const stageSettings = useStageSettings()
const speechSettings = useSpeechSettings()

function applySnapshot(data) {
  applyPendingSettings(data.pending_settings)
  applyLlmSnapshot(data)
  applyStageSnapshot(data)
  applyAvatarSnapshot(data)
  applyVadSnapshot(data.vad)
  applySpeechSnapshot(data.speech)
}

async function loadRuntimeSettings(options = {}) {
  const includeReplyRules = options?.includeReplyRules !== false
  loadingSettings.value = true
  settingsError.value = ''
  try {
    const data = await parseJson(await fetch('/api/settings'))
    applySnapshot(data)
    const followUps = [syncConversationVoiceDefaults()]
    if (includeReplyRules) followUps.push(llmSettings.loadReplyRules())
    await Promise.all(followUps)
    return data
  } catch (error) {
    settingsError.value = error.message
    throw error
  } finally {
    loadingSettings.value = false
  }
}

setRuntimeLoader(loadRuntimeSettings)

export function useRuntimeSettings() {
  return {
    runtime,
    pendingSettings,
    loadingSettings,
    settingsError,
    loadRuntimeSettings,
    ...llmSettings,
    ...stageSettings,
    ...avatarSettings,
    ...speechSettings
  }
}
