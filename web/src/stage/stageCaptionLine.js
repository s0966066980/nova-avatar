// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

/** The stage's single caption line: what is being said right now, never a paragraph. */

// Columns are Latin-letter widths; the line holds about 21 Chinese characters.
export const CAPTION_COLUMNS = 42
// Slightly faster than the voices speak: the next fragment replaces whatever is left.
const MS_PER_COLUMN = { wide: 95, narrow: 60 }

const isWide = char => char.codePointAt(0) >= 0x1100
export const textColumns = text => Array.from(String(text ?? '')).reduce((sum, char) => sum + (isWide(char) ? 2 : 1), 0)
const readingMs = text => Array.from(text).reduce(
  (sum, char) => sum + (isWide(char) ? 2 * MS_PER_COLUMN.wide : MS_PER_COLUMN.narrow), 0)

/** Cut text into lines at punctuation, then at spaces, and inside a word only when nothing else fits. */
export function captionLines(text, columns = CAPTION_COLUMNS) {
  const pieces = String(text ?? '').replace(/\s+/g, ' ').trim()
    .match(/[^，。！？；、,.!?;\s]+[，。！？；、,.!?;]*\s*|[，。！？；、,.!?;\s]+/g) || []
  const lines = []
  let line = ''
  const flush = () => { if (line.trim()) lines.push(line.trim()); line = '' }
  for (const piece of pieces) {
    if (textColumns(line + piece.trimEnd()) > columns) flush()
    // A clause without punctuation that needs two lines is halved, so none ends as a stray word.
    const width = textColumns(piece.trimEnd())
    const limit = width > columns ? Math.ceil(width / Math.ceil(width / columns)) + 1 : columns
    for (const char of piece) {
      const filled = textColumns(line + char)
      if (char !== ' ' && (filled > columns || filled > limit && !/[，。！？；、,.!?;]/.test(char))) flush()
      line += char
    }
    if (/[。！？；!?;]\s*$/.test(piece)) flush()
  }
  flush()
  return lines
}

/** Shows a playing fragment line by line; `clear` ends it. */
export function createCaptionLine(show, { setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  let timer = null
  function play(lines) {
    clearTimer(timer)
    const [line = '', ...rest] = lines
    show(line)
    timer = rest.length ? setTimer(() => play(rest), readingMs(line)) : null
  }
  return { play: text => play(captionLines(text)), clear: () => play([]) }
}
