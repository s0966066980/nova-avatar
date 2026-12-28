<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <div class="stage-settings">
  <div class="settings-column">
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-image"></i> {{ t('演播場景背景') }}</div>
          <div class="card-subtitle-desc">{{ t('共用同一場景；圖片、循環影片及 GIF 均可作為背景。講話中也可切換。') }}</div>
        </div>
        <button type="button" class="btn-secondary" :disabled="backgrounds.busy || !backgrounds.background_id"
          @click="handleSelectBackground('')">{{ t('顯示原始綠幕') }}</button>
      </div>
      <div class="background-upload-row">
        <FilePicker ref="backgroundFileInput" accept="image/jpeg,image/png,image/webp,image/gif,video/mp4,video/quicktime,video/webm" :aria-label="t('選擇舞台背景')" />
        <button type="button" class="btn-apply-primary" :disabled="backgrounds.busy" @click="handleUploadBackground">{{ t('上傳背景') }}</button>
        <small v-if="backgrounds.error" role="alert" class="form-error-text">{{ t(backgrounds.error) }}</small>
      </div>
      <div class="background-grid">
        <div v-for="item in backgrounds.items" :key="item.id" class="background-item">
          <button type="button" class="option-card-btn background-option"
            :class="{ selected: backgrounds.background_id === item.id }"
            :disabled="backgrounds.busy" @click="handleSelectBackground(item.id)">
            <img v-if="item.preview_url" :src="item.preview_url" :alt="item.label" class="background-thumb">
            <span class="opt-title background-label">{{ t(item.label) }}</span>
            <small>{{ item.kind === 'video' ? t('循環影片') : item.kind === 'gif' ? 'GIF' : t('圖片') }}</small>
          </button>
          <button type="button" class="btn-secondary background-delete"
            :disabled="backgrounds.busy || backgrounds.background_id === item.id"
            :title="backgrounds.background_id === item.id ? t('請先切換背景再刪除') : t('刪除 {0}', item.label)"
            @click="requestDeleteBackground(item)">{{ t('刪除背景') }}</button>
        </div>
      </div>
      <p v-if="!backgrounds.items.length && !backgrounds.loading" class="card-footnote">{{ t('尚無背景，請先上傳。') }}</p>
      <SettingsRecycleBin
        :title="t('背景回收區')"
        :rows="backgrounds.archivedItems"
        :busy="backgrounds.busy"
        @restore="item => handleRestoreBackground(item.archive_name)" />
    </section>

    <!-- 看板外觀與尺寸 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-layout-wtf"></i> {{ t('看板視覺風格樣式') }}</div>
          <div class="card-subtitle-desc">{{ t('設定浮動看板的材質外觀、尺寸、透明度與字幕上限。') }}</div>
        </div>
      </div>

      <!-- 看板風格卡片: glass / slate / cue -->
      <div class="grid-options-row board-style-grid">
        <div
          v-for="style in stageBoardStyles"
          :key="style.id"
          :id="`stage-board-style-${style.id}`"
          class="option-card-btn"
          :class="{ selected: selectedBoardStyle === style.id }"
          @click="selectedBoardStyle = style.id"
        >
          <span class="opt-title"><i :class="style.icon" aria-hidden="true"></i> {{ t(style.label) }}</span>
          <span class="opt-detail">{{ t(style.desc) }}</span>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label class="field-main-label">{{ t('看板寬度 (Width px)') }}</label>
          <span class="field-sub-hint">{{ t('舞台畫布內的橫向尺寸 (200–720px)') }}</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              type="range"
              class="std-range"
              min="200"
              max="720"
              step="10"
              v-model.number="selectedBoardWidth"
            >
            <span class="std-val-pill">{{ selectedBoardWidth }}px</span>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label class="field-main-label">{{ t('看板高度 (Height px)') }}</label>
          <span class="field-sub-hint">{{ t('條列項目展開的縱向高度 (180–720px)') }}</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              type="range"
              class="std-range"
              min="180"
              max="720"
              step="10"
              v-model.number="selectedBoardHeight"
            >
            <span class="std-val-pill">{{ selectedBoardHeight }}px</span>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label class="field-main-label">{{ t('背景半透明度 (%)') }}</label>
          <span class="field-sub-hint">{{ t('透出人物背景同時維持字型對比') }}</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              type="range"
              class="std-range"
              min="0"
              max="90"
              step="5"
              v-model.number="selectedBoardTransparency"
            >
            <span class="std-val-pill">{{ selectedBoardTransparency }}%</span>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="stage-caption-max-chars" class="field-main-label">{{ t('舞台字幕上限') }}</label>
          <span class="field-sub-hint">{{ t('保留最新字幕片段的最大字元數 (20–2000)') }}</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              id="stage-caption-max-chars"
              type="number"
              class="std-range"
              min="20"
              max="2000"
              step="10"
              v-model.number="selectedStageCaptionMaxChars"
            >
            <span class="std-val-pill">{{ t('{0} 字', selectedStageCaptionMaxChars) }}</span>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="stage-board-preview" class="field-main-label">{{ t('常態預覽看板') }}</label>
          <span class="field-sub-hint">{{ t('在舞台與控制台中預設顯示示範看板') }}</span>
        </div>
        <div class="field-control-area">
          <label class="std-switch">
            <input
              id="stage-board-preview"
              type="checkbox"
              v-model="selectedBoardPreview"
            >
            <span class="std-slider-track"></span>
          </label>
        </div>
      </div>
    </section>
  </div>

  <!-- 舞台元素位置：字幕帶、看板九宮格、麥克風、展開看板按鈕、文字輸入框 -->
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-arrows-move"></i> {{ t('舞台元素位置') }}</div>
        <div class="card-subtitle-desc">{{ t('可直接拖曳右側預覽，或用滑桿精準調整；按底部「儲存並套用本頁設定」後生效。') }}</div>
      </div>
    </div>

    <div class="stage-caption-controls">
      <span class="card-section-title">
        <i class="bi bi-badge-cc-fill" aria-hidden="true"></i> {{ t('即時字幕帶展示區域') }}
      </span>
      <div class="stage-position-sliders">
        <label for="stage-caption-x">{{ t('水平位置 {0}%', selectedCaptionX) }}</label>
        <input id="stage-caption-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionX">
        <label for="stage-caption-y">{{ t('垂直位置 {0}%', selectedCaptionY) }}</label>
        <input id="stage-caption-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionY">
        <label for="stage-caption-width">{{ t('展示寬度 {0}%', selectedCaptionWidth) }}</label>
        <input id="stage-caption-width" type="range" class="std-range" min="40" max="100" step="1" v-model.number="selectedCaptionWidth">
      </div>
      <span class="field-sub-hint">{{ t('可在右側舞台直接拖曳字幕帶；滑桿可精準調整位置與寬度。') }}</span>
    </div>

    <!-- 九宮格定位器 -->
    <div class="card-section">
      <span class="card-section-title">
        <i class="bi bi-grid-3x3" aria-hidden="true"></i> {{ t('舞台位置九宮格快速對齊') }}
      </span>
      <div class="position-alignment-box">
        <div class="grid-9-matrix" id="gridMatrix9">
          <button
            v-for="preset in boardPresets"
            :key="preset.id"
            type="button"
            class="matrix-btn"
            :class="{ active: selectedBoardPreset === preset.id }"
            @click="selectBoardPreset(preset.id)"
            :title="t(preset.label)"
          ></button>
        </div>
        <div class="stage-hint-text">
          {{ t('點選九宮格定位，即時觀察右側 9:16 大尺寸舞台縮圖連動。') }}<br>
          {{ t('預設為「右上」，避免遮擋人物臉頰與底部字幕帶。') }}
        </div>
      </div>
    </div>

    <div class="stage-mic-controls card-section">
      <span class="card-section-title">
        <i class="bi bi-mic-fill" aria-hidden="true"></i> {{ t('麥克風位置') }}
      </span>
      <div class="position-alignment-box">
        <div class="grid-9-matrix" id="stageMicGridMatrix">
          <button
            v-for="preset in boardPresets"
            :key="`mic-${preset.id}`"
            type="button"
            class="matrix-btn"
            :class="{ active: selectedMicPreset === preset.id }"
            :aria-label="t('麥克風：{0}', t(preset.label))"
            @click="selectMicPreset(preset.id)"
          ></button>
        </div>
        <div class="stage-hint-text">
          {{ t('麥克風按鈕的位置會與右側舞台預覽同步，避免遮擋人物或看板。') }}
        </div>
      </div>
      <div class="stage-position-sliders">
        <label for="stage-mic-x">{{ t('水平位置 {0}%', selectedMicX) }}</label>
        <input id="stage-mic-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicX" @input="markMicPositionCustom">
        <label for="stage-mic-y">{{ t('垂直位置 {0}%', selectedMicY) }}</label>
        <input id="stage-mic-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicY" @input="markMicPositionCustom">
      </div>
    </div>

    <div class="stage-open-board-controls card-section">
      <span class="card-section-title">
        <i class="bi bi-layout-sidebar-inset-reverse" aria-hidden="true"></i> {{ t('展開看板按鈕位置') }}
      </span>
      <div class="stage-position-sliders">
        <label for="stage-board-open-x">{{ t('水平位置 {0}%', selectedBoardOpenX) }}</label>
        <input id="stage-board-open-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenX">
        <label for="stage-board-open-y">{{ t('垂直位置 {0}%', selectedBoardOpenY) }}</label>
        <input id="stage-board-open-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenY">
      </div>
    </div>

    <div class="stage-composer-controls card-section">
      <label class="field-main-label"><input type="checkbox" v-model="composerDraft.composer_enabled"> {{ t('開啟舞台文字與附件輸入') }}</label>
      <p class="field-sub-hint">{{ t('套用所有舞台；各場對話與附件互相獨立。高度隨舞台等比縮放，內容較多時在框內捲動；預覽與舞台都會避開回覆文字區。') }}</p>
      <div class="stage-position-sliders">
        <template v-for="field in composerFields" :key="field.key">
          <label :for="field.key">{{ t(field.label) }} {{ composerDraft[field.key] }}{{ field.unit }}</label>
          <input :id="field.key" type="range" class="std-range" :min="field.min" :max="field.max" step="1" v-model.number="composerDraft[field.key]">
        </template>
      </div>
      <label for="composer-placeholder-zh" class="field-main-label">{{ t('中文輸入提示') }}</label>
      <input id="composer-placeholder-zh" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_zh">
      <label for="composer-placeholder-en" class="field-main-label">{{ t('英文輸入提示') }}</label>
      <input id="composer-placeholder-en" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_en">
    </div>
  </section>
  </div>
