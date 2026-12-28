// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Console voice-event reducer: applies server events to the console's chat,
// board and voice state. Dependencies arrive through ctx so the handler can be
// exercised without the App component.
import { t } from '../composables/useI18n.js'
import { receiveWebSearch } from '../webSearchState.js'
import { applyConsoleBoardEvent } from './consoleBoardState.js'
import { applyTurnCommitted } from './consoleTurnCommit.js'

export function createVoiceEventHandler(ctx) {
  const {
    composerRef, activeWebSearch, webByTurn, roleEvent, voiceTestPanelRef,
    voiceState, isRecordingVoice, isThinking, chatMessages, assistantStreamState,
    ragByTurn, captionEpoch, stageBoard,
    scrollMessagesToEnd, addMessage, getCurrentTime, showNotification,
    acknowledgeRenderedBoardItems
  } = ctx

  const handleVoiceEvent = (event) => {
    if (event.mirrored) return
    receiveWebSearch(activeWebSearch, event)
    if (event.type === 'web_search_result' && event.turn_id === activeWebSearch.turnId) webByTurn[event.turn_id] = event
    if (event.type === 'turn_cancelled') delete webByTurn[event.turn_id]
    // Intentionally called here and again below (before the voice-test hand-off); preserved as-is.
    composerRef.value?.receive(event)
    if (event.type === 'answer_clear') { captionEpoch.value += 1; return }
    if (event.type === 'presentation_reset' || event.type === 'conversation_reset') {
      chatMessages.value = []
      assistantStreamState.clear()
      for (const key of Object.keys(ragByTurn)) delete ragByTurn[key]
      for (const key of Object.keys(webByTurn)) delete webByTurn[key]
      captionEpoch.value += 1
      applyConsoleBoardEvent(stageBoard, { type: 'board_clear' })
      isThinking.value = false
      isRecordingVoice.value = false
      return
    }
    roleEvent(event)
    if (event.type === 'role_state' && event.error) showNotification(t(event.error), 'error')
    if (event.type === 'role_clear') {
      captionEpoch.value += 1
      applyConsoleBoardEvent(stageBoard, { type: 'board_clear' })
      isThinking.value = false
      return
    }
    if (event.type === 'role_history_reset') {
      chatMessages.value = chatMessages.value.filter(m => m.profileId !== event.reset_profile_id)
      return
    }
    if (event.type === 'role_error') { showNotification(t(event.message), 'error'); return }
    if (event.type === 'role_handoff') {
      for (const message of chatMessages.value) {
        if ([event.source_turn_id, event.target_turn_id].includes(message.voiceTurnId)) message.handoffId = event.handoff_id
      }
      return
    }
    composerRef.value?.receive(event)
    voiceTestPanelRef.value?.handleVoiceEvent(event)
    if (event.type === 'conversation_settings_error') {
      const code = event.error_code || event.error || event.reason || ''
      const errorKey = {
        google_credentials_not_ready: 'Google Cloud TTS 伺服器端憑證尚未就緒，請先完成伺服器憑證設定',
      }[code]
      if (errorKey) {
        showNotification(t(errorKey), 'error')
      } else if (t(event.error_message) || t(event.msg) || code) {
        showNotification(t(event.error_message) || t(event.msg) || code, 'error')
      }
      return
    }
    if (event.type === 'state') {
      voiceState.value = event.state
      isRecordingVoice.value = ['listening', 'speech_detected'].includes(event.state)
      isThinking.value = ['stt', 'retrieving', 'search_planning', 'searching', 'summarizing', 'llm', 'tts_ready'].includes(event.state)
      if (event.state === 'error' && (event.error || event.error_code)) {
        const code = event.error_code || event.error
        const errorKey = {
          tts_error_before_commit: '回覆語音還沒開始就失敗，未出聲的文字已移除',
          tts_error_after_commit: '回覆語音中途失敗，只保留已唸出的內容',
          playback_error_before_commit: '回覆還沒出聲就中斷，未出聲的文字已移除',
          playback_error_after_commit: '回覆播放中途中斷，只保留已唸出的內容',
          pipeline_error: '這一輪回覆處理失敗',
          google_credentials_not_ready: 'Google Cloud TTS 伺服器端憑證尚未就緒，請先完成伺服器憑證設定',
        }[code]
        showNotification(errorKey ? t(errorKey) : (t(event.error_message) || code), 'error')
      }
      return
    }
    if (event.type === 'rag_retrieval' && event.turn_id) {
      ragByTurn[event.turn_id] = {
        status: event.status,
        sources: Array.isArray(event.sources) ? event.sources : []
      }
    } else if (event.type === 'turn_cancelled') {
      if (event.turn_id) delete ragByTurn[event.turn_id]
    } else if (event.type === 'user_transcript' && event.text) {
      addMessage(event.text, 'user', { profileId: event.profile_id, voiceTurnId: event.turn_id })
    } else if (event.type === 'assistant_response_start') {
      isThinking.value = true
      if (event.turn_id) {
        assistantStreamState.set(event.turn_id, { lastSequence: -1, done: false })
      }
      const duplicate = chatMessages.value.some(
        message => message.type === 'ai' && message.voiceTurnId === event.turn_id
      )
      if (!duplicate) {
        addMessage('', 'ai', { voiceTurnId: event.turn_id, streamingPreview: true })
      }
    } else if (event.type === 'assistant_response_delta' && event.text_delta) {
      isThinking.value = false
      const stream = event.turn_id ? assistantStreamState.get(event.turn_id) : null
      const sequence = Number(event.sequence)
      if (!stream || !Number.isInteger(sequence) || sequence <= stream.lastSequence || stream.done) {
        return
      }
      stream.lastSequence = sequence
      const lastMessage = chatMessages.value[chatMessages.value.length - 1]
      if (lastMessage?.type === 'ai' && lastMessage.voiceTurnId === event.turn_id) {
        if (lastMessage.streamingPreview !== false) {
          lastMessage.text += event.text_delta
          scrollMessagesToEnd()
        }
      } else {
        addMessage(event.text_delta, 'ai', {
          voiceTurnId: event.turn_id,
          streamingPreview: true,
        })
      }
    } else if (event.type === 'assistant_response_done') {
      const stream = event.turn_id ? assistantStreamState.get(event.turn_id) : null
      if (stream) {
        stream.done = true
      }
      const message = chatMessages.value.find(
        item => item.type === 'ai' && item.voiceTurnId === event.turn_id
      )
      if (message && message.streamingPreview !== false) {
        message.streamingPreview = true
      }
      isThinking.value = false
    } else if (event.type === 'turn_committed') {
      isThinking.value = false
      if (event.turn_id) {
        const stream = assistantStreamState.get(event.turn_id) || {
          lastSequence: -1,
          done: false,
        }
        stream.done = true
        assistantStreamState.set(event.turn_id, stream)
      }
      const previousLength = chatMessages.value.length
      chatMessages.value = applyTurnCommitted(chatMessages.value, event)
      const lastMessage = chatMessages.value[chatMessages.value.length - 1]
      if (
        chatMessages.value.length > previousLength
        && lastMessage
        && !lastMessage.time
      ) {
        lastMessage.time = getCurrentTime()
      }
    } else if (applyConsoleBoardEvent(stageBoard, event)) {
      if (event.type === 'assistant_board') {
        acknowledgeRenderedBoardItems(event, stageBoard.items.length)
      } else if (event.type === 'board_item') {
        acknowledgeRenderedBoardItems(event, 1, Number(event.index))
      }
    } else if (event.type === 'assistant_fragment' && event.text) {
      isThinking.value = false
      const lastMessage = chatMessages.value[chatMessages.value.length - 1]
      if (lastMessage?.type === 'ai' && lastMessage.voiceTurnId === event.turn_id) {
        // Fragments remain the playback-commit signal and must not duplicate
        // the streamed preview.
        const alreadyRendered = lastMessage.streamingPreview === true
        if (!alreadyRendered || !lastMessage.text) {
          lastMessage.text += event.text
        }
        scrollMessagesToEnd()
      } else {
        addMessage(event.text, 'ai', { voiceTurnId: event.turn_id })
      }
    } else if (event.type === 'speaking_start') {
      voiceState.value = 'avatar_speaking'
      isRecordingVoice.value = false
    } else if (event.type === 'speaking_end') {
      voiceState.value = 'tail_guard'
    }
  }

  const handleVoiceTestStarted = ({ prompt, turnId }) => {
    addMessage(prompt, 'user', { voiceTurnId: turnId, testRun: true })
    voiceState.value = 'paused'
    isRecordingVoice.value = false
    isThinking.value = true
  }

  const handleVoiceTestFinished = (record) => {
    showNotification(
      record.passed ? t('語音測試已通過並保存紀錄') : t('語音測試完成，但有指標未通過'),
      record.passed ? 'success' : 'warning'
    )
  }

  return { handleVoiceEvent, handleVoiceTestStarted, handleVoiceTestFinished }
}
