<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="settings-panel-stage"
    role="tabpanel"
    aria-labelledby="railTab-stage"
  >
    <section class="setting-card" style="grid-column: 1 / -1;">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-image"></i> 演播場景背景</div>
          <div class="card-subtitle-desc">共用同一場景；圖片、循環影片及 GIF 均可作為背景。講話中也可切換。</div>
        </div>
        <button type="button" class="btn-secondary" :disabled="backgrounds.busy || !backgrounds.background_id"
          @click="handleSelectBackground('')">顯示原始綠幕</button>
      </div>
      <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 14px;">
        <input ref="backgroundFileInput" type="file" accept="image/jpeg,image/png,image/webp,image/gif,video/mp4,video/quicktime,video/webm" aria-label="選擇舞台背景">
        <button type="button" class="btn-apply-primary" :disabled="backgrounds.busy" @click="handleUploadBackground">上傳背景</button>
        <small v-if="backgrounds.error" role="alert" style="color: #e57070;">{{ backgrounds.error }}</small>
      </div>
      <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 12px;">
        <div v-for="item in backgrounds.items" :key="item.id" style="min-width: 0;">
          <button type="button" class="option-card-btn"
            :class="{ selected: backgrounds.background_id === item.id }"
            :disabled="backgrounds.busy" @click="handleSelectBackground(item.id)"
            style="padding: 6px; text-align: left; overflow: hidden; width: 100%;">
            <img v-if="item.preview_url" :src="item.preview_url" :alt="item.label"
              style="width: 100%; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 4px;">
            <span class="opt-title" style="display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ item.label }}</span>
            <small>{{ item.kind === 'video' ? '循環影片' : item.kind === 'gif' ? 'GIF' : '圖片' }}</small>
          </button>
          <button type="button" class="btn-secondary"
            style="width: 100%; margin-top: 5px; padding: 4px 8px; font-size: 11px;"
            :disabled="backgrounds.busy || backgrounds.background_id === item.id"
            :title="backgrounds.background_id === item.id ? '請先切換背景再刪除' : `刪除 ${item.label}`"
            @click="requestDeleteBackground(item)">刪除背景</button>
        </div>
      </div>
      <p v-if="!backgrounds.items.length && !backgrounds.loading" style="font-size: 12px; color: var(--text-tertiary);">尚無背景，請先上傳。</p>
      <details v-if="backgrounds.archivedItems.length" style="margin-top: 14px;">
        <summary style="cursor: pointer; font-size: 12px;">背景回收區（{{ backgrounds.archivedItems.length }}）</summary>
        <div v-for="item in backgrounds.archivedItems" :key="item.archive_name"
          style="display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 0;">
          <span style="font-size: 12px;">{{ item.label }}</span>
          <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px;"
            :disabled="backgrounds.busy" @click="handleRestoreBackground(item.archive_name)">復原</button>
        </div>
      </details>
    </section>

    <!-- 左欄：看板排版參數與九宮格 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-layout-wtf"></i> 看板視覺風格樣式</div>
          <div class="card-subtitle-desc">設定浮動看板的材質外觀、尺寸與九宮格定位。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingStage"
          @click="handleApplyStage"
        >
          <i class="bi bi-check2" :class="{ spin: applyingStage }"></i> 套用舞台設定
        </button>
      </div>

      <!-- 看板風格卡片: glass / slate / cue -->
      <div class="grid-options-row" style="grid-template-columns: repeat(3, 1fr);">
        <div
          v-for="style in stageBoardStyles"
          :key="style.id"
          :id="`stage-board-style-${style.id}`"
          class="option-card-btn"
          :class="{ selected: selectedBoardStyle === style.id }"
          @click="selectedBoardStyle = style.id"
        >
          <span class="opt-title">{{ style.icon }} {{ style.label }}</span>
          <span class="opt-detail">{{ style.desc }}</span>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label class="field-main-label">看板寬度 (Width px)</label>
          <span class="field-sub-hint">舞台畫布內的橫向尺寸 (200–720px)</span>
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
          <label class="field-main-label">看板高度 (Height px)</label>
          <span class="field-sub-hint">條列項目展開的縱向高度 (180–720px)</span>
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
          <label class="field-main-label">背景半透明度 (%)</label>
          <span class="field-sub-hint">透出人物背景同時維持字型對比</span>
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
          <label for="stage-caption-max-chars" class="field-main-label">舞台字幕上限</label>
          <span class="field-sub-hint">保留最新字幕片段的最大字元數 (20–2000)</span>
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
            <span class="std-val-pill">{{ selectedStageCaptionMaxChars }} 字</span>
          </div>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="stage-idle-reset-seconds" class="field-main-label">舞台回答清除時間</label>
          <span id="stage-idle-reset-hint" class="field-sub-hint">閒置後只清字幕與看板，保留對話記憶及附件；閒置 120 秒才完整清空。處理及回答期間暫停計時。</span>
        </div>
        <div class="field-control-area flex-col">
          <input
            id="stage-idle-reset-seconds"
            type="number"
            class="std-input"
            min="3"
            max="300"
            step="1"
            v-model.number="selectedStageIdleResetSeconds"
            :aria-invalid="stageIdleResetError"
            aria-describedby="stage-idle-reset-hint stage-idle-reset-error"
          >
          <span id="stage-idle-reset-error" v-if="stageIdleResetError" class="field-sub-hint" role="alert">請輸入 3–300 秒的整數。</span>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="stage-board-preview" class="field-main-label">常態預覽看板</label>
          <span class="field-sub-hint">在舞台與控制台中預設顯示示範看板</span>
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

      <div class="stage-composer-controls" style="border-top:1px solid var(--border-subtle);padding-top:14px">
        <label class="field-main-label"><input type="checkbox" v-model="composerDraft.composer_enabled"> 開啟舞台文字與附件輸入</label>
        <p class="field-sub-hint">套用所有舞台；各場對話與附件互相獨立。高度隨舞台等比縮放，內容較多時在框內捲動；預覽與舞台都會避開回覆文字區。</p>
        <div class="stage-position-sliders">
          <template v-for="field in composerFields" :key="field.key">
            <label :for="field.key">{{ field.label }} {{ composerDraft[field.key] }}{{ field.unit }}</label>
            <input :id="field.key" type="range" class="std-range" :min="field.min" :max="field.max" step="1" v-model.number="composerDraft[field.key]">
          </template>
        </div>
        <label for="composer-placeholder-zh" class="field-main-label">中文輸入提示</label>
        <input id="composer-placeholder-zh" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_zh">
        <label for="composer-placeholder-en" class="field-main-label">英文輸入提示</label>
        <input id="composer-placeholder-en" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_en">
      </div>
      <div class="stage-caption-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-badge-cc-fill" style="color: var(--brand-light);"></i> 即時字幕帶展示區域
        </span>
        <div class="stage-position-sliders">
          <label for="stage-caption-x">水平位置 {{ selectedCaptionX }}%</label>
          <input id="stage-caption-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionX">
          <label for="stage-caption-y">垂直位置 {{ selectedCaptionY }}%</label>
          <input id="stage-caption-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionY">
          <label for="stage-caption-width">展示寬度 {{ selectedCaptionWidth }}%</label>
          <input id="stage-caption-width" type="range" class="std-range" min="40" max="100" step="1" v-model.number="selectedCaptionWidth">
        </div>
        <span class="field-sub-hint">可在右側舞台直接拖曳字幕帶；滑桿可精準調整位置與寬度。</span>
      </div>

      <!-- 九宮格定位器 -->
      <div style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-grid-3x3" style="color: var(--brand-light);"></i> 舞台位置九宮格快速對齊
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
              :title="t(preset.labelKey)"
            ></button>
          </div>
          <div style="font-size: 12px; color: var(--text-tertiary); line-height: 1.5;">
            點選九宮格定位，即時觀察右側 9:16 大尺寸舞台縮圖連動。<br>
            預設為「右上」，避免遮擋人物臉頰與底部字幕帶。
          </div>
        </div>
      </div>

      <div class="stage-mic-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-mic-fill" style="color: var(--brand-light);"></i> 麥克風位置
        </span>
        <div class="position-alignment-box">
          <div class="grid-9-matrix" id="stageMicGridMatrix">
            <button
              v-for="preset in boardPresets"
              :key="`mic-${preset.id}`"
              type="button"
              class="matrix-btn"
              :class="{ active: selectedMicPreset === preset.id }"
              :aria-label="`麥克風：${t(preset.labelKey)}`"
              @click="selectMicPreset(preset.id)"
            ></button>
          </div>
          <div style="font-size: 12px; color: var(--text-tertiary); line-height: 1.5;">
            麥克風按鈕的位置會與右側舞台預覽同步，避免遮擋人物或看板。
          </div>
        </div>
        <div class="stage-position-sliders">
          <label for="stage-mic-x">水平位置 {{ selectedMicX }}%</label>
          <input id="stage-mic-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicX" @input="markMicPositionCustom">
          <label for="stage-mic-y">垂直位置 {{ selectedMicY }}%</label>
          <input id="stage-mic-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicY" @input="markMicPositionCustom">
        </div>
      </div>

      <div class="stage-open-board-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-layout-sidebar-inset-reverse" style="color: var(--brand-light);"></i> 展開看板按鈕位置
        </span>
        <div class="stage-position-sliders">
          <label for="stage-board-open-x">水平位置 {{ selectedBoardOpenX }}%</label>
          <input id="stage-board-open-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenX">
          <label for="stage-board-open-y">垂直位置 {{ selectedBoardOpenY }}%</label>
          <input id="stage-board-open-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenY">
        </div>
      </div>

      <div class="stage-welcome-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-chat-square-quote-fill" style="color: var(--brand-light);"></i> 舞台歡迎詞與訪客推薦提問
        </span>

        <div class="setting-form-row" style="align-items: flex-start;">
          <div class="field-label-group">
            <label for="stage-welcome-text" class="field-main-label">舞台歡迎詞</label>
            <span class="field-sub-hint">訪客點擊進場語言按鈕後顯示的開場歡迎文字（最多 500 字；留空則不顯示）。</span>
          </div>
          <div class="field-control-area flex-col" style="width: 100%;">
            <textarea
              id="stage-welcome-text"
              class="std-textarea"
              rows="3"
              maxlength="500"
              v-model="selectedWelcomeText"
              placeholder="例如：歡迎來到展示現場，您可以直接說話或點選下方問題開始體驗。"
            ></textarea>
            <span v-if="stageWelcomeError" class="field-sub-hint" role="alert" style="color: #e57070;">舞台歡迎詞最多 500 字。</span>
          </div>
        </div>

        <div class="setting-form-row">
          <div class="field-label-group">
            <label for="stage-welcome-speak" class="field-main-label">進場自動語音歡迎</label>
            <span class="field-sub-hint">訪客點擊進場解鎖音訊後，同步以數位人語音播報一次歡迎詞。</span>
          </div>
          <div class="field-control-area">
            <label class="std-switch">
              <input
                id="stage-welcome-speak"
                type="checkbox"
                v-model="selectedWelcomeSpeak"
              >
              <span class="std-slider-track"></span>
            </label>
          </div>
        </div>

        <div class="setting-form-row" style="align-items: flex-start;">
          <div class="field-label-group">
            <span class="field-main-label">訪客推薦提問（0–4 題）</span>
            <span class="field-sub-hint">顯示於獨立舞台供訪客一鍵點選發問；未設定時舞台保持極簡不顯示。</span>
          </div>
          <div class="field-control-area flex-col" style="width: 100%; gap: 8px;">
            <div
              v-for="(_prompt, index) in selectedRecommendedPrompts"
              :key="`recommended-prompt-${index}`"
              style="display: flex; gap: 8px; align-items: center; width: 100%;"
            >
              <input
                :id="`stage-recommended-prompt-${index}`"
                type="text"
                class="std-input"
                maxlength="200"
                v-model="selectedRecommendedPrompts[index]"
                :placeholder="`推薦提問 ${index + 1}`"
                :aria-label="`訪客推薦提問 ${index + 1}`"
                style="flex: 1;"
              >
              <button
                type="button"
                class="btn-secondary"
                style="padding: 6px 10px; font-size: 12px;"
                @click="removeRecommendedPrompt(index)"
                :aria-label="`移除推薦提問 ${index + 1}`"
              >
                移除
              </button>
            </div>
            <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
              <button
                id="stage-add-recommended-prompt"
                type="button"
                class="btn-secondary"
                style="padding: 6px 12px; font-size: 12px;"
                :disabled="selectedRecommendedPrompts.length >= 4"
                @click="addRecommendedPrompt"
              >
                <i class="bi bi-plus-lg"></i> 新增推薦提問（{{ selectedRecommendedPrompts.length }}/4）
              </button>
              <span v-if="stageRecommendedPromptsError" class="field-sub-hint" role="alert" style="color: #e57070;">最多 4 題，每題最多 200 字。</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 右欄：大尺寸 9:16 舞台即時對照全景視窗 (滿板震撼) -->
    <section class="stage-live-preview-card stage-layout-preview">
      <span style="font-size: 14px; font-weight: 700; color: var(--text-primary); display: flex; align-items: center; gap: 6px;">
        <i class="bi bi-eye-fill" style="color: var(--brand-light);"></i> 9:16 舞台即時對照全景 (所見即所得)
      </span>
      <div
        ref="stagePreviewRef"
        class="interactive-large-stage stage-direct-editor standalone-stage-preview" data-composer-canvas
        :data-board-style="selectedBoardStyle"
        @pointermove="moveStageDirectEdit"
        @pointerup="finishStageDirectEdit"
        @pointercancel="finishStageDirectEdit"
      >
        <img
          v-if="stageScenePreviewUrl"
          class="stage-preview-avatar"
          :src="stageScenePreviewUrl"
          :alt="`${stagePreviewAvatarName} 數位人舞台預覽`"
        >
        <div v-else class="mini-avatar-shape"></div>
        <div class="stage-preview-mode"><span class="stage-preview-mode-dot"></span><span>點擊開始收音</span></div>
        <!-- 即時同步的浮動看板 -->
        <div
          class="mini-board-rect stage-preview-float-board"
          id="miniBoardRect"
          :class="`board-style-${selectedBoardStyle}`"
          :style="stagePreviewBoardStyle"
          role="button"
          tabindex="0"
          aria-label="拖曳調整看板位置"
          @pointerdown.stop.prevent="startStageDirectEdit('board', $event)"
        >
          <div class="stage-preview-board-header">
            <span>回答看板</span>
            <span class="stage-preview-count-pill">預覽</span>
          </div>
          <div class="stage-preview-board-content">
            <span class="stage-preview-kicker">ON SCREEN</span>
            <strong>第一次展示，準備這四件事</strong>
            <span class="stage-preview-source">控制台預覽 · 對位置與大小</span>
            <span class="stage-preview-item"><b>01</b> 選擇看板位置，避免遮擋人物與字幕。</span>
            <span class="stage-preview-item"><b>02</b> 拖曳整張看板即可移動。</span>
          </div>
        </div>
        <button
          type="button"
          class="stage-preview-board-open"
          :style="stagePreviewBoardOpenPresentation.style"
          :data-edge="stagePreviewBoardOpenPresentation.edge"
          aria-label="拖曳調整展開看板按鈕位置"
          @pointerdown.stop.prevent="startStageDirectEdit('board-open', $event)"
        ><span class="stage-board-open-icon" aria-hidden="true">{{ stagePreviewBoardOpenPresentation.icon }}</span> 展開看板</button>
        <ConversationComposer v-if="composerDraft.composer_enabled" class="stage-preview-composer"
          stage preview :settings="composerDraft" :enabled="composerDraft.composer_enabled"
          @layout="stagePreviewComposerBox = $event"
          @pointerdown.stop.prevent="startStageDirectEdit('composer', $event)"
          tabindex="0" role="img" aria-label="輸入框位置預覽，可使用左側滑桿調整" />
        <div class="stage-preview-mic-wrap" :style="stagePreviewMicStyle">
          <button
            type="button"
            class="stage-preview-mic"
            aria-label="拖曳調整麥克風位置"
            @pointerdown.stop.prevent="startStageDirectEdit('mic', $event)"
          >
            <span class="stage-preview-ring"></span><span class="stage-preview-ring second"></span>
            <i class="bi bi-mic-fill"></i>
          </button>
          <span class="stage-preview-mic-hint">直接說話</span>
        </div>
        <div
          class="stage-preview-captions" ref="stagePreviewCaptionRef"
          :style="stagePreviewCaptionStyle"
          role="button"
          tabindex="0"
          aria-label="拖曳調整即時字幕帶展示區域"
          @pointerdown.stop.prevent="startStageDirectEdit('caption', $event)"
        >
          <span class="stage-preview-said">準備好後，直接開始對話</span>
          <div class="stage-preview-reply">「即時字幕帶展示區域」</div>
        </div>
      </div>
      <span style="font-size: 11.5px; color: var(--text-tertiary);">
        可直接拖曳輸入框、看板、麥克風或展開看板按鈕；放開後會套用並保存到數位人舞台。亦可用左側滑桿微調。
      </span>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { avatarScenePreviewUrl } from '../../scenePreview.js'
