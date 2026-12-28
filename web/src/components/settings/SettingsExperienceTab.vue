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
        <div class="card-title-text"><i class="bi bi-palette-fill"></i> {{ t('外觀主題與操作語系') }}</div>
        <div class="card-subtitle-desc">{{ t('自訂控制台的配色與介面語言。') }}</div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">{{ t('介面色彩主題') }}</span>
        <span class="field-sub-hint">{{ t('目前套用的主題以品牌色外框與勾選標示。') }}</span>
      </div>
      <div class="field-control-area">
        <div class="grid-options-row theme-choice-grid" role="radiogroup" :aria-label="t('介面色彩主題')">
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
              <span class="opt-title"><i :class="theme.icon" aria-hidden="true"></i> {{ t(theme.label) }}</span>
              <i v-if="selectedThemeValue === theme.id" class="bi bi-check-circle-fill theme-choice-check" aria-hidden="true"></i>
            </span>
            <span class="opt-detail">{{ t(theme.desc) }}</span>
            <span class="theme-swatches" aria-hidden="true">
              <i v-for="color in theme.swatches" :key="color" :style="{ background: color }"></i>
            </span>
          </button>
        </div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="ui-language" class="field-main-label">{{ t('介面語系 (Language)') }}</label>
      </div>
      <div class="field-control-area">
        <select id="ui-language" class="std-select" :value="locale" @change="setLocale($event.target.value)">
          <option v-for="item in LOCALES" :key="item.id" :value="item.id" :lang="item.id">{{ item.label }}</option>
        </select>
      </div>
    </div>
  </section>

  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-speedometer"></i> {{ t('診斷與顯示') }}</div>
        <div class="card-subtitle-desc">{{ t('效能除錯與對話顯示選項。') }}</div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">{{ t('顯示即時除錯監控浮層') }}</span>
        <span class="field-sub-hint">{{ t('即時顯示 WebRTC 封包遺失率、FPS 與延遲統計') }}</span>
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
        <span class="field-main-label">{{ t('訊息精確時間戳記') }}</span>
        <span class="field-sub-hint">{{ t('在每條對話氣泡旁標注發送與接收時間') }}</span>
      </div>
      <div class="field-control-area">
        <label class="std-switch">
          <input type="checkbox" v-model="settings.showTimestamp">
          <span class="std-slider-track"></span>
        </label>
      </div>
    </div>

  </section>
</template>

<script setup>
// Owns the console-only preferences kept in localStorage, saved as they change. The panel
// resets them through the exposed resetSettings and forwards settings-changed.
import { onMounted, ref, watch } from 'vue'
import { DEFAULT_LOCALE, LOCALES, t, useI18n } from '../../composables/useI18n.js'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS, readMigratedStorage } from '../../storageKeys.js'
import { normalizeThemePreference } from '../../console/consoleTheme.js'
import { DEFAULT_PREFERENCES } from '../../console/useConsolePreferences.js'

const props = defineProps({
  themePreference: { type: String, default: 'system' }
})
const emit = defineEmits(['settings-changed', 'notification'])

const { locale, setLocale } = useI18n()

const themeOptions = [
  { id: 'system', icon: 'bi bi-circle-half', label: '跟隨系統', desc: '依作業系統的深淺色自動切換', swatches: ['#eef1f8', '#0b0d13', '#2456c8', '#8ab4ff'] },
  { id: 'light', icon: 'bi bi-sun', label: '淺色模式', desc: '明亮、高對比的設定介面', swatches: ['#eef1f8', '#ffffff', '#2456c8', '#774700'] },
  { id: 'dark', icon: 'bi bi-moon-stars', label: '深色模式', desc: '低眩光，沿用舞台背景，適合現場暗場', swatches: ['#0b0d13', '#262b38', '#8ab4ff', '#ffd166'] }
]

const settings = ref({ ...DEFAULT_PREFERENCES })
const selectedThemeValue = ref(normalizeThemePreference(props.themePreference))

// The settings watcher reports the change; App applies and stores the theme.
const selectTheme = (theme) => {
  selectedThemeValue.value = normalizeThemePreference(theme)
  settings.value.theme = selectedThemeValue.value
}

const resetSettings = () => {
  settings.value = { ...DEFAULT_PREFERENCES }
  setLocale(DEFAULT_LOCALE)
  emit('notification', t('已恢復預設設定'), 'success')
}

onMounted(() => {
  const savedSettings = readMigratedStorage(
    localStorage,
    STORAGE_KEYS.settings,
    LEGACY_STORAGE_KEYS.settings
  )
  if (savedSettings) {
    try {
      settings.value = { ...DEFAULT_PREFERENCES, ...JSON.parse(savedSettings) }
    } catch (e) {
      console.error(e)
    }
  }
  // The theme has its own storage key; an older settings blob must not override it.
  selectTheme(props.themePreference)
})

watch(settings, () => {
  localStorage.setItem(STORAGE_KEYS.settings, JSON.stringify(settings.value))
  emit('settings-changed', settings.value)
}, { deep: true })

watch(() => props.themePreference, (preference) => {
  selectedThemeValue.value = normalizeThemePreference(preference)
})

defineExpose({ resetSettings })
</script>

<style scoped>
.theme-swatches { display: flex; gap: 4px; margin-top: 4px; }
.theme-swatches i { width: 18px; height: 18px; border-radius: var(--radius-sm); border: 1px solid var(--border-strong); }
.theme-choice-check { color: var(--brand); font-size: 16px; }
.opt-title i { margin-right: 2px; }
</style>
