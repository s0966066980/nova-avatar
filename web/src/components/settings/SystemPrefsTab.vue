<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-experience"
    role="tabpanel"
    aria-labelledby="railTab-experience"
  >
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
          <span class="field-sub-hint">目前套用的主題會以紫色外框標示。</span>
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
              <span class="opt-title">{{ theme.icon }} {{ theme.label }}</span>
              <span class="opt-detail">{{ theme.desc }}</span>
            </button>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <span class="field-main-label">介面語系 (Language)</span>
        </div>
        <div class="field-control-area">
          <select class="std-select" v-model="settings.uiLanguage" @change="$emit('language-change')">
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

    <div class="experience-weather-section">
      <WeatherSettings
        :active="active"
      />
    </div>

    <ProximitySettings :active="active" />
  </div>
</template>

<script setup>
import ProximitySettings from '../ProximitySettings.vue'
import WeatherSettings from '../WeatherSettings.vue'

defineProps({
  active: { type: Boolean, default: false },
  settings: { type: Object, required: true },
  selectedThemeValue: { type: String, default: 'obsidian' }
})

const emit = defineEmits(['select-theme', 'language-change'])

const selectTheme = (themeId) => emit('select-theme', themeId)

const themeOptions = [
  { id: 'obsidian', icon: '🌑', label: '極夜黑 (Obsidian)', desc: '專業深邃視覺，減少螢幕反光' },
  { id: 'bento', icon: '☀️', label: '晨曦白 (Bento)', desc: '清透柔和淺色，展場明亮首選' }
]
</script>

<style scoped>
.experience-weather-section { grid-column: 1 / -1; }
.experience-weather-section :deep(.weather-layout) { margin-top: 0; }
</style>
