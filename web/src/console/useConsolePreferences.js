// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref } from 'vue'
import { applyThemePreference, readThemePreference, saveThemePreference } from './consoleTheme.js'

export const DEFAULT_PREFERENCES = {
  showDebugPanel: false,
  showTimestamp: true,
  theme: 'system',
  uiLanguage: 'zh-TW'
}

// Console-side application settings pushed by the settings panel: theme,
// UI language and the toggles the console reads directly.
export function useConsolePreferences({ setLocale }) {
  const appSettings = ref({ ...DEFAULT_PREFERENCES })

  // 跟隨系統、淺色或深色；配色全在 console-prototype.css 的 token
  const themePreference = ref(readThemePreference(globalThis.localStorage))
  const setThemePreference = (preference) => {
    themePreference.value = applyThemePreference(preference)
    saveThemePreference(globalThis.localStorage, themePreference.value)
  }

  // 設定變更處理
  const onSettingsChanged = (newSettings) => {
    appSettings.value = { ...newSettings }
    console.log('設定已更新:', appSettings.value)

    // 更新主題
    if (newSettings.theme) setThemePreference(newSettings.theme)

    // 更新介面語言
    if (newSettings.uiLanguage) {
      setLocale(newSettings.uiLanguage)
    }
  }

  return { appSettings, themePreference, setThemePreference, onSettingsChanged }
}