import { composerGeometry } from '../../conversationAttachments.js'
import ConversationComposer from '../ConversationComposer.vue'
import {
  boardReopenPresentation,
  micStyle,
  placeStageBoard,
  placeStageCaption,
  previewScale,
  STAGE_CAPTION_RATIO
} from '../../stageBoardLayout.js'

const props = defineProps({
  active: { type: Boolean, default: false }
})

const emit = defineEmits(['notification', 'request-confirm'])

const { t } = useI18n()
const {
  runtime,
  applyingStage,
  backgrounds,
  loadBackgrounds,
  uploadBackground,
  selectBackground,
  deleteBackground,
  restoreBackground,
  selectedAvatarId,
  selectedStageCaptionMaxChars,
  selectedStageIdleResetSeconds,
  stageIdleResetError,
  selectedCaptionX,
  selectedCaptionY,
  selectedCaptionWidth,
  selectedBoardStyle,
  selectedBoardWidth,
  selectedBoardHeight,
  selectedBoardTransparency,
  selectedBoardX,
  selectedBoardY,
  selectedBoardPreset,
  selectedBoardPreview,
  selectedBoardOpenX,
  selectedBoardOpenY,
  selectedMicX,
  selectedMicY,
  selectedMicPreset,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedRecommendedPrompts,
  stageWelcomeError,
  stageRecommendedPromptsError,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  selectBoardPreset,
  selectMicPreset,
  markMicPositionCustom,
  composerDraft,
  applyStageSettings
} = useRuntimeSettings()

