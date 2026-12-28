// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Continues the avatar's scene background beside the 9:16 stage. Without one
// (no background selected, or an avatar filmed with its own) the room keeps
// its glow. The picture is decoded first, so the room never flashes empty.
export function createSurround(room, { createImage = () => new Image() } = {}) {
  let wanted = ''
  return async function showSurround(backgroundId) {
    if (backgroundId === wanted) return
    wanted = backgroundId
    if (backgroundId) {
      const url = `/api/backgrounds/${encodeURIComponent(backgroundId)}/surround`
      const image = createImage()
      image.src = url
      try {
        await image.decode()
        if (wanted !== backgroundId) return
        room.style.setProperty('--scene', `url("${url}")`)
        room.classList.add('has-scene')
        return
      } catch {
        if (wanted !== backgroundId) return
        wanted = '' // The next settings poll tries again.
      }
    }
    room.classList.remove('has-scene')
  }
}
