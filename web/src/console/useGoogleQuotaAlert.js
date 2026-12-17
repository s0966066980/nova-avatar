// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
// Console-only: the stage must never import this module (no billing or quota code).
import { computed } from 'vue'
import { evaluateGoogleQuotaAlert } from '../googleTtsQuota.js'

// `speech` may be undefined (tests stub the settings store without it).
export function useGoogleQuotaAlert({ roleRuntime, roleLibrary, speech, runtime }) {
  const activeRoleProfile = computed(() => {
    const profiles = roleLibrary.value?.profiles || []
    if (!profiles.length) return null
    const activeId = roleRuntime.active_profile_id || roleLibrary.value?.composition?.main?.profile_id
    return profiles.find(p => p.id === activeId) || profiles[0]
  })
  const activeTtsType = computed(() => activeRoleProfile.value?.tts?.type || speech?.tts?.type || runtime?.tts?.type || '')
  const googleQuotaAlert = computed(() => {
    const profiles = roleLibrary.value?.profiles || []
    const comp = roleLibrary.value?.composition
    const enabledIds = new Set([
      roleRuntime.active_profile_id,
      comp?.main?.profile_id,
      ...(comp?.members || []).filter(m => m.enabled).map(m => m.profile_id),
    ].filter(Boolean))
    const googleProfiles = profiles.filter(p => (enabledIds.size ? enabledIds.has(p.id) : true) && p.tts?.type === 'googletts')
    const effectiveType = googleProfiles.length ? 'googletts' : activeTtsType.value
    const activeVoices = googleProfiles.flatMap(p => [p.tts?.ref_file, p.tts?.voice_en_us].filter(Boolean))
    return evaluateGoogleQuotaAlert({
      ...(speech?.tts || {}),
      type: effectiveType,
      ref_file: activeRoleProfile.value?.tts?.ref_file || speech?.tts?.ref_file,
      voice_en_us: activeRoleProfile.value?.tts?.voice_en_us || speech?.tts?.voice_en_us,
      activeVoices,
    })
  })

  return { activeRoleProfile, activeTtsType, googleQuotaAlert }
}
