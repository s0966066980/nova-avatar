// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { useConsolePreferences } from '../src/console/useConsolePreferences.js'

function setup(t) {
  t.mock.method(console, 'log', () => {})
  const locales = []
  const video = { style: {} }
  const api = useConsolePreferences({ setLocale: (locale) => locales.push(locale), videoRef: ref(video) })
  return { api, locales, video }
}

test('預設應用設定與跟隨系統的主題', (t) => {
  const { api } = setup(t)
  assert.equal(api.appSettings.value.showTimestamp, true)
  assert.equal(api.appSettings.value.autoRecord, false)
  assert.equal(api.themePreference.value, 'system')
})

test('設定變更更新應用設定、影片寬度、主題與介面語言', (t) => {
  const { api, locales, video } = setup(t)
  api.onSettingsChanged({ autoRecord: true, videoSize: 80, theme: 'dark', uiLanguage: 'en-US' })
  assert.equal(api.appSettings.value.autoRecord, true)
  assert.equal(video.style.width, '80%')
  assert.equal(api.themePreference.value, 'dark')
  assert.deepEqual(locales, ['en-US'])
})

test('設定缺少主題與語言時不改動它們', (t) => {
  const { api, locales } = setup(t)
  api.onSettingsChanged({ videoSize: 100 })
  assert.equal(api.themePreference.value, 'system')
  assert.deepEqual(locales, [])
})

test('影片元素尚未掛載時更新大小不會出錯', (t) => {
  t.mock.method(console, 'log', () => {})
  const api = useConsolePreferences({ setLocale() {}, videoRef: ref(null) })
  assert.doesNotThrow(() => api.updateVideoSize(50))
})