const stageBoardStyles = [
  { id: 'glass', icon: '🧊', label: '極簡毛玻璃', desc: '通透自然疊加' },
  { id: 'slate', icon: '🪨', label: '深岩板塊', desc: '高對比閱讀' },
  { id: 'cue', icon: '⚡', label: '專注提詞', desc: '俐落焦點外框' }
]

const boardPresets = [
  { id: 'tl', labelKey: 'settings.stage.presetTopLeft' },
  { id: 'tc', labelKey: 'settings.stage.presetTopCenter' },
  { id: 'tr', labelKey: 'settings.stage.presetTopRight' },
  { id: 'ml', labelKey: 'settings.stage.presetMidLeft' },
  { id: 'mc', labelKey: 'settings.stage.presetMidCenter' },
  { id: 'mr', labelKey: 'settings.stage.presetMidRight' },
  { id: 'bl', labelKey: 'settings.stage.presetBottomLeft' },
  { id: 'bc', labelKey: 'settings.stage.presetBottomCenter' },
  { id: 'br', labelKey: 'settings.stage.presetBottomRight' }
]

const composerFields = [
  { key: 'composer_x', label: '輸入框水平位置', min: 0, max: 100, unit: '%' },
  { key: 'composer_y', label: '輸入框垂直位置', min: 0, max: 100, unit: '%' },
  { key: 'composer_width', label: '輸入框寬度', min: 40, max: 100, unit: '%' },
  { key: 'composer_height', label: '輸入框高度', min: 120, max: 480, unit: 'px' },
  { key: 'composer_font_size', label: '輸入框字級', min: 12, max: 28, unit: 'px' },
  { key: 'composer_opacity', label: '輸入框背景不透明度', min: 0, max: 100, unit: '%' }
]

