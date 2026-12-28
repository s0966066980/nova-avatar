// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// The console defines every colour once, as light-dark(light, dark). These
// checks keep normal text at WCAG AA (4.5:1) on every surface it is used on,
// in both themes, without needing a browser.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const css = readFileSync(new URL('../src/console-prototype.css', import.meta.url), 'utf8')
// Surfaces are translucent, so a token is [r, g, b, alpha].
function parse(value) {
  if (value.startsWith('#')) return [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16)).concat(1)
  return value.match(/[\d.]+/g).map(Number)
}
const color = String.raw`#[0-9a-f]{6}|rgb\(\d+ \d+ \d+ / [\d.]+\)`
const tokens = Object.fromEntries(
  [...css.matchAll(new RegExp(String.raw`--([\w-]+):\s*light-dark\(\s*(${color})\s*,\s*(${color})\s*\)`, 'gi'))]
    .map(([, name, light, dark]) => [name, { light: parse(light), dark: parse(dark) }])
)
const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3])).concat(1)

function luminance(rgb) {
  const channels = rgb.slice(0, 3).map(c => c / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
}
export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

// The page is its base colour with four glows on it; text must hold on each.
const pages = ['bg-page', 'glow-1', 'glow-2', 'glow-3', 'glow-4']
// What a text colour may sit on inside a panel, top layer last. Coloured
// button and badge labels stay on the panel, inputs and wells.
const plain = [[], ['bg-raised'], ['bg-hover'], ['bg-sunken'], ['bg-input']]
const calm = [[], ['bg-raised'], ['bg-sunken'], ['bg-input']]
const pairs = [
  ...['text', 'text-2', 'text-3'].map(fg => [fg, plain]),
  ...['brand', 'brand-ink', 'ok', 'warn', 'danger'].map(fg => [fg, calm]),
  ...['text', 'text-2', 'brand-ink'].map(fg => [fg, [['brand-surface']]]),
  ...['ok', 'warn', 'danger'].map(fg => [fg, [[`${fg}-surface`]]]),
  ...['text', 'text-2'].map(fg => [fg, [['warn-surface'], ['danger-surface']]]),
  ...['text', 'text-2', 'text-3', 'danger'].map(fg => [fg, [['bg-solid']]]),
  ['on-brand', [['brand'], ['brand-hover']]], ['on-danger', [['danger']]]
]

test('色彩 token 以 light-dark() 一次定義淺色與深色', () => {
  for (const name of new Set([...pages, 'bg-surface', ...pairs.flat(3)])) assert.ok(tokens[name], `--${name} 需以 light-dark(#淺, #深) 定義`)
  assert.match(css, /:root\[data-theme="light"\]\s*\{\s*color-scheme:\s*light;/)
  assert.match(css, /:root\[data-theme="dark"\]\s*\{\s*color-scheme:\s*dark;/)
  assert.match(css, /:root\s*\{\s*color-scheme:\s*light dark;/)
})

for (const theme of ['light', 'dark']) {
  test(`${theme === 'light' ? '淺色' : '深色'}主題的文字對比至少 4.5:1`, () => {
    const failures = []
    for (const page of pages) {
      const panel = over(tokens['bg-surface'][theme], tokens[page][theme])
      for (const [fg, stacks] of pairs) {
        for (const stack of stacks) {
          const ratio = contrast(tokens[fg][theme], stack.reduce((under, name) => over(tokens[name][theme], under), panel))
          if (ratio < 4.5) failures.push(`--${fg} on ${[page, 'bg-surface', ...stack].join(' > ')}: ${ratio.toFixed(2)}`)
        }
      }
      // Page headings sit on the glow itself.
      for (const fg of ['text', 'text-2']) {
        const ratio = contrast(tokens[fg][theme], tokens[page][theme])
        if (ratio < 4.5) failures.push(`--${fg} on ${page}: ${ratio.toFixed(2)}`)
      }
    }
    assert.deepEqual(failures, [])
  })
}

test('深色主題與舞台頁用同一組底色、光暈與說話中藍', () => {
  const stage = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
  const dark = name => css.match(new RegExp(`--${name}: light-dark\\(#[0-9a-f]{6}, (#[0-9a-f]{6})\\)`))[1]
  assert.match(stage, new RegExp(`--bg:${dark('bg-page')};`))
  assert.match(stage, new RegExp(`--speak:${dark('brand')};`))
  for (const glow of pages.slice(1)) assert.ok(stage.includes(`${dark(glow)}, transparent`), glow)
})

test('鍵盤焦點框與減少動態偏好', () => {
  assert.match(css, /:focus-visible\s*\{\s*outline:\s*2px solid var\(--focus-ring\)/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  // 不可再把焦點框整個拿掉
  assert.doesNotMatch(css, /:focus(?:-visible)?\s*\{[^}]*outline:\s*(?:none|0)\b/)
})