</template>

<script setup>
// The apply and trash actions stay with the settings panel; they arrive as emits and
// callbacks so the panel keeps one handle on the runtime settings for saving.
// The 9:16 preview is its own component, rendered next to this one by the panel.
import { ref } from 'vue'
import SettingsRecycleBin from './SettingsRecycleBin.vue'
import { t } from '../../composables/useI18n.js'
import FilePicker from '../FilePicker.vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

defineProps({
  requestDeleteBackground: { type: Function, required: true },
  handleRestoreBackground: { type: Function, required: true }
})
const emit = defineEmits(['notification'])

const {
  backgrounds,
  uploadBackground,
  selectBackground,
  composerDraft,
  selectedStageCaptionMaxChars,
  selectedCaptionX,
  selectedCaptionY,
  selectedCaptionWidth,
  selectedBoardStyle,
  selectedBoardWidth,
  selectedBoardHeight,
  selectedBoardTransparency,
  selectedBoardPreset,
  selectedBoardPreview,
  selectedBoardOpenX,
  selectedBoardOpenY,
  selectedMicX,
  selectedMicY,
  selectedMicPreset,
  selectBoardPreset,
  selectMicPreset,
  markMicPositionCustom
} = useRuntimeSettings()

const stageBoardStyles = [
  { id: 'glass', icon: 'bi bi-window-stack', label: '毛玻璃視窗', desc: '半透霧面高雅質感' },
  { id: 'slate', icon: 'bi bi-film', label: '場記板', desc: '實色底與高對比色條' },
  { id: 'cue', icon: 'bi bi-card-text', label: '廣播字卡', desc: '獨立懸浮條目小卡' }
]