const backgroundFileInput = ref(null)
const stagePreviewRef = ref(null)
const stagePreviewSize = ref({ width: 405, height: 720 })
const stagePreviewCaptionRef = ref(null)
const stagePreviewCaptionHeight = ref(120)
const stagePreviewComposerBox = ref(null)
let composerDragOffset = null
let stagePreviewObserver = null
const stageDirectEditTarget = ref('')

const currentBoardStyleLabel = computed(() => {
  const s = stageBoardStyles.find(item => item.id === selectedBoardStyle.value)
  return s ? s.label : '毛玻璃'
})

const stagePreviewAvatar = computed(() => {
  const avatarId = selectedAvatarId.value || runtime.avatar.avatar_id
  return runtime.characters.find((character) => character.id === avatarId) || null
})

const stageScenePreviewUrl = computed(() => avatarScenePreviewUrl(
  stagePreviewAvatar.value,
  runtime.stage?.background_id
))

const stagePreviewAvatarName = computed(() => (
  stagePreviewAvatar.value?.label || stagePreviewAvatar.value?.name || stagePreviewAvatar.value?.id || '目前數位人'
))

const stagePreviewBoardStyle = computed(() => {
  const stageWidth = stagePreviewSize.value.width
  const stageHeight = stagePreviewSize.value.height
  const scale = previewScale(stageWidth, stageHeight)
  const box = placeStageBoard({
    stageW: stageWidth,
    stageH: stageHeight,
    targetW: Number(selectedBoardWidth.value),
    targetH: Number(selectedBoardHeight.value),
    x: Number(selectedBoardX.value),
    y: Number(selectedBoardY.value),
    scale,
    captionRatio: STAGE_CAPTION_RATIO
  })
  return {
    top: `${box.top}px`,
    left: `${box.left}px`,
    width: `${box.width}px`,
    height: `${box.height}px`,
    opacity: Math.max(0.2, 1 - Number(selectedBoardTransparency.value) / 100)
  }
})

