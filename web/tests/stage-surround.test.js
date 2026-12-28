// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { createSurround } from '../src/stage/stageSurround.js'
import { stageHarness } from './helpers/stageHarness.js'

function fakeRoom() {
  const classes = new Set()
  const room = {
    scene: null, classes,
    style: { setProperty: (_name, value) => { room.scene = value } },
    classList: { add: name => classes.add(name), remove: name => classes.delete(name) }
  }
  return room
}
// Images whose decoding the test settles by hand, in request order.
function fakeImages() {
  const images = []
  const createImage = () => {
    const image = { decode: () => new Promise((resolve, reject) => Object.assign(image, { resolve, reject })) }
    images.push(image)
    return image
  }
  return { images, createImage }
}

test('延伸場景解碼完成後才顯示，同一背景不重複載入，沒有背景時回到光暈', async () => {
  const room = fakeRoom(), { images, createImage } = fakeImages()
  const show = createSurround(room, { createImage })
  const first = show('a1')
  assert.equal(room.classes.has('has-scene'), false)
  images[0].resolve()
  await first
  assert.equal(room.scene, 'url("/api/backgrounds/a1/surround")')
  assert.equal(room.classes.has('has-scene'), true)
  await show('a1')
  assert.equal(images.length, 1)
  await show('')
  assert.equal(room.classes.has('has-scene'), false)
})

test('較慢的舊背景不會蓋掉新背景', async () => {
  const room = fakeRoom(), { images, createImage } = fakeImages()
  const show = createSurround(room, { createImage })
  const old = show('a1'), current = show('b2')
  images[1].resolve()
  await current
  images[0].resolve()
  await old
  assert.equal(room.scene, 'url("/api/backgrounds/b2/surround")')
})

test('載入失敗時回到光暈，下一次輪詢再試', async () => {
  const room = fakeRoom(), { images, createImage } = fakeImages()
  const show = createSurround(room, { createImage })
  const failed = show('a1')
  images[0].reject(new Error('404'))
  await failed
  assert.equal(room.classes.has('has-scene'), false)
  const retry = show('a1')
  images[1].resolve()
  await retry
  assert.equal(room.classes.has('has-scene'), true)
})

test('舞台依設定輪詢的 scene_background_id 顯示延伸場景', async () => {
  const shown = []
  const stage = stageHarness({
    showSurround: id => shown.push(id),
    respond: url => url === '/api/stage'
      ? { ok: true, status: 200, json: async () => ({ data: { background_id: 'a1', scene_background_id: 'b2' } }) }
      : null
  })
  await stage.connect()
  assert.equal(shown.at(-1), 'b2')
})
