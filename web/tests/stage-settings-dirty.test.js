// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { runtime } from '../src/settings/shared.js'
import { selectedBoardTransparency, selectedBoardX, stageDirty } from '../src/settings/stage.js'

test('已儲存的看板位置與透明度為 0 時不算未儲存', () => {
  Object.assign(runtime.stage, { board_x: 0, board_transparency: 0 })
  selectedBoardX.value = 0
  selectedBoardTransparency.value = 0
  assert.equal(stageDirty.value, false)
  selectedBoardX.value = 1
  assert.equal(stageDirty.value, true)
})