const stagePreviewMicStyle = computed(() => micStyle(selectedMicX.value, selectedMicY.value))
const stagePreviewBoardOpenPresentation = computed(() => boardReopenPresentation(
  selectedBoardOpenX.value,
  selectedBoardOpenY.value
))
const stagePreviewCaptionStyle = computed(() => placeStageCaption({
  stageW: stagePreviewSize.value.width,
  stageH: stagePreviewSize.value.height,
  x: selectedCaptionX.value,
  y: selectedCaptionY.value,
  width: selectedCaptionWidth.value,
  captionH: stagePreviewCaptionHeight.value,
  composer: composerDraft.composer_enabled ? stagePreviewComposerBox.value : null
}))

const measureStagePreview = () => {
  const stageNode = stagePreviewRef.value
  if (!stageNode?.clientWidth || !stageNode?.clientHeight) return
  stagePreviewSize.value = { width: stageNode.clientWidth, height: stageNode.clientHeight }
  const captions = stagePreviewCaptionRef.value
  if (captions) stagePreviewCaptionHeight.value = Math.max(captions.offsetHeight, captions.scrollHeight)
}

const observeStagePreview = () => {
  stagePreviewObserver?.disconnect()
  if (!window.ResizeObserver) return
  stagePreviewObserver = new ResizeObserver(measureStagePreview)
  if (stagePreviewRef.value) stagePreviewObserver.observe(stagePreviewRef.value)
  if (stagePreviewCaptionRef.value) stagePreviewObserver.observe(stagePreviewCaptionRef.value)
  measureStagePreview()
}

