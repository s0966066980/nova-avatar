// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, ref, nextTick } from 'vue'
import { useConsoleBoard } from '../src/console/useConsoleBoard.js'

function setup(overrides = {}) {
  const acks = []
  const late = { fn: null }
  const board = useConsoleBoard({
    runtime: reactive({ stage: {}, ...overrides.runtime }),
    isStageConfiguring: ref(overrides.configuring ?? false),
    selectedBoardPreview: ref(false),
    getAcknowledgeBoardDisplay: () => late.fn
  })
  late.fn = (payload) => acks.push(payload)
  return { board, acks }
}

test('沒有看板項目時 visibleBoard 為空，有項目時沿用標題', () => {
  const { board } = setup()
  assert.deepEqual(board.visibleBoard.value, { title: '', items: [], preview: false })
  board.stageBoard.title = '標題'
  board.stageBoard.items = [{ title: 'a', body: 'b' }]
  assert.equal(board.visibleBoard.value.title, '標題')
  assert.equal(board.visibleBoard.value.preview, false)
})

test('設定舞台且開啟預覽時顯示預覽看板', () => {
  const { board } = setup({ configuring: true, runtime: { stage: { board_preview: true } } })
  assert.equal(board.visibleBoard.value.preview, true)
  assert.ok(board.visibleBoard.value.items.length > 0)
})

test('acknowledgeRenderedBoardItems 延遲取得 acknowledgeBoardDisplay 並逐項回報', async () => {
  const { board, acks } = setup()
  board.acknowledgeRenderedBoardItems({ turn_id: 't1' }, 2)
  board.acknowledgeRenderedBoardItems({ turn_id: 't1', board_id: 'other' }, 2)
  await nextTick()
  assert.deepEqual(acks, [
    { turnId: 't1', boardId: 't1', itemIndex: 0 },
    { turnId: 't1', boardId: 't1', itemIndex: 1 }
  ])
})

test('attach 量測容器並在 ResizeObserver 回呼時更新，detach 中斷觀察', (t) => {
  let callback
  let disconnected = false
  class FakeObserver {
    constructor(cb) { callback = cb }
    observe() {}
    disconnect() { disconnected = true }
  }
  const previousWindow = globalThis.window
  globalThis.window = { ResizeObserver: FakeObserver }
  globalThis.ResizeObserver = FakeObserver
  t.after(() => {
    delete globalThis.ResizeObserver
    if (previousWindow === undefined) delete globalThis.window
    else globalThis.window = previousWindow
  })
  const { board } = setup()
  const el = { clientWidth: 300, clientHeight: 500 }
  board.attach(el)
  assert.deepEqual({ ...board.videoSizeBox }, { w: 300, h: 500 })
  el.clientWidth = 320
  callback()
  assert.equal(board.videoSizeBox.w, 320)
  board.detach()
  assert.equal(disconnected, true)
})
