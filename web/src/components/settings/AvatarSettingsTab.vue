<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-avatar"
    role="tabpanel"
    aria-labelledby="railTab-avatar"
  >
    <!-- 左欄：演算法引擎與貼回畫質參數 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-layers-fill"></i> MuseTalk 即時嘴型與畫質設定</div>
          <div class="card-subtitle-desc">選擇驅動人臉口型的神經網路架構與高清貼回參數。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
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
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="avatar-output-height" class="field-main-label">{{ t('settings.videoOutput.title') }}</label>
          <span id="avatar-output-hint" class="field-sub-hint">{{ t('settings.videoOutput.hint') }}</span>
        </div>
        <div class="field-control-area" style="display: flex; flex-direction: column; align-items: stretch; gap: 8px;">
          <select
            id="avatar-output-height"
            class="std-select"
            v-model.number="selectedOutputHeight"
            :disabled="applyingVideo"
            aria-describedby="avatar-output-hint avatar-output-dimensions avatar-output-error"
            :aria-invalid="Boolean(videoError)"
          >
            <option v-for="height in outputHeightOptions" :key="height" :value="height">
              {{ height === 0 ? t('settings.videoOutput.original') : `${height} px` }}
            </option>
          </select>
          <span id="avatar-output-dimensions" class="field-sub-hint" aria-live="polite">
            {{ outputDimensions ? `${t('settings.videoOutput.dimensions')} ${outputDimensions}` : t('settings.videoOutput.keepRatio') }}
          </span>
          <button
            type="button"
            class="btn-apply-primary"
            style="min-height: 44px;"
            :disabled="applyingVideo || !videoDirty"
            @click="handleApplyVideoSettings"
          >
            {{ t('settings.videoOutput.apply') }}
          </button>
          <span id="avatar-output-error" v-show="videoError" role="alert" style="color: var(--danger);">{{ videoError }}</span>
        </div>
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
            <option value="cubic">Bicubic (雙立方平滑)</option>
            <option value="linear">Bilinear (傳統雙線性)</option>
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
              v-model.number="qualityDraft.musetalk.bbox_shift"
            >
            <span class="std-val-pill">{{ qualityDraft.musetalk.bbox_shift }}px</span>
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
              v-model.number="qualityDraft.musetalk.extra_margin"
            >
            <span class="std-val-pill">{{ qualityDraft.musetalk.extra_margin }}px</span>
          </div>
        </div>
      </div>

      <div style="font-size: 11.5px; color: var(--text-tertiary); margin-top: 10px; line-height: 1.5;">
        {{ t('settings.quality.rebuildHint') }}
      </div>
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
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingAvatar"
          @click="handleApplyAvatar"
        >
          <i class="bi bi-check2" :class="{ spin: applyingAvatar }"></i> 切換角色
        </button>
      </div>

      <div v-if="filteredCharacters.length" class="avatar-cards-grid">
        <div
          v-for="char in filteredCharacters"
          :key="char.id"
          class="avatar-item-card"
          :class="{ selected: selectedAvatarId === char.id }"
          @click="selectCharacter(char.id)"
        >
          <div class="avatar-preview-face">
            <img v-if="char.preview_url || char.thumbnail" :src="char.preview_url || char.thumbnail" :alt="char.label || char.name || char.id" style="width: 100%; height: 100%; object-fit: cover; border-radius: var(--radius-sm);">
            <i v-else class="bi bi-person-fill"></i>
            <span class="avatar-badge-active" v-if="runtime.avatar.avatar_id === char.id">使用中</span>
          </div>
          <div class="avatar-meta-row">
            <div class="avatar-name-txt">{{ char.label || char.name || char.id }}</div>
            <div class="avatar-specs-txt">{{ char.resolution || '1080x1920' }} · {{ char.fps || 25 }}fps · {{ selectedEngine }}</div>
          </div>
          <div style="padding: 0 10px 10px; margin-top: auto; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px 8px;">
            <small style="min-width: 0;">{{ char.green_screen ? '綠幕角色 · 可換背景' : '既有角色' }}</small>
            <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px; flex-shrink: 0; white-space: nowrap;"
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

      <details v-if="archivedCharacters.items.length" style="margin-top: 14px;">
        <summary style="cursor: pointer; font-size: 12px;">本機回收區（{{ archivedCharacters.items.length }}）</summary>
        <div v-for="item in archivedCharacters.items" :key="item.archive_name"
          style="display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 0;">
          <span style="font-size: 12px;">{{ item.avatar_id }}</span>
          <div style="display: flex; align-items: center; gap: 6px;">
            <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px;"
              @click="handleRestoreAvatar(item.archive_name)">復原</button>
            <button type="button" class="btn-danger" style="padding: 3px 8px; font-size: 11px;"
              :aria-label="`永久刪除 ${item.avatar_id}`"
              @click="requestPermanentlyDeleteAvatar(item)">刪除</button>
          </div>
        </div>
      </details>

      <div style="border-top: 1px solid var(--border-subtle); padding-top: 14px; margin-top: 12px;">
        <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
          <i class="bi bi-cloud-arrow-up-fill" style="color: var(--brand-light);"></i> 匯入自訂短影片以產生新角色
        </span>
        <div
          style="border: 1.5px dashed var(--border-default); border-radius: var(--radius-md); padding: 18px; text-align: center; color: var(--text-tertiary); background: var(--bg-input); cursor: pointer;"
          @dragover.prevent="onImportDragOver"
          @drop.prevent="onImportDrop"
          @click="importFileInput?.click()"
        >
          <input
            ref="importFileInput"
            type="file"
            accept="video/mp4,video/quicktime,video/webm"
            style="display: none;"
            @change="onImportFileChange"
          >
          <i class="bi bi-film" style="font-size: 26px; color: var(--brand-light); display: block; margin-bottom: 6px;"></i>
          <span v-if="importFile">{{ importFile.name }} (點擊替換)</span>
          <span v-else>拖曳 MP4 / MOV 正面影片至此，或點擊選取檔案</span>
        </div>
        <label v-if="selectedEngine === 'musetalk'" style="display: flex; gap: 8px; align-items: center; margin-top: 10px; font-size: 12px;">
          <input type="checkbox" v-model="importGreenScreen"> 上傳影片為綠幕素材（建立後可使用舞台背景）
        </label>
        <fieldset
          v-if="faceDetectors.length"
          class="face-detector-fieldset"
          style="margin-top: 12px; padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-md);"
        >
          <legend style="font-size: 12px; font-weight: 600; color: var(--text-primary); padding: 0 4px;">臉部偵測器</legend>
          <div style="display: flex; flex-direction: column; gap: 8px; margin-top: 4px;">
            <label
              v-for="detector in faceDetectors"
              :key="detector.id"
              class="face-detector-option"
              :class="{ disabled: !detector.available }"
              style="display: flex; align-items: flex-start; gap: 8px; font-size: 12px; cursor: pointer;"
              :style="!detector.available ? 'opacity: 0.65; cursor: not-allowed;' : ''"
            >
              <input
                type="radio"
                name="face-detector"
                :value="detector.id"
                v-model="selectedFaceDetector"
                :disabled="!detector.available || importing"
                style="margin-top: 2px;"
              >
              <span style="display: flex; flex-direction: column; gap: 2px;">
                <strong style="color: var(--text-primary);">{{ detector.label }}</strong>
                <span style="color: var(--text-tertiary);">{{ detector.description }}</span>
                <span v-if="!detector.available && detector.reason" style="color: var(--warning);">{{ detector.reason }}</span>
              </span>
            </label>
          </div>
        </fieldset>
        <div v-if="importFile" style="margin-top: 10px; display: flex; gap: 8px; align-items: center;">
          <input
            type="text"
            class="chat-text-entry"
            v-model="importAvatarId"
            :placeholder="importNamePlaceholder"
            :disabled="importing"
            style="flex: 1;"
          >
          <button
            type="button"
            class="btn-apply-primary"
            :disabled="!canStartImport"
            @click="handleImportCharacter"
          >
            {{ importing ? '建立中…' : '開始建立' }}
          </button>
        </div>
        <div
          v-if="importing && importJob"
          class="stt-prewarm-progress"
          role="status"
          aria-live="polite"
          style="margin-top: 10px;"
        >
          <div
            class="progress-track"
            role="progressbar"
            aria-label="角色建立進度"
            :aria-valuenow="importJob.progress ?? 0"
            aria-valuemin="0"
            aria-valuemax="100"
          >
            <div
              class="progress-fill"
              :style="{ width: `${Math.max(4, Math.min(100, Number(importJob.progress) || 0))}%`, height: '100%', background: 'linear-gradient(90deg, var(--brand), var(--brand-light))', borderRadius: '2px', transition: 'width 0.25s ease' }"
            ></div>
          </div>
          <p style="font-size: 12px; color: var(--text-tertiary); margin-top: 6px; margin-bottom: 0;">
            {{ importJob.progress ?? 0 }}% · {{ importJob.message || '正在處理角色素材' }}
          </p>
        </div>
        <div
          v-if="importError"
          class="runtime-state-banner error"
          role="alert"
          style="margin-top: 10px; margin-bottom: 0; min-height: 0; padding: 8px 12px; font-size: 12px;"
        >
          <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
          <span>{{ importError }}</span>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useI18n } from '../../composables/useI18n'