const clampPercent = (value) => Math.max(0, Math.min(100, Math.round(value)))

const startStageDirectEdit = (target, event) => {
  stageDirectEditTarget.value = target
  if (target === 'composer') {
    const bounds = event.currentTarget.getBoundingClientRect()
    composerDragOffset = { x: event.clientX - bounds.left, y: event.clientY - bounds.top }
  }
  event.currentTarget.setPointerCapture?.(event.pointerId)
}

const moveStageDirectEdit = (event) => {
  const target = stageDirectEditTarget.value
  const rect = stagePreviewRef.value?.getBoundingClientRect()
  if (!target || !rect?.width || !rect?.height) return

  const x = ((event.clientX - rect.left) / rect.width) * 100
  const y = ((event.clientY - rect.top) / rect.height) * 100
  if (target === 'composer') {
    const canvas = stagePreviewRef.value
    const scale = rect.width / (canvas.offsetWidth || rect.width)
    const box = composerGeometry(composerDraft, canvas.clientWidth, canvas.clientHeight)
    const left = (event.clientX - rect.left - composerDragOffset.x) / scale - canvas.clientLeft
    const top = (event.clientY - rect.top - composerDragOffset.y) / scale - canvas.clientTop
    composerDraft.composer_x = clampPercent((left - box.pad) / Math.max(1, canvas.clientWidth - box.width - box.pad * 2) * 100)
    composerDraft.composer_y = clampPercent((top - box.pad) / Math.max(1, canvas.clientHeight - box.height - box.pad * 2) * 100)
    return
  }
  if (target === 'mic') {
    selectedMicX.value = clampPercent(x)
    selectedMicY.value = clampPercent(y)
    selectedMicPreset.value = 'custom'
    return
  }
  if (target === 'board-open') {
    selectedBoardOpenX.value = clampPercent(x)
    selectedBoardOpenY.value = clampPercent(y)
    return
  }
  if (target === 'caption') {
    selectedCaptionX.value = clampPercent(x)
    selectedCaptionY.value = clampPercent(y)
    return
  }

  const stageWidth = rect.width
  const stageHeight = rect.height
  const scale = previewScale(stageWidth, stageHeight)
  const box = placeStageBoard({
    stageW: stageWidth,
    stageH: stageHeight,
    targetW: Number(selectedBoardWidth.value),
    targetH: Number(selectedBoardHeight.value),
    x: Number(selectedBoardX.value),
    y: Number(selectedBoardY.value),
    scale,
    captionRatio: STAGE_CAPTION_RATIO
  })
  const stageX = ((event.clientX - rect.left) / rect.width) * stageWidth
  const stageY = ((event.clientY - rect.top) / rect.height) * stageHeight
  const maxX = Math.max(1, stageWidth - box.inset * 2 - box.width)
  const maxY = Math.max(1, stageHeight - box.captionH - box.inset - box.height)
  selectedBoardX.value = clampPercent(((stageX - box.inset - box.width / 2) / maxX) * 100)
  selectedBoardY.value = clampPercent(((stageY - box.inset - box.height / 2) / maxY) * 100)
  selectedBoardPreset.value = 'custom'
}

