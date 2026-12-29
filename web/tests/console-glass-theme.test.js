// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS } from '../src/storageKeys.js'

const read = (rel) => readFileSync(new URL(rel, import.meta.url), 'utf8')

function createMemoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    dump: () => Object.fromEntries(data.entries())
  }
}

function createFakeRoot() {
  const attrs = new Map()
  return {
    setAttribute: (name, value) => attrs.set(name, String(value)),
    removeAttribute: (name) => attrs.delete(name),
    getAttribute: (name) => (attrs.has(name) ? attrs.get(name) : null),
    hasAttribute: (name) => attrs.has(name)
  }
}

function parseColor(value) {
  if (value.startsWith('#')) return [1, 3, 5].map(i => parseInt(value.slice(i, i + 2), 16)).concat(1)
  return value.match(/[\d.]+/g).map(Number)
}

const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3])).concat(1)

function luminance(rgb) {
  const channels = rgb.slice(0, 3)
    .map(c => c / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

test('consoleTheme normalizes preferences, manages data-theme attribute, and migrates legacy storage', async () => {
  const {
    THEME_PREFERENCES,
    normalizeThemePreference,
    applyThemePreference,
    readThemePreference,
    saveThemePreference
  } = await import('../src/consoleTheme.js')

  assert.deepEqual(THEME_PREFERENCES, ['system', 'light', 'dark'])
  assert.equal(normalizeThemePreference('system'), 'system')
  assert.equal(normalizeThemePreference('auto'), 'system')
  assert.equal(normalizeThemePreference('light'), 'light')
  assert.equal(normalizeThemePreference('white'), 'light')
  assert.equal(normalizeThemePreference('bento'), 'light')
  assert.equal(normalizeThemePreference('dark'), 'dark')
  assert.equal(normalizeThemePreference('obsidian'), 'dark')
  assert.equal(normalizeThemePreference('unknown'), 'system')
  assert.equal(normalizeThemePreference('constructor'), 'system')
  assert.equal(normalizeThemePreference('toString'), 'system')
  assert.equal(normalizeThemePreference(null), 'system')
  assert.equal(normalizeThemePreference(undefined), 'system')

  const root = createFakeRoot()
  assert.equal(applyThemePreference('dark', root), 'dark')
  assert.equal(root.getAttribute('data-theme'), 'dark')
  assert.equal(root.getAttribute('data-theme-preference'), 'dark')

  assert.equal(applyThemePreference('bento', root), 'light')
  assert.equal(root.getAttribute('data-theme'), 'light')
  assert.equal(root.getAttribute('data-theme-preference'), 'light')

  assert.equal(applyThemePreference('system', root), 'system')
  assert.equal(root.hasAttribute('data-theme'), false)
  assert.equal(root.getAttribute('data-theme-preference'), 'system')

  // Priority: STORAGE_KEYS.theme > STORAGE_KEYS.designSample > LEGACY_STORAGE_KEYS.designSample
  assert.equal(
    readThemePreference(createMemoryStorage({
      [STORAGE_KEYS.theme]: 'light',
      [STORAGE_KEYS.designSample]: 'obsidian'
    })),
    'light'
  )
  assert.equal(
    readThemePreference(createMemoryStorage({
      [STORAGE_KEYS.designSample]: 'bento',
      [LEGACY_STORAGE_KEYS.designSample]: 'obsidian'
    })),
    'light'
  )
  assert.equal(
    readThemePreference(createMemoryStorage({
      [LEGACY_STORAGE_KEYS.designSample]: 'obsidian'
    })),
    'dark'
  )
  assert.equal(readThemePreference(createMemoryStorage()), 'system')

  const throwingStorage = {
    getItem: () => { throw new Error('blocked') },
    setItem: () => { throw new Error('blocked') }
  }
  assert.equal(readThemePreference(throwingStorage), 'system')
  assert.equal(saveThemePreference(throwingStorage, 'dark'), 'dark')

  const writable = createMemoryStorage()
  assert.equal(saveThemePreference(writable, 'obsidian'), 'dark')
  assert.equal(writable.getItem(STORAGE_KEYS.theme), 'dark')
})

test('console-prototype.css defines light-dark() tokens, 4 glows, legacy aliases, and WCAG AA contrast', () => {
  const css = read('../src/console-prototype.css')

  assert.match(css, /:root\s*\{\s*color-scheme:\s*light dark;/)
  assert.match(css, /:root\[data-theme="light"\]\s*\{\s*color-scheme:\s*light;/)
  assert.match(css, /:root\[data-theme="dark"\]\s*\{\s*color-scheme:\s*dark;/)
  assert.match(css, /--brand:\s*light-dark\(#2456c8,\s*#8ab4ff\)/)
  assert.match(css, /--radius-sm:\s*11px/)
  assert.match(css, /--radius-md:\s*16px/)
  assert.match(css, /--radius-lg:\s*22px/)

  const colorPattern = String.raw`#[0-9a-f]{6}|rgb\(\d+ \d+ \d+ / [\d.]+\)`
  const tokens = Object.fromEntries(
    [...css.matchAll(new RegExp(String.raw`--([\w-]+):\s*light-dark\(\s*(${colorPattern})\s*,\s*(${colorPattern})\s*\)`, 'gi'))]
      .map(([, name, light, dark]) => [name, { light: parseColor(light), dark: parseColor(dark) }])
  )

  const requiredTokens = [
    'bg-page', 'glow-1', 'glow-2', 'glow-3', 'glow-4',
    'bg-surface', 'bg-raised', 'bg-hover', 'bg-sunken', 'bg-input', 'bg-solid', 'bg-float',
    'border', 'border-strong', 'shine',
    'text', 'text-2', 'text-3',
    'brand', 'brand-hover', 'brand-surface', 'brand-ink', 'on-brand',
    'ok', 'ok-surface', 'ok-border',
    'warn', 'warn-bar', 'warn-surface', 'warn-border',
    'danger', 'danger-surface', 'danger-border', 'on-danger',
    'idle'
  ]
  for (const name of requiredTokens) {
    assert.ok(tokens[name], `--${name} must use light-dark()`)
  }
  assert.match(css, /--shadow-1:\s*inset 0 1px var\(--shine\)/)

  // 4 ambient glows on html
  for (const glow of ['--glow-1', '--glow-2', '--glow-3', '--glow-4']) {
    assert.ok(css.includes(`radial-gradient(`) && css.includes(`var(${glow})`), `html must use ${glow}`)
  }
  assert.match(css, /background-attachment:\s*fixed/)

  // Legacy aliases
  for (const alias of [
    '--bg-surface-elevated: var(--bg-raised);',
    '--bg-surface-hover: var(--bg-hover);',
    '--bg-primary: var(--bg-sunken);',
    '--border-subtle: var(--border);',
    '--border-default: var(--border-strong);',
    '--text-primary: var(--text);',
    '--text-secondary: var(--text-2);',
    '--text-tertiary: var(--text-3);',
    '--brand-light: var(--brand-ink);'
  ]) {
    assert.ok(css.includes(alias), `missing legacy alias: ${alias}`)
  }

  // Focus & reduced motion
  assert.match(css, /:focus-visible\s*\{\s*outline:\s*2px solid var\(--focus-ring\)/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)

  // WCAG AA contrast (4.5:1)
  const pages = ['bg-page', 'glow-1', 'glow-2', 'glow-3', 'glow-4']
  const plain = [[], ['bg-raised'], ['bg-hover'], ['bg-sunken'], ['bg-input']]
  const calm = [[], ['bg-raised'], ['bg-sunken'], ['bg-input']]
  const pairs = [
    ...['text', 'text-2', 'text-3'].map(fg => [fg, plain]),
    ...['brand', 'brand-ink', 'ok', 'warn', 'danger'].map(fg => [fg, calm]),
    ...['text', 'text-2', 'brand-ink'].map(fg => [fg, [['brand-surface']]]),
    ...['ok', 'warn', 'danger'].map(fg => [fg, [[`${fg}-surface`]]]),
    ...['text', 'text-2'].map(fg => [fg, [['warn-surface'], ['danger-surface']]]),
    ...['text', 'text-2', 'text-3', 'danger'].map(fg => [fg, [['bg-solid']]]),
    ['on-brand', [['brand'], ['brand-hover']]],
    ['on-danger', [['danger']]]
  ]
  for (const theme of ['light', 'dark']) {
    const failures = []
    for (const page of pages) {
      const panel = over(tokens['bg-surface'][theme], tokens[page][theme])
      for (const [fg, stacks] of pairs) {
        for (const stack of stacks) {
          const bg = stack.reduce((under, name) => over(tokens[name][theme], under), panel)
          const ratio = contrast(tokens[fg][theme], bg)
          if (ratio < 4.5) failures.push(`${theme} --${fg} on ${[page, 'bg-surface', ...stack].join(' > ')}: ${ratio.toFixed(2)}`)
        }
      }
      for (const fg of ['text', 'text-2']) {
        const ratio = contrast(tokens[fg][theme], tokens[page][theme])
        if (ratio < 4.5) failures.push(`${theme} --${fg} on ${page}: ${ratio.toFixed(2)}`)
      }
    }
    assert.deepEqual(failures, [])
  }
})

test('console-glass.css scopes glass rules under #app, blurs only navbar, and is imported after console-prototype.css', () => {
  const glass = read('../src/console-glass.css')
  const mainJs = read('../src/main.js')
  const pkg = JSON.parse(read('../package.json'))

  assert.match(glass, /#app\s*\{/)
  assert.match(glass, /\.app-navbar\s*\{[^}]*border-radius:\s*26px[^}]*backdrop-filter:\s*blur\(24px\) saturate\(1\.3\)/)
  assert.match(glass, /\.settings-sidebar-rail\s*\{[^}]*border-radius:\s*var\(--radius-lg\)/)
  assert.match(glass, /\.settings-fixed-footer\s*\{[^}]*border-radius:\s*30px/)
  assert.match(glass, /\.settings-subtabs-bar/)
  assert.match(glass, /\.role-segs/)
  assert.match(glass, /width:\s*18px;\s*height:\s*18px/)
  assert.match(glass, /border-radius:\s*99px/)

  // Only navbar uses backdrop-filter (ignore CSS comments)
  const stripped = glass.replace(/\/\*[\s\S]*?\*\//g, '')
  const blurMatches = [...stripped.matchAll(/backdrop-filter\s*:/g)]
  assert.equal(blurMatches.length, 1, 'only .app-navbar should use backdrop-filter to save GPU')

  const protoIdx = mainJs.indexOf("import './console-prototype.css'")
  const glassIdx = mainJs.indexOf("import './console-glass.css'")
  assert.ok(protoIdx !== -1 && glassIdx > protoIdx, 'console-glass.css must be imported right after console-prototype.css')

  // No @fontsource packages added
  for (const depName of Object.keys({ ...pkg.dependencies, ...pkg.devDependencies })) {
    assert.doesNotMatch(depName, /^@fontsource/, 'must not add @fontsource npm packages')
  }
})

test('App.vue, SettingsPanel.vue, and SystemPrefsTab.vue wire consoleTheme.js with system/light/dark options', () => {
  const app = read('../src/App.vue')
  const settingsPanel = read('../src/components/SettingsPanel.vue')
  const systemPrefs = read('../src/components/settings/SystemPrefsTab.vue')

  assert.match(app, /from '\.\/consoleTheme\.js'/)
  assert.match(app, /readThemePreference\(localStorage\)/)
  assert.match(app, /applyThemePreference\(/)
  assert.match(app, /saveThemePreference\(localStorage,/)
  assert.doesNotMatch(app, /root\.style\.setProperty\(/)

  assert.match(settingsPanel, /from '\.\.\/consoleTheme\.js'/)
  assert.match(settingsPanel, /normalizeThemePreference/)
  assert.match(settingsPanel, /theme:\s*'system'/)

  assert.match(systemPrefs, /id:\s*'system'[\s\S]*跟隨系統/)
  assert.match(systemPrefs, /id:\s*'light'[\s\S]*淺色/)
  assert.match(systemPrefs, /id:\s*'dark'[\s\S]*深色/)
  assert.match(systemPrefs, /還原控制台介面偏好/)
})
