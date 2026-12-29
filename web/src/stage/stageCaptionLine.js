// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

/** The stage's caption: the line being said right now and the one before it, never a paragraph. */

// Columns are Latin-letter widths; a line holds about 21 Chinese characters.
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

/** Calls `show` with one or two lines as a reply plays, one line at a time; `clear` ends it. */
export function createCaption(show, { setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  let lines = [], current = 0, timer = null
  function step() {
    show(lines.slice(Math.max(0, current - 1), current + 1))
    timer = current < lines.length - 1 ? setTimer(() => { current++; step() }, readingMs(lines[current])) : null
  }
  return {
    play(text) {
      const fresh = captionLines(text)
      if (!fresh.length) return
      clearTimer(timer)
      // Whatever was still waiting gives way, except the line just before the new fragment.
      const before = lines.slice(-1)
      lines = [...before, ...fresh]; current = before.length
      step()
    },
    clear() { clearTimer(timer); lines = []; show([]) }
  }
}
