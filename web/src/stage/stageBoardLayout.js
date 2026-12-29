// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

/** 9:16 舞台上，看板的共用定位。控制台對照與獨立舞台必須用同一套公式。 */

export const STAGE_LAYOUT_REF_WIDTH = 405
export const STAGE_LAYOUT_REF_HEIGHT = 720
export const STAGE_BOARD_PAD = 12
// The board ends above the microphone, so the visitor can always stop the answer.
export const STAGE_CAPTION_RATIO = 0.29

// The controls keep this share of the stage's width free on each side; the board lines up with them.
const SIDE_RATIO = 0.093
// The corner buttons (language, back) end here.
const TOP_RATIO = 0.095

export const STAGE_BOARD_PREVIEW_ITEMS = [
  { title: '先定義展示目標', body: '選定一個主要情境，例如接待、導覽或常見問題。' },
  { title: '確認人物與聲音', body: '檢查數字人構圖、音量與嘴型，用一段短句試播。' },
  { title: '安排互動與看板', body: '調整看板與麥克風位置，讓人物、字幕和條列都能閱讀。' },
  { title: '彩排異常情境', body: '試一次關閉再開看板，下一輪對話應清掉舊項目。' }
]

export const STAGE_BOARD_PREVIEW_TITLE = '第一次展示，準備這四件事'

export function placeStageBoard({
  stageW,
  stageH,
  targetW,
  targetH,
  x,
  y,
  scale = 1,
  pad = STAGE_BOARD_PAD,
  captionRatio = STAGE_CAPTION_RATIO
}) {
  const captionH = Math.max(24 * scale, stageH * captionRatio)
  const inset = Math.max(4, pad * scale)
  const side = stageW * SIDE_RATIO
  const ceiling = stageH * TOP_RATIO
  const maxW = Math.max(16, stageW - side * 2)
  const maxH = Math.max(16, stageH - ceiling - captionH)
  const width = Math.min(Math.max(16, targetW * scale), maxW)
  const height = Math.min(Math.max(16, targetH * scale), maxH)
  const dx = Math.max(0, maxW - width)
  const dy = Math.max(0, maxH - height)
  return {
    width,
    height,
    left: side + dx * clampPercent(x) / 100,
    top: ceiling + dy * clampPercent(y) / 100,
    captionH,
    inset,
    side,
    ceiling,
    maxH
  }
}

/** Where a board of this height starts: 0 % keeps it at the top, 100 % right above the microphone. */
export const boardTop = (box, height, y) =>
  box.ceiling + Math.max(0, box.maxH - Math.min(height, box.height)) * clampPercent(y) / 100

const escapeText = value => String(value ?? '').replace(/[&<>"']/g, char => `&#${char.charCodeAt(0)};`)

export const boardItems = items => items.map((item, n) =>
  `<li class="board-item"><span class="item-number">${n + 1}</span><div><p class="item-title">${escapeText(item.title)}</p><p class="item-body">${escapeText(item.body)}</p></div></li>`
).join('')

export function previewScale(previewW, previewH) {
  return Math.min(previewW / STAGE_LAYOUT_REF_WIDTH, previewH / STAGE_LAYOUT_REF_HEIGHT)
}

// The lower half belongs to the pictures and the follow-up questions.
const BOARD_OPEN_MAX_Y = 46
// Below the corner buttons, which stand at the same edges.
const BOARD_OPEN_MIN_Y = 13

export function boardReopenPresentation(x, y) {
  const horizontal = clampPercent(x)
  const vertical = Math.max(BOARD_OPEN_MIN_Y, Math.min(BOARD_OPEN_MAX_Y, clampPercent(y)))
  const edge = horizontal <= 8 ? 'left' : horizontal >= 92 ? 'right' : 'center'
  return {
    edge,
    icon: edge === 'left' ? '›' : edge === 'right' ? '‹' : '▣',
    style: {
      left: edge === 'left' ? `${SIDE_RATIO * 100}%` : edge === 'right' ? `${100 - SIDE_RATIO * 100}%` : `${horizontal}%`,
      top: `${vertical}%`,
      transform: edge === 'left'
        ? 'translate(0, -50%)'
        : edge === 'right'
          ? 'translate(-100%, -50%)'
          : 'translate(-50%, -50%)'
    }
  }
}

function clampPercent(value) {
  const n = Number(value)
  if (!Number.isFinite(n)) return 0
  return Math.max(0, Math.min(100, n))
}
