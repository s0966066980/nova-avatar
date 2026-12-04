<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-palette-fill"></i> 外觀主題與操作語系</div>
        <div class="card-subtitle-desc">自訂控制台視覺風格與介面繁簡語言。</div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">介面色彩主題</span>
        <span class="field-sub-hint">目前套用的主題以品牌色外框與勾選標示。</span>
      </div>
      <div class="field-control-area">
        <div class="grid-options-row theme-choice-grid" role="radiogroup" aria-label="介面色彩主題">
          <button
            v-for="theme in themeOptions"
            :key="theme.id"
            type="button"
            class="option-card-btn theme-choice-card"
            :class="{ selected: selectedThemeValue === theme.id }"
            :aria-checked="selectedThemeValue === theme.id"
            role="radio"
            @click="selectTheme(theme.id)"
          >
            <span class="opt-header-line">
              <span class="opt-title"><i :class="theme.icon" aria-hidden="true"></i> {{ theme.label }}</span>
              <i v-if="selectedThemeValue === theme.id" class="bi bi-check-circle-fill theme-choice-check" aria-hidden="true"></i>
            </span>
            <span class="opt-detail">{{ theme.desc }}</span>
            <span class="theme-swatches" aria-hidden="true">
              <i v-for="color in theme.swatches" :key="color" :style="{ background: color }"></i>
            </span>
          </button>
        </div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">介面語系 (Language)</span>
      </div>
      <div class="field-control-area">
        <select class="std-select" v-model="settings.uiLanguage" @change="onLanguageChange">
          <option value="zh-TW">繁體中文 (台灣正體)</option>
          <option value="en-US">English (US)</option>
        </select>
      </div>
    </div>
  </section>

  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-speedometer"></i> 診斷監控與錄製配置</div>
        <div class="card-subtitle-desc">效能除錯輔助與本機影片封裝選項。</div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">顯示即時除錯監控浮層</span>
        <span class="field-sub-hint">即時顯示 WebRTC 封包遺失率、FPS 與延遲統計</span>
      </div>
      <div class="field-control-area">
        <label class="std-switch">
          <input type="checkbox" v-model="settings.showDebugPanel">
          <span class="std-slider-track"></span>
        </label>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">訊息精確時間戳記</span>
        <span class="field-sub-hint">在每條對話氣泡旁標注發送與接收時間</span>
      </div>
      <div class="field-control-area">
        <label class="std-switch">
          <input type="checkbox" v-model="settings.showTimestamp">
          <span class="std-slider-track"></span>
        </label>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">影片錄製封裝格式</span>
      </div>
      <div class="field-control-area">
        <select class="std-select" v-model="settings.recordFormat">
          <option value="mp4">MP4 (H.264 · 廣泛相容)</option>
          <option value="webm">WebM (VP8/VP9)</option>
        </select>
      </div>
    </div>
  </section>
</template>

<script setup>
// Owns the console-only preferences kept in localStorage. The panel saves and resets them
// through the exposed persistLocalSettings / resetSettings, and forwards settings-changed.
import { onMounted, ref, watch } from 'vue'
import { useI18n } from '../../composables/useI18n'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS, readMigratedStorage } from '../../storageKeys.js'
import { normalizeThemePreference } from '../../console/consoleTheme.js'

const props = defineProps({
  themePreference: { type: String, default: 'system' }
})
const emit = defineEmits(['settings-changed', 'notification'])

const { t, setLocale } = useI18n()

const themeOptions = [
  { id: 'system', icon: 'bi bi-circle-half', label: '跟隨系統', desc: '依作業系統的深淺色自動切換', swatches: ['#f3f5f9', '#08090c', '#3b5bdb', '#7c9cff'] },
  { id: 'light', icon: 'bi bi-sun', label: '淺色模式', desc: '明亮、高對比的設定介面', swatches: ['#f3f5f9', '#ffffff', '#3b5bdb', '#8a5300'] },
  { id: 'dark', icon: 'bi bi-moon-stars', label: '深色模式', desc: '低眩光，沿用舞台背景，適合現場暗場', swatches: ['#08090c', '#10141c', '#7c9cff', '#f2b544'] }
]

const defaultSettings = {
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
}

const settings = ref({ ...defaultSettings })
const selectedThemeValue = ref(normalizeThemePreference(props.themePreference))

// The settings watcher reports the change; App applies and stores the theme.
const selectTheme = (theme) => {
  selectedThemeValue.value = normalizeThemePreference(theme)
  settings.value.theme = selectedThemeValue.value
}

const onLanguageChange = () => {
  setLocale(settings.value.uiLanguage)
}

const persistLocalSettings = () => {
  localStorage.setItem(STORAGE_KEYS.settings, JSON.stringify(settings.value))
  emit('settings-changed', settings.value)
}

const resetSettings = () => {
  settings.value = { ...defaultSettings }
  localStorage.removeItem(STORAGE_KEYS.settings)
  emit('settings-changed', settings.value)
  emit('notification', t('notifications.settingsReset'), 'success')
}

onMounted(() => {
  const savedSettings = readMigratedStorage(
    localStorage,
    STORAGE_KEYS.settings,
    LEGACY_STORAGE_KEYS.settings
  )
  if (savedSettings) {
    try {
      settings.value = { ...defaultSettings, ...JSON.parse(savedSettings) }
    } catch (e) {
      console.error(e)
    }
  }
  // The theme has its own storage key; an older settings blob must not override it.
  selectTheme(props.themePreference)
})

watch(settings, () => {
  emit('settings-changed', settings.value)
}, { deep: true })

watch(() => props.themePreference, (preference) => {
  selectedThemeValue.value = normalizeThemePreference(preference)
})

defineExpose({ persistLocalSettings, resetSettings })
</script>

<style scoped>
.theme-swatches { display: flex; gap: 4px; margin-top: 4px; }
.theme-swatches i { width: 18px; height: 18px; border-radius: var(--radius-sm); border: 1px solid var(--border-strong); }
.theme-choice-check { color: var(--brand); font-size: 16px; }
.opt-title i { margin-right: 2px; }
</style>
