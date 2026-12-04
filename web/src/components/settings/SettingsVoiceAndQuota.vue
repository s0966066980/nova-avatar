<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <!-- 聲線模型：Matcha 設定檔可選的聲線模型，名稱後面是使用限制標示 -->
  <VoiceModelCatalog />

  <!-- 雲端語音額度護欄與聲線更新 -->
  <GoogleTtsQuotaCard
    id="googleTtsQuotaCard"
    :quota="speech.tts.google_tts_quota"
    :credentials="speech.tts.google_tts_credentials"
    :alert="googleQuotaCardAlert"
    :updating="updatingGoogleQuota"
    :refreshing-voices="refreshingGoogleVoices"
    :error-message="googleQuotaError"
    :voices-error="googleVoicesError"
    @refresh="handleRefreshGoogleQuota"
    @refresh-voices="handleRefreshGoogleVoices"
    @update-quota="handleUpdateGoogleQuota"
  />
</template>

<script setup>
// Voice model catalog and the Google Cloud TTS quota guard of the interaction page.
// Console-only: the stage never imports this file. Results are reported to the
// settings panel through `notification`.
import { computed } from 'vue'
import VoiceModelCatalog from '../VoiceModelCatalog.vue'
import GoogleTtsQuotaCard from '../GoogleTtsQuotaCard.vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { evaluateGoogleQuotaAlert } from '../../googleTtsQuota.js'

const emit = defineEmits(['notification'])

const {
  speech,
  refreshingGoogleVoices,
  updatingGoogleQuota,
  googleQuotaError,
  googleVoicesError,
  loadGoogleTtsQuota,
  updateGoogleTtsQuota,
  refreshGoogleTtsVoices
} = useRuntimeSettings()

const googleQuotaCardAlert = computed(() => evaluateGoogleQuotaAlert({
  ...speech.tts,
  type: 'googletts',
}))

const handleRefreshGoogleVoices = async () => {
  try {
    await refreshGoogleTtsVoices()
    emit('notification', '已重新載入 Google Cloud TTS 聲線清單', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleRefreshGoogleQuota = async () => {
  try {
    await loadGoogleTtsQuota()
    emit('notification', '已更新 Google Cloud TTS 額度狀態', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleUpdateGoogleQuota = async (payload) => {
  try {
    await updateGoogleTtsQuota(payload)
    emit('notification', 'Google Cloud TTS 額度護欄設定已更新', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}
</script>
