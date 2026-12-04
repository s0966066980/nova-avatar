// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Console conversation state: chat messages, per-turn RAG / web-search results,
// caption epoch and history clearing. Dependencies are injected by App.vue.
import { computed, nextTick, reactive, ref } from 'vue'
import { webSearchState } from '../webSearchState.js'
import { stripProtocolMarkers } from '../markdown.js'

export function useConsoleConversation({ roleRuntime, historyProfile, sessionId, isConnected, messagesRef, showNotification, t }) {
  const chatMessages = ref([])
  const captionEpoch = ref(0)
  const visibleChatMessages = computed(() => historyProfile.value
    ? chatMessages.value.filter(m => m.profileId === historyProfile.value) : chatMessages.value)
  const ragByTurn = reactive({})
  const webByTurn = reactive({})
  const activeWebSearch = reactive(webSearchState())

  // 每個語音 turn 保留最後接受的 LLM delta 序號；晚到或重複事件不得污染文字預覽。
  const assistantStreamState = new Map()

  const stageCaptionText = computed(() => {
    const lastAi = [...chatMessages.value].reverse().find(m => m.type === 'ai' && m.captionEpoch === captionEpoch.value)
    if (!lastAi || !lastAi.text) return ''
    const clean = stripProtocolMarkers(lastAi.text)
    return clean.length > 80 ? clean.slice(-80) : clean
  })

  function getCurrentTime() {
    const now = new Date()
    return `${now.getHours().toString().padStart(2, '0')}:${now.getMinutes().toString().padStart(2, '0')}`
  }

  const scrollMessagesToEnd = () => {
    nextTick(() => {
      if (messagesRef.value) {
        messagesRef.value.scrollTop = messagesRef.value.scrollHeight
      }
    })
  }

  const addMessage = (text, type = 'user', metadata = {}) => {
    chatMessages.value.push({
      text,
      type,
      time: getCurrentTime(),
      profileId: roleRuntime.enabled ? roleRuntime.active_profile_id : '',
      captionEpoch: captionEpoch.value,
      ...metadata,
    })
    scrollMessagesToEnd()
  }

  // 清空對話歷史
  const resetChatMessages = () => {
    chatMessages.value = []
    Object.keys(ragByTurn).forEach(key => delete ragByTurn[key])
    Object.keys(webByTurn).forEach(key => delete webByTurn[key])
    Object.assign(activeWebSearch, webSearchState())
  }

  const clearChatHistory = async () => {
    if (!isConnected.value) {
      showNotification(t('notifications.connectFirst'), 'warning')
      return
    }

    try {
      const response = await fetch('/clear_history', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sessionid: sessionId.value
        })
      })

      let payload = {}
      try {
        payload = await response.json()
      } catch (error) {
        payload = {}
      }

      if (!response.ok || payload.code === -1) {
        throw new Error(payload.msg || `HTTP ${response.status}`)
      }

      resetChatMessages()
      showNotification(t('notifications.historyCleared'), 'success')
    } catch (error) {
      console.error('Failed to clear history:', error)
      showNotification(`${t('notifications.historyClearFailed')}: ${error.message}`, 'error')
    }
  }

  return {
    chatMessages,
    captionEpoch,
    visibleChatMessages,
    ragByTurn,
    webByTurn,
    activeWebSearch,
    assistantStreamState,
    getCurrentTime,
    scrollMessagesToEnd,
    addMessage,
    resetChatMessages,
    clearChatHistory,
    stageCaptionText
  }
}
