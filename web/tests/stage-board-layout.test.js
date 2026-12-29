import assert from 'node:assert/strict'
import test from 'node:test'
import {
  boardItems,
  boardReopenPresentation,
  boardTop,
  placeStageBoard,
  previewScale,
  STAGE_LAYOUT_REF_WIDTH,
  STAGE_LAYOUT_REF_HEIGHT
} from '../src/stage/stageBoardLayout.js'

test('展開看板按鈕靠舞台邊緣時改用朝內圖示並避免溢出', () => {
  assert.deepEqual(boardReopenPresentation(0, 20), {
    edge: 'left',
    icon: '›',
    style: { left: '9.3%', top: '20%', transform: 'translate(0, -50%)' }
  })
  assert.deepEqual(boardReopenPresentation(100, 20), {
    edge: 'right',
    icon: '‹',
    style: { left: '90.7%', top: '20%', transform: 'translate(-100%, -50%)' }
  })
  assert.equal(boardReopenPresentation(50, 20).icon, '▣')
  assert.equal(boardReopenPresentation(50, 90).style.top, '46%', '下半部保留給圖示與句子框')
  assert.equal(boardReopenPresentation(100, 7).style.top, '13%', '不和右上角的語言按鈕重疊')
})

test('右上對齊時看板在角落按鈕下方，左右對齊下方控制項，不蓋住麥克風', () => {
  const box = placeStageBoard({
    stageW: 405,
    stageH: 720,
    targetW: 252,
    targetH: 300,
    x: 100,
    y: 0,
    scale: 1
  })
  assert.ok(box.top > 720 * 0.08 && box.top < 720 * 0.11)
  assert.ok(Math.abs(box.left + box.width - 405 * 0.907) < 0.5)
  assert.ok(box.top + box.height <= 720 - box.captionH + 0.5)
})

test('看板只跟內容一樣高：位置 0% 在上緣，100% 剛好在麥克風上方', () => {
  const box = placeStageBoard({ stageW: 405, stageH: 720, targetW: 720, targetH: 290, x: 100, y: 13, scale: 1 })
  assert.equal(boardTop(box, 120, 0), box.ceiling)
  assert.ok(Math.abs(boardTop(box, 120, 100) + 120 - (720 - box.captionH)) < 0.5)
  assert.equal(boardTop(box, 9999, 13), box.top)
})

test('看板內容一律轉義', () => {
  assert.doesNotMatch(boardItems([{ title: '<img src=x>', body: '"&' }]), /<img|"&/)
})

test('控制台縮圖與參考舞台使用同一相對位置', () => {
  const full = placeStageBoard({
    stageW: STAGE_LAYOUT_REF_WIDTH,
    stageH: STAGE_LAYOUT_REF_HEIGHT,
    targetW: 252,
    targetH: 300,
    x: 0,
    y: 100,
    scale: 1
  })
  const miniW = 96
  const miniH = 170
  const scale = previewScale(miniW, miniH)
  const mini = placeStageBoard({
    stageW: miniW,
    stageH: miniH,
    targetW: 252,
    targetH: 300,
    x: 0,
    y: 100,
    scale
  })
  const fullX = full.left / STAGE_LAYOUT_REF_WIDTH
  const miniX = mini.left / miniW
  const fullY = (full.top + full.height) / STAGE_LAYOUT_REF_HEIGHT
  const miniY = (mini.top + mini.height) / miniH
  assert.ok(Math.abs(fullX - miniX) < 0.08)
  assert.ok(Math.abs(fullY - miniY) < 0.08)
})

test('不同大小的 9:16 舞台會維持相同看板比例與安全區', () => {
  const reference = placeStageBoard({
    stageW: STAGE_LAYOUT_REF_WIDTH,
    stageH: STAGE_LAYOUT_REF_HEIGHT,
    targetW: 252,
    targetH: 300,
    x: 70,
    y: 35,
    scale: 1
  })
  const enlarged = placeStageBoard({
    stageW: STAGE_LAYOUT_REF_WIDTH * 2,
    stageH: STAGE_LAYOUT_REF_HEIGHT * 2,
    targetW: 252,
    targetH: 300,
    x: 70,
    y: 35,
    scale: previewScale(STAGE_LAYOUT_REF_WIDTH * 2, STAGE_LAYOUT_REF_HEIGHT * 2)
  })

  for (const key of ['left', 'top', 'width', 'height', 'captionH']) {
    assert.equal(enlarged[key], reference[key] * 2)
  }
})