const boardPresets = [
  { id: 'tl', label: '左上' },
  { id: 'tc', label: '上方中央' },
  { id: 'tr', label: '右上' },
  { id: 'ml', label: '左側中央' },
  { id: 'mc', label: '正中央' },
  { id: 'mr', label: '右側中央' },
  { id: 'bl', label: '左下' },
  { id: 'bc', label: '下方中央' },
  { id: 'br', label: '右下' }
]

const composerFields = [
  { key:'composer_x', label:'輸入框水平位置', min:0, max:100, unit:'%' },
  { key:'composer_y', label:'輸入框垂直位置', min:0, max:100, unit:'%' },
  { key:'composer_width', label:'輸入框寬度', min:40, max:100, unit:'%' },
  { key:'composer_height', label:'輸入框高度', min:120, max:480, unit:'px' },
  { key:'composer_font_size', label:'輸入框字級', min:12, max:28, unit:'px' },
  { key:'composer_opacity', label:'輸入框背景不透明度', min:0, max:100, unit:'%' }
]


const backgroundFileInput = ref(null)

const handleUploadBackground = async () => {
  try {
    const file = backgroundFileInput.value?.file()
    const item = await uploadBackground(file)
    await selectBackground(item.id)
    backgroundFileInput.value?.clear()
    emit('notification', t('背景已上傳並套用'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleSelectBackground = async (id) => {
  try {
    await selectBackground(id)
    emit('notification', id ? t('背景已切換') : t('已顯示原始畫面'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>

.opt-title i { margin-right: 2px; }

.background-upload-row {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
}
.form-error-text { color: var(--danger); font-weight: 600; }
.background-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
  gap: 12px;
}
.background-item { min-width: 0; }
.background-option {
  padding: 6px;
  text-align: left;
  overflow: hidden;
  width: 100%;
}
.background-thumb {
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  border-radius: var(--radius-sm);
}
.background-label {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.background-delete { width: 100%; margin-top: 5px; padding: 4px 8px; }

.stage-hint-text {
  font-size: 12px;
  color: var(--text-tertiary);
  line-height: 1.5;
}
</style>
