// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Console conversation state: chat messages, per-turn RAG / web-search results,
// caption epoch and history clearing. Dependencies are injected by App.vue.
import { t } from './useI18n.js'
import { postJson } from '../api.js'
import { computed, nextTick, reactive, ref } from 'vue'
import { webSearchState } from '../webSearchState.js'
import { stripProtocolMarkers } from '../markdown.js'

// The caption under the avatar shows the end of a long answer.
const CAPTION_CHARS = 80

export function useConsoleConversation({ roleRuntime, historyProfile, sessionId, isConnected, messagesRef, showNotification }) {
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
    const answer = chatMessages.value.findLast(m => m.type === 'ai' && m.captionEpoch === captionEpoch.value)
    return answer?.text ? stripProtocolMarkers(answer.text).slice(-CAPTION_CHARS) : ''
  })

  function getCurrentTime() {
    return new Date().toTimeString().slice(0, 5)
  }

  const scrollMessagesToEnd = () => {
    nextTick(() => {
      const box = messagesRef.value
      if (box) box.scrollTop = box.scrollHeight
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

  const resetChatMessages = () => {
    chatMessages.value = []
    Object.keys(ragByTurn).forEach(key => delete ragByTurn[key])
    Object.keys(webByTurn).forEach(key => delete webByTurn[key])
    Object.assign(activeWebSearch, webSearchState())
  }

  const clearChatHistory = async () => {
    if (!isConnected.value) {
      showNotification(t('請先啟動連線'), 'warning')
      return
    }

    try {
      await postJson('/clear_history', { sessionid: sessionId.value })
      resetChatMessages()
      showNotification(t('對話歷史已清空'), 'success')
    } catch (error) {
      console.error('Failed to clear history:', error)
      showNotification(`${t('清空歷史失敗')}: ${error.message}`, 'error')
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
