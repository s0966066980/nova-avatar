<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <!-- 左欄：演算法引擎與貼回畫質參數 -->
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-layers-fill"></i> 推理引擎與畫質調優</div>
        <div class="card-subtitle-desc">選擇驅動人臉口型的神經網路架構與高清貼回參數。</div>
      </div>
      <button
        type="button"
        class="btn-apply-primary btn-apply-compact"
        :disabled="applyingQuality"
        @click="handleApplyMouthQuality"
      >
        <i class="bi bi-check2" :class="{ spin: applyingQuality }"></i> 套用畫質
      </button>
    </div>

    <div class="grid-options-row">
      <div
        class="option-card-btn"
        :class="{ selected: selectedEngine === 'musetalk' }"
        @click="selectEngine('musetalk')"
      >
        <div class="opt-header-line">
          <span class="opt-title">MuseTalk (Supported / Commercial)</span>
          <span class="opt-badge">推薦高畫質</span>
        </div>
        <span class="opt-detail">潛空間擴散模型，口型細緻自然，邊緣連續無抖動。</span>
      </div>
      <button
        type="button"
        class="option-card-btn"
        :class="{ selected: selectedEngine === 'feathertalk' }"
        @click="selectEngine('feathertalk')"
      >
        <span class="opt-header-line">
          <span class="opt-title">FeatherTalk</span>
        </span>
        <span class="opt-detail">使用角色專屬權重即時驅動唇形。</span>
      </button>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="paste-interpolation" class="field-main-label">{{ t('settings.quality.pasteInterpolation') }}</label>
        <span class="field-sub-hint">Lanczos 提供最佳邊緣文字級銳利度</span>
      </div>
      <div class="field-control-area">
        <select
          id="paste-interpolation"
          class="std-select"
          v-model="qualityDraft.paste_interpolation"
        >
          <option value="lanczos">Lanczos (最佳高清晰度 · 推薦)</option>
          <option value="bicubic">Bicubic (雙立方平滑)</option>
          <option value="bilinear">Bilinear (傳統雙線性)</option>
        </select>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="mouth-sharpen" class="field-main-label">{{ t('settings.quality.mouthSharpen') }}</label>
        <span class="field-sub-hint">消除唇邊貼回模糊，建議 0.5–0.8</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <input
            id="mouth-sharpen"
            type="range"
            class="std-range"
            min="0"
            max="2"
            step="0.1"
            v-model.number="qualityDraft.mouth_sharpen"
          >
          <span class="std-val-pill">{{ qualityDraft.mouth_sharpen }}</span>
        </div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="bbox-shift" class="field-main-label">{{ t('settings.quality.bboxShift') }}</label>
        <span class="field-sub-hint">調整唇部框選區域上下偏移</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <input
            id="bbox-shift"
            type="range"
            class="std-range"
            min="-30"
            max="30"
            step="1"
            v-model.number="qualityDraft.bbox_shift"
          >
          <span class="std-val-pill">{{ qualityDraft.bbox_shift }}px</span>
        </div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="extra-margin" class="field-main-label">{{ t('settings.quality.extraMargin') }}</label>
        <span class="field-sub-hint">外擴邊距控制</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <input
            id="extra-margin"
            type="range"
            class="std-range"
            min="0"
            max="50"
            step="1"
            v-model.number="qualityDraft.extra_margin"
          >
          <span class="std-val-pill">{{ qualityDraft.extra_margin }}px</span>
        </div>
      </div>
    </div>

    <p class="card-footnote">{{ t('settings.quality.rebuildHint') }}</p>
  </section>

  <!-- 右欄：滿板大縮圖角色相簿與匯入 -->
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-person-bounding-box"></i> 現有數位人角色庫</div>
        <div class="card-subtitle-desc">全景滿板展示，解析度與規格一清二楚。</div>
      </div>
      <button
        type="button"
        class="btn-apply-primary btn-apply-compact"
        :disabled="applyingAvatar || profilesApplied"
        :title="profilesApplied ? profileOwnedHint : ''"
        @click="handleApplyAvatar"
      >
        <i class="bi bi-check2" :class="{ spin: applyingAvatar }"></i> 切換角色
      </button>
    </div>
    <p v-if="profilesApplied" class="card-footnote" role="status" data-testid="profile-owned-hint">{{ profileOwnedHint }}</p>

    <div v-if="filteredCharacters.length" class="avatar-cards-grid">
      <div
        v-for="char in filteredCharacters"
        :key="char.id"
        class="avatar-item-card"
        :class="{ selected: selectedAvatarId === char.id }"
        @click="selectCharacter(char.id)"
      >
        <div class="avatar-preview-face">
          <img v-if="char.preview_url || char.thumbnail" class="avatar-preview-img" :src="char.preview_url || char.thumbnail" :alt="char.label || char.name || char.id">
          <i v-else class="bi bi-person-fill"></i>
          <span class="avatar-badge-active" v-if="runtime.avatar.avatar_id === char.id">使用中</span>
        </div>
        <div class="avatar-meta-row">
          <div class="avatar-name-txt">{{ char.label || char.name || char.id }}</div>
          <div class="avatar-specs-txt">{{ char.resolution || '1080x1920' }} · {{ char.fps || 25 }}fps · {{ selectedEngine }}</div>
        </div>
        <div class="avatar-card-footer">
          <small>{{ char.green_screen ? '綠幕角色 · 可換背景' : '既有角色' }}</small>
          <button type="button" class="btn-secondary"
            :disabled="runtime.avatar.avatar_id === char.id || importing"
            :aria-label="`刪除 ${char.label || char.id}`"
            @click.stop="requestDeleteAvatar(char)">刪除</button>
        </div>
      </div>
    </div>
    <div v-else-if="!filteredCharacters.length && !loadingSettings" class="empty-state-card">
      <i class="bi bi-person-video3" aria-hidden="true"></i>
      <strong>目前沒有可顯示的數位人角色</strong>
      <span v-if="settingsError">請先重新連線後端並重新載入設定。</span>
      <span v-else>{{ t('settings.avatar.emptyCharacters') }}</span>
    </div>

    <SettingsRecycleBin
      title="本機回收區"
      :rows="archivedCharacters.items"
      label-key="avatar_id"
      purgeable
      @restore="item => handleRestoreAvatar(item.archive_name)"
      @purge="item => requestPermanentlyDeleteAvatar(item)" />

    <div class="card-section">
      <span class="card-section-title">
        <i class="bi bi-cloud-arrow-up-fill" aria-hidden="true"></i> 匯入自訂短影片以產生新角色
      </span>
      <div
        class="import-dropzone"
        @dragover.prevent="onImportDragOver"
        @drop.prevent="onImportDrop"
        @click="importFileInput?.click()"
      >
        <input
          ref="importFileInput"
          type="file"
          accept="video/mp4,video/quicktime,video/webm"
          hidden
          @change="onImportFileChange"
        >
        <i class="bi bi-film import-dropzone-icon" aria-hidden="true"></i>
        <span v-if="importFile">{{ importFile.name }} (點擊替換)</span>
        <span v-else>拖曳 MP4 / MOV 正面影片至此，或點擊選取檔案</span>
      </div>
      <label v-if="selectedEngine === 'musetalk'" class="import-check">
        <input type="checkbox" v-model="importGreenScreen"> 上傳影片為綠幕素材（建立後可使用舞台背景）
      </label>
      <div v-if="importFile" class="import-row">
        <input
          type="text"
          class="chat-text-entry"
          v-model="importAvatarId"
          :placeholder="importNamePlaceholder"
        >
        <button
          type="button"
          class="btn-apply-primary"
          :disabled="!canStartImport"
          @click="handleImportCharacter"
        >
          開始建立
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
// The apply and trash actions stay with the settings panel; they arrive as emits and
// callbacks so the panel keeps one handle on the runtime settings for saving.
import { computed, ref } from 'vue'
import SettingsRecycleBin from './SettingsRecycleBin.vue'
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { useRoles } from '../../composables/useRoles.js'