const finishStageDirectEdit = async () => {
  if (!stageDirectEditTarget.value) return
  stageDirectEditTarget.value = ''
  composerDragOffset = null
  try {
    await applyStageSettings()
    emit('notification', '舞台位置已套用。', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyStage = async () => {
  try {
    await applyStageSettings()
    emit('notification', { type: 'success', title: '舞台設定已套用', message: `看板樣式：${currentBoardStyleLabel.value}` })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法套用舞台設定', message: error.message })
  }
}

const handleUploadBackground = async () => {
  const input = backgroundFileInput.value
  const file = input?.files?.[0]
  if (!file) return
  try {
    const item = await uploadBackground(file)
    await selectBackground(item.id)
    if (input) input.value = ''
    emit('notification', { type: 'success', title: '背景已套用', message: item.label })
  } catch (error) {
    emit('notification', { type: 'error', title: '上傳背景失敗', message: error.message })
  }
}

const handleSelectBackground = async (id) => {
  try {
    await selectBackground(id)
    emit('notification', { type: 'success', title: id ? '背景已切換' : '已恢復原始綠幕', message: id || '未套用背景' })
  } catch (error) {
    emit('notification', { type: 'error', title: '切換背景失敗', message: error.message })
  }
}

const requestDeleteBackground = (background) => {
  emit('request-confirm', {
    kind: 'delete-background',
    title: '確定刪除背景？',
    message: `「${background.label}」會移至背景回收區，可隨時復原。`,
    onConfirm: async () => {
      try {
        await deleteBackground(background.id)
        emit('notification', { type: 'success', title: '背景已移至回收區', message: background.label })
      } catch (error) {
        emit('notification', { type: 'error', title: '刪除背景失敗', message: error.message })
      }
    }
  })
}

const handleRestoreBackground = async (archiveName) => {
  try {
    await restoreBackground(archiveName)
    emit('notification', { type: 'success', title: '背景已復原', message: archiveName })
  } catch (error) {
    emit('notification', { type: 'error', title: '復原背景失敗', message: error.message })
  }
}

onMounted(() => {
  nextTick(observeStagePreview)
})

onUnmounted(() => {
  stagePreviewObserver?.disconnect()
})

watch(() => props.active, (isActive) => {
  if (isActive) {
    nextTick(measureStagePreview)
    loadBackgrounds().catch(() => {})
  }
})

defineExpose({
  loadBackgrounds
})
</script>

<style scoped>
.stage-layout-preview .standalone-stage-preview{width:100%;max-width:calc(min(82dvh,760px) * .5625);height:auto;min-height:0;aspect-ratio:9 / 16;margin-inline:auto;border:0;box-shadow:0 0 0 1px var(--border-subtle)}
.stage-preview-composer{z-index:6;cursor:grab;touch-action:none}
</style>
