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
    <section v-show="subTab === 'appearance'" class="setting-card" style="grid-column: 1 / -1;">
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

      <div class="setting-form-row">
        <div class="field-label-group">
          <span class="field-main-label">重設瀏覽器介面偏好</span>
          <span class="field-sub-hint">僅還原主題、介面語系與錄製／除錯偏好，不會變更後端模型、Prompt 或知識庫設定。</span>
        </div>
        <div class="field-control-area">
          <button type="button" class="btn-restore-gray" @click="emit('request-reset')">
            <i class="bi bi-arrow-counterclockwise"></i> 還原控制台介面偏好
          </button>
        </div>
      </div>
    </section>

    <section v-show="subTab === 'diagnostics'" class="setting-card" style="grid-column: 1 / -1;">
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
  </div>
</template>

<script setup>
defineProps({
  active: { type: Boolean, default: false },
  subTab: { type: String, default: 'appearance' },
  settings: { type: Object, required: true },
  selectedThemeValue: { type: String, default: 'obsidian' }
})

const emit = defineEmits(['select-theme', 'language-change', 'request-reset'])

const selectTheme = (themeId) => emit('select-theme', themeId)

const themeOptions = [
  { id: 'obsidian', icon: '🌑', label: '極夜黑 (Obsidian)', desc: '專業深邃視覺，減少螢幕反光' },
  { id: 'bento', icon: '☀️', label: '晨曦白 (Bento)', desc: '清透柔和淺色，展場明亮首選' }
]
</script>
