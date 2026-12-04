// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref } from 'vue'
import { applyThemePreference, readThemePreference, saveThemePreference } from './consoleTheme.js'

// Console-side application settings pushed by the settings panel: theme,
// preview video size, UI language and the toggles the console reads directly.
export function useConsolePreferences({ setLocale, videoRef }) {
  const appSettings = ref({
    useStun: false,
    stunServer: 'stun:stun.miwifi.com:3478',
    customStunServer: '',
    autoRecord: false,
    recordFormat: 'mp4',
    showDebugPanel: false,
    showTimestamp: true,
    theme: 'system',
    uiLanguage: 'zh-TW',
    videoSize: 100
  })

  // 跟隨系統、淺色或深色；配色全在 console-prototype.css 的 token
  const themePreference = ref(readThemePreference(globalThis.localStorage))
  const setThemePreference = (preference) => {
    themePreference.value = applyThemePreference(preference)
    saveThemePreference(globalThis.localStorage, themePreference.value)
  }

  const updateVideoSize = (size) => {
    const video = videoRef.value
    if (video) {
      video.style.width = `${size}%`
    }
  }

  // 設定變更處理
  const onSettingsChanged = (newSettings) => {
    appSettings.value = { ...newSettings }
    console.log('設定已更新:', appSettings.value)

    // 更新影片大小
    updateVideoSize(newSettings.videoSize)

    // 更新主題
    if (newSettings.theme) setThemePreference(newSettings.theme)

    // 更新介面語言
    if (newSettings.uiLanguage) {
      setLocale(newSettings.uiLanguage)
    }
  }

  return { appSettings, themePreference, setThemePreference, onSettingsChanged, updateVideoSize }
}