import { pendingNotification } from '../../composables/settings/settingsApi.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

const props = defineProps({
  active: { type: Boolean, default: false },
  isConnected: { type: Boolean, default: false }
})

const emit = defineEmits(['notification', 'avatar-ready', 'request-disconnect', 'request-confirm'])

const { t } = useI18n()
const {
  runtime,
  loadingSettings,
  applyingAvatar,
  archivedCharacters,
  loadArchivedCharacters,
  deleteCharacter,
  restoreCharacter,
  permanentlyDeleteCharacter,
  settingsError,
  selectedEngine,
  selectedAvatarId,
  faceDetectors,
  selectedFaceDetector,
  filteredCharacters,
  avatarDirty,
  loadRuntimeSettings,
  applyAvatar,
  applyMouthQuality,
  selectedOutputHeight,
  outputHeightOptions,
  outputDimensions,
  videoDirty,
  applyingVideo,
  videoError,
  applyVideoSettings,
  qualityDraft,
  applyingQuality,
  importCharacter,
  importing,
  importJob,
  importError,
  selectEngine,
  selectCharacter
} = useRuntimeSettings()

const importFile = ref(null)
const importAvatarId = ref('')
const importGreenScreen = ref(true)
const importFileInput = ref(null)
const importNamePlaceholder = computed(() => `${selectedEngine.value || 'avatar'}_custom`)
const canStartImport = computed(() => !!importFile.value && !importing.value && !applyingAvatar.value)

