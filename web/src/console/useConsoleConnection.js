// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref, watch } from 'vue'

// Connect/disconnect and microphone controls of the console. `webrtc` is the
// API object returned by useWebRTC, created by the caller after the shared
// refs below; `openSession` starts the A/V session and resolves its id.
export function useConsoleConnection({
  webrtc,
  openSession,
  connectionStatus,
  sessionId,
  voiceState,
  isRecordingVoice,
  handsFreeTalk,
  roleInputAllowed,
  isConnected,
  avatarSpeaking,
  backendReady,
  modelReady,
  appSettings,
  startRecord,
  showNotification,
  t
}) {
  const handsFreePaused = ref(false)
  let connectionAttempt = 0

  const handleStartConnection = async () => {
    console.log('🚀 使用者點選"開始連線"按鈕')
    if (connectionStatus.value === 'connecting') return

    // 再次確認後端是否就緒
    if (!backendReady.value) {
      showNotification(t('notifications.backendNotReady'), 'warning')
      return
    }
    if (!modelReady.value) {
      showNotification(t('notifications.selectAvatarFirst'), 'warning')
      return
    }

    const attempt = ++connectionAttempt
    connectionStatus.value = 'connecting'
    // Establish A/V first. Even with Silero VAD enabled, the user must press
    // the microphone before the console transmits any microphone audio.
    handsFreePaused.value = true

    try {
      // 使用設定中的 STUN 配置
      const newSessionId = await openSession()
      if (newSessionId) {
        sessionId.value = newSessionId
        showNotification(t('notifications.connectSuccess'), 'success')
      }

      if (attempt !== connectionAttempt) return
      if (appSettings.value.autoRecord) {
        setTimeout(() => {
          if (attempt === connectionAttempt && connectionStatus.value === 'connected') startRecord()
        }, 1000)
      }
    } catch (error) {
      if (attempt !== connectionAttempt || error.name === 'AbortError') return
      console.error('連線失敗:', error)
      connectionStatus.value = 'disconnected'
      showNotification(t('notifications.connectFailed'), 'error')
    }
  }

  const handleStopConnection = () => {
    connectionAttempt++
    handsFreePaused.value = false
    webrtc.stopPlay()
    sessionId.value = 0
    voiceState.value = 'disconnected'
    isRecordingVoice.value = false
    connectionStatus.value = 'disconnected'
    showNotification(t('notifications.disconnected'), 'info')
  }

  // WebRTC microphone controls; server-side Silero owns endpointing and STT.
  const handleVoiceButtonPress = () => {
    if (!roleInputAllowed.value) return
    if (handsFreeTalk.value || !isConnected.value) return
    handsFreePaused.value = false
    isRecordingVoice.value = true
    if (avatarSpeaking.value) {
      webrtc.interruptVoice()
      return
    }
    voiceState.value = 'listening'
    webrtc.setCaptureEnabled(true)
  }

  const handleVoiceButtonRelease = () => {
    if (!roleInputAllowed.value) return
    if (handsFreeTalk.value || !isConnected.value) return
    isRecordingVoice.value = false
    voiceState.value = 'paused'
    webrtc.setCaptureEnabled(false, { finalize: true })
  }

  const handleVoiceButtonClick = () => {
    if (!roleInputAllowed.value) return
    if (!handsFreeTalk.value || !isConnected.value) return
    if (avatarSpeaking.value) {
      handsFreePaused.value = false
      webrtc.interruptVoice()
      return
    }
    handsFreePaused.value = !handsFreePaused.value
    webrtc.setCaptureEnabled(!handsFreePaused.value)
  }

  watch(handsFreeTalk, () => {
    // Changing VAD mode changes endpointing only; it is not consent to begin
    // capture. A microphone-button click remains required after every change.
    handsFreePaused.value = true
    if (isConnected.value) webrtc.setCaptureEnabled(false)
  })

  return {
    handsFreePaused,
    handleStartConnection,
    handleStopConnection,
    handleVoiceButtonPress,
    handleVoiceButtonRelease,
    handleVoiceButtonClick
  }
}
