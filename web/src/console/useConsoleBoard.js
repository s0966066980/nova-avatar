// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { t } from '../composables/useI18n.js'
import { computed, nextTick, reactive } from 'vue'
import { createConsoleBoardState } from './consoleBoardState.js'
import { boardReopenPresentation, placeStageBoard, STAGE_BOARD_PREVIEW_ITEMS, STAGE_BOARD_PREVIEW_TITLE } from '../stage/stageBoardLayout.js'

// Answer board shown over the console stage preview. getAcknowledgeBoardDisplay
// is late-bound because the WebRTC composable is created after the voice-event
// handler that feeds this board.
export function useConsoleBoard({ runtime, isStageConfiguring, selectedBoardPreview, getAcknowledgeBoardDisplay }) {
  const stageBoard = reactive(createConsoleBoardState())
  const videoSizeBox = reactive({ w: 400, h: 400 })
  let videoResizeObserver = null

  const visibleBoard = computed(() => {
    if (stageBoard.items.length) {
      return { title: stageBoard.title || t('核心優勢看板'), items: stageBoard.items, preview: false }
    }
    if (isStageConfiguring.value && (selectedBoardPreview.value || runtime.stage?.board_preview)) {
      return { title: STAGE_BOARD_PREVIEW_TITLE, items: STAGE_BOARD_PREVIEW_ITEMS, preview: true }
    }
    return { title: '', items: [], preview: false }
  })

  const consoleBoardStyle = computed(() => {
    const stage = runtime.stage || {}
    const alpha = 1 - Number(stage.board_transparency ?? 28) / 100
    const box = placeStageBoard({
      stageW: videoSizeBox.w || 400,
      stageH: videoSizeBox.h || 400,
      targetW: Number(stage.board_width || 252),
      targetH: Number(stage.board_height || 300),
      x: Number(stage.board_x ?? 100),
      y: Number(stage.board_y ?? 0),
      scale: 1
    })
    return {
      width: `${box.width}px`,
      height: `${box.height}px`,
      left: `${box.left}px`,
      top: `${box.top}px`,
      transform: 'none',
      '--board-alpha': alpha,
      '--board-blur': `${alpha * 12}px`
    }
  })

  const consoleBoardOpenPresentation = computed(() => boardReopenPresentation(
    runtime.stage?.board_open_x ?? 50,
    runtime.stage?.board_open_y ?? 8
  ))

  function acknowledgeRenderedBoardItems(event, count, onlyIndex = null) {
    const turnId = event.turn_id || ''
    const boardId = event.board_id || turnId
    if (!turnId || boardId !== turnId) return
    nextTick(() => {
      const acknowledgeBoardDisplay = getAcknowledgeBoardDisplay()
      const indices = Number.isInteger(onlyIndex)
        ? [onlyIndex]
        : Array.from({ length: count }, (_item, index) => index)
      indices.forEach((itemIndex) => {
        acknowledgeBoardDisplay({ turnId, boardId, itemIndex })
      })
    })
  }

  // Measure the stage box so the board is placed in preview pixels.
  function attach(wrap) {
    if (wrap && window.ResizeObserver) {
      const measure = () => {
        videoSizeBox.w = wrap.clientWidth
        videoSizeBox.h = wrap.clientHeight
      }
      videoResizeObserver = new ResizeObserver(measure)
      videoResizeObserver.observe(wrap)
      measure()
    }
  }

  function detach() {
    videoResizeObserver?.disconnect()
  }

  return {
    stageBoard,
    videoSizeBox,
    visibleBoard,
    consoleBoardStyle,
    consoleBoardOpenPresentation,
    acknowledgeRenderedBoardItems,
    attach,
    detach
  }
}