defineProps({
  requestDeleteAvatar: { type: Function, required: true },
  handleRestoreAvatar: { type: Function, required: true },
  requestPermanentlyDeleteAvatar: { type: Function, required: true }
})
const emit = defineEmits(['apply-quality', 'apply-avatar', 'notification'])

const { t } = useI18n()
const {
  runtime,
  loadingSettings,
  applyingAvatar,
  archivedCharacters,
  qualityDraft,
  applyingQuality,
  settingsError,
  selectedEngine,
  selectedAvatarId,
  filteredCharacters,
  loadRuntimeSettings,
  importCharacter,
  importing,
  selectEngine,
  selectCharacter
} = useRuntimeSettings()

// Once role profiles are applied, the main profile owns the engine and avatar.
const { libraryRuntime: roleRuntime } = useRoles()
const profilesApplied = computed(() => Boolean(roleRuntime.profiles_applied))
const profileOwnedHint = '已套用數位人設定檔：請到「數位人、AI 與知識設定」的主數位人設定檔選擇推理引擎和人物素材，再套用組合。'

const handleApplyMouthQuality = () => emit('apply-quality')
const handleApplyAvatar = () => emit('apply-avatar')

const importFile = ref(null)
const importAvatarId = ref('')
const importGreenScreen = ref(true)
const importFileInput = ref(null)
const importNamePlaceholder = computed(() => `${selectedEngine.value || 'avatar'}_custom`)
const canStartImport = computed(() => !!importFile.value && !importing.value && !applyingAvatar.value)

const onImportDragOver = () => {}
const onImportDrop = (event) => {
  const file = event.dataTransfer?.files?.[0]
  if (file) importFile.value = file
}
const onImportFileChange = (event) => {
  const file = event.target.files?.[0]
  importFile.value = file || null
}

const handleImportCharacter = async () => {
  if (!canStartImport.value) return
  try {
    const result = await importCharacter({
      file: importFile.value,
      engine: selectedEngine.value,
      avatarId: importAvatarId.value.trim(),
      greenScreen: importGreenScreen.value
    })
    await loadRuntimeSettings()
    selectedEngine.value = result.engine
    selectedAvatarId.value = result.avatar_id
    importFile.value = null
    importAvatarId.value = ''
    if (importFileInput.value) importFileInput.value.value = ''
    emit('notification', t('notifications.avatarImported'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>
/* Absolute so a portrait preview cannot stretch the 4:3 frame. */
.avatar-preview-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: var(--radius-sm);
}
.avatar-card-footer {
  padding: 0 10px 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.import-dropzone {
  border: 1.5px dashed var(--border-default);
  border-radius: var(--radius-md);
  padding: 18px;
  text-align: center;
  color: var(--text-tertiary);
  background: var(--bg-input);
  cursor: pointer;
  overflow-wrap: anywhere;
}
.import-dropzone-icon {
  font-size: 26px;
  color: var(--brand);
  display: block;
  margin-bottom: 6px;
}
.import-check {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-top: 10px;
  font-size: 12px;
}
.import-row { margin-top: 10px; display: flex; gap: 8px; align-items: center; }
.import-row input { flex: 1; min-width: 0; }

.empty-state-card {
  min-height: 150px;
  padding: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  text-align: center;
  color: var(--text-tertiary);
  background: var(--bg-input);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-md);
}

.empty-state-card i { font-size: 30px; color: var(--brand); }
.empty-state-card strong { color: var(--text-primary); }
</style>
