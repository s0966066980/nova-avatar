// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { h as vueH } from 'vue'
import { useConsolePreferences } from '../src/console/useConsolePreferences.js'
import { STORAGE_KEYS } from '../src/storageKeys.js'
import { all, loadComponent, mount, settle, textContent } from './helpers/componentHarness.js'

const ExperienceTab = await loadComponent(new URL('../src/components/settings/SettingsExperienceTab.vue', import.meta.url), {
  '../../composables/useI18n': { useI18n: () => ({ t: key => key, setLocale() {} }) }
})

function setup(t) {
  t.mock.method(console, 'log', () => {})
  const locales = []
  const api = useConsolePreferences({ setLocale: (locale) => locales.push(locale) })
  return { api, locales }
}

test('預設應用設定與跟隨系統的主題', (t) => {
  const { api } = setup(t)
  assert.deepEqual(api.appSettings.value, { showDebugPanel: false, showTimestamp: true, theme: 'system', uiLanguage: 'zh-TW' })
  assert.equal(api.themePreference.value, 'system')
})

test('設定變更更新應用設定、主題與介面語言', (t) => {
  const { api, locales } = setup(t)
  api.onSettingsChanged({ showTimestamp: false, theme: 'dark', uiLanguage: 'en-US' })
  assert.equal(api.appSettings.value.showTimestamp, false)
  assert.equal(api.themePreference.value, 'dark')
  assert.deepEqual(locales, ['en-US'])
})

test('設定缺少主題與語言時不改動它們', (t) => {
  const { api, locales } = setup(t)
  api.onSettingsChanged({ showDebugPanel: true })
  assert.equal(api.themePreference.value, 'system')
  assert.deepEqual(locales, [])
})

test('舊版儲存的偏好仍可載入：還在使用的選項照舊生效並可再儲存，已移除的選項不影響畫面', async (t) => {
  const previous = globalThis.localStorage
  const stored = new Map([[STORAGE_KEYS.settings, JSON.stringify({
    useStun: true, stunServer: 'stun:old.example:3478', customStunServer: 'stun:mine.example', autoRecord: true,
    recordFormat: 'webm', showDebugPanel: true, showTimestamp: false, theme: 'dark', uiLanguage: 'en-US', videoSize: 40
  })]])
  globalThis.localStorage = { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value) }
  const changes = []
  let tab
  const view = mount({ setup: () => () => vueH(ExperienceTab, { ref: value => { tab = value }, themePreference: 'light', onSettingsChanged: value => changes.push({ ...value }) }) }, {})
  t.after(() => { view.unmount(); globalThis.localStorage = previous })
  await settle()
  const expected = { showDebugPanel: true, showTimestamp: false, theme: 'light', uiLanguage: 'en-US' }
  const kept = saved => Object.fromEntries(Object.keys(expected).map(key => [key, saved[key]]))
  assert.deepEqual(kept(changes.at(-1)), expected)
  assert.doesNotMatch(textContent(view.root), /封裝格式|WebM/)
  assert.equal(all(view.root, node => node.type === 'select').length, 1, '只剩介面語系選單')
  tab.persistLocalSettings()
  assert.deepEqual(kept(JSON.parse(stored.get(STORAGE_KEYS.settings))), expected)
})