const onImportDragOver = () => {}
const onImportDrop = (event) => {
  const file = event.dataTransfer?.files?.[0]
  if (file) {
    importFile.value = file
  }
}

const onImportFileChange = (event) => {
  const file = event.target?.files?.[0]
  if (file) {
    importFile.value = file
  }
}

const handleImportCharacter = async () => {
  if (!importFile.value) return
  try {
    if (props.isConnected) {
      emit('request-disconnect')
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    const job = await importCharacter({
      file: importFile.value,
      engine: selectedEngine.value || 'musetalk',
      avatarId: importAvatarId.value.trim(),
      greenScreen: importGreenScreen.value,
      faceDetector: selectedFaceDetector.value || 's3fd'
    })
    await loadRuntimeSettings()
    if (job.avatar_id) {
      selectCharacter(job.avatar_id)
    }
    importFile.value = null
    importAvatarId.value = ''
    selectedFaceDetector.value = 's3fd'
    if (importFileInput.value) {
      importFileInput.value.value = ''
    }
    emit('notification', { type: 'success', title: '角色建立完成', message: `已新增角色 ${job.avatar_id || ''}` })
  } catch (error) {
    emit('notification', { type: 'error', title: '建立角色失敗', message: error.message })
  }
}

const handleApplyVideoSettings = async () => {
  try {
    await applyVideoSettings()
    const savedMsg = props.isConnected ? t('settings.videoOutput.savedReconnect') : t('settings.videoOutput.saved')
    emit('notification', { type: 'success', title: t('settings.videoOutput.title'), message: outputDimensions.value || savedMsg })
  } catch (error) {
    emit('notification', { type: 'error', title: t('settings.videoOutput.title'), message: error.message })
  }
}

const handleApplyMouthQuality = async () => {
  try {
    await applyMouthQuality()
    emit('notification', { type: 'success', title: '畫質參數已套用', message: '嘴型銳化與貼回插值已即時更新' })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法套用畫質參數', message: error.message })
  }
}

const applyAvatarChange = async () => {
  try {
    const data = await applyAvatar()
    if (data?.pending) {
      emit('notification', pendingNotification('數位人變更已排程', data))
      return
    }
    emit('avatar-ready', data)
    emit('notification', { type: 'success', title: '數位人已切換', message: `目前使用 ${data.type} / ${data.avatar_id}` })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法切換數位人', message: error.message })
  }
}

const handleApplyAvatar = () => {
  applyAvatarChange()
}

const requestDeleteAvatar = (character) => {
  emit('request-confirm', {
    kind: 'delete-avatar',
    title: '確定刪除角色？',
    message: `「${character.label || character.id}」會移至本機回收區，可於下方復原。`,
    onConfirm: async () => {
      try {
        await deleteCharacter(character.id)
        emit('notification', { type: 'success', title: '已移至回收區', message: character.label || character.id })
      } catch (error) {
        emit('notification', { type: 'error', title: '刪除失敗', message: error.message })
      }
    }
  })
}

const handleRestoreAvatar = async (archiveName) => {
  try {
    await restoreCharacter(archiveName)
    emit('notification', { type: 'success', title: '已復原角色', message: archiveName })
  } catch (error) {
    emit('notification', { type: 'error', title: '復原失敗', message: error.message })
  }
}

const requestPermanentlyDeleteAvatar = (item) => {
  emit('request-confirm', {
    kind: 'purge-avatar',
    title: '確定永久刪除？',
    message: `將徹底移除「${item.avatar_id}」的回收區備份且無法復原。`,
    onConfirm: async () => {
      try {
        await permanentlyDeleteCharacter(item.archive_name)
        emit('notification', { type: 'success', title: '已永久刪除', message: item.avatar_id })
      } catch (error) {
        emit('notification', { type: 'error', title: '永久刪除失敗', message: error.message })
      }
    }
  })
}

defineExpose({
  loadArchivedCharacters
})
</script>
