<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <section v-show="page === 'library'" class="setting-card">
    <div class="card-title-row">
      <div>
      <div class="card-title-text"><i class="bi bi-person-bounding-box"></i> 人物素材管理</div>
      <div class="card-subtitle-desc">在「數位人、AI 與知識設定」選用人物素材。設定檔使用中的素材無法刪除。</div>
      </div>
      <button type="button" class="btn-apply-primary" @click="emit('make')">
        <i class="bi bi-plus-lg"></i> 製作新素材
      </button>
    </div>
    <div v-if="runtime.characters?.length" class="avatar-cards-grid">
      <div v-for="char in runtime.characters" :key="char.id" class="avatar-item-card">
        <div class="avatar-preview-face">
          <img v-if="char.preview_url || char.thumbnail" class="avatar-preview-img" :src="char.preview_url || char.thumbnail" :alt="char.label || char.name || char.id">
          <i v-else class="bi bi-person-fill"></i>
          <span class="avatar-badge-active" :title="usage[char.id]" v-if="usage[char.id]">{{ usage[char.id] }}</span>
        </div>
        <div class="avatar-meta-row">
          <div class="avatar-name-txt">{{ char.label || char.name || char.id }}</div>
          <div class="avatar-specs-txt">{{ char.resolution || '1080x1920' }} · {{ char.fps || 25 }}fps · {{ char.type === 'musetalk' ? 'MuseTalk' : 'FeatherTalk' }}</div>
        </div>
        <div class="avatar-card-footer">
          <small>{{ char.green_screen ? '綠幕角色 · 可換背景' : '既有角色' }}</small>
          <button type="button" class="btn-secondary"
            :disabled="Boolean(usage[char.id]) || importing"
            :aria-label="`刪除 ${char.label || char.id}`"
            @click.stop="requestDeleteAvatar(char)">刪除</button>
        </div>
      </div>
    </div>
    <div v-else-if="!runtime.characters?.length && !loadingSettings" class="empty-state-card">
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

  </section>
  <section v-show="page === 'make'" class="setting-card">
    <div class="card-title-text"><i class="bi bi-film"></i> 匯入自訂短影片</div>
    <p class="card-subtitle-desc">建立 MuseTalk 人物素材，不會訓練模型或切換舞台人物。</p>
    <input
      ref="importFileInput"
      type="file"
      accept="video/mp4,video/quicktime,video/webm"
      hidden
      @change="onImportFileChange"
    >
    <button
      type="button"
      class="import-dropzone"
      @dragover.prevent="onImportDragOver"
      @drop.prevent="onImportDrop"
      @click="importFileInput?.click()"
    >
      <i class="bi bi-film import-dropzone-icon" aria-hidden="true"></i>
      <span v-if="importFile">{{ importFile.name }} (點擊替換)</span>
      <span v-else>拖曳 MP4 / MOV 正面影片至此，或點擊選取檔案</span>
    </button>
    <label class="import-check">
      <input type="checkbox" v-model="importGreenScreen"> 上傳影片為綠幕素材（建立後可使用舞台背景）
    </label>
    <div v-if="importFile" class="import-row">
      <input
        type="text"
        class="chat-text-entry"
        v-model="importAvatarId"
        aria-label="人物素材識別碼"
        placeholder="人物素材識別碼（選填）"
      >
    </div>
    <h3 class="card-section-title">臉部裁切設定</h3>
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
            max="40"
            step="1"
            v-model.number="qualityDraft.musetalk.extra_margin"
          >
          <span class="std-val-pill">{{ qualityDraft.musetalk.extra_margin }}px</span>
        </div>
      </div>
    </div>

    <p class="card-footnote">只在製作時寫入。要修改既有素材，請重新匯入影片。</p>
    <div class="import-row">
      <button type="button" class="btn-apply-primary" :disabled="!canStartImport" @click="handleImportCharacter">
        {{ importing ? '製作中…' : '開始建立' }}
      </button>
      <template v-if="created">
        <span role="status">已建立 {{ created }}，請在設定檔選用。</span>
        <button type="button" class="btn-secondary" @click="emit('profiles')">前往數位人設定</button>
      </template>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import SettingsRecycleBin from './SettingsRecycleBin.vue'
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { useRoles } from '../../composables/useRoles.js'

defineProps({
  page: { type: String, default: 'library' },
  requestDeleteAvatar: { type: Function, required: true },
  handleRestoreAvatar: { type: Function, required: true },
  requestPermanentlyDeleteAvatar: { type: Function, required: true }
})
const emit = defineEmits(['make', 'profiles', 'notification'])
const { t } = useI18n()
const {
  runtime, loadingSettings, archivedCharacters, qualityDraft, settingsError,
  loadRuntimeSettings, importCharacter, importing
} = useRuntimeSettings()
const { roleLibrary } = useRoles()
const usage = computed(() => {
  const labels = Object.create(null)
  for (const profile of roleLibrary?.value?.profiles || []) {
    const id = profile.avatar_id
    labels[id] = labels[id] ? labels[id] + '、' + profile.name : profile.name
  }
  const current = runtime.avatar?.avatar_id
  if (current && !labels[current]) labels[current] = '使用中'
  return labels
})
const created = ref('')
const importFile = ref(null)
const importAvatarId = ref('')
const importGreenScreen = ref(true)
const importFileInput = ref(null)
const canStartImport = computed(() => !!importFile.value && !importing.value)

const onImportDragOver = () => {}
const onImportDrop = (event) => {
  const file = event.dataTransfer?.files?.[0]
  if (file) importFile.value = file
  created.value = ''
}
const onImportFileChange = (event) => {
  const file = event.target.files?.[0]
  importFile.value = file || null
  created.value = ''
}

const handleImportCharacter = async () => {
  if (!canStartImport.value) return
  created.value = ''
  try {
    const result = await importCharacter({
      file: importFile.value,
      engine: 'musetalk',
      avatarId: importAvatarId.value.trim(),
      greenScreen: importGreenScreen.value
    })
    await loadRuntimeSettings()
    created.value = result.avatar_id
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
.avatar-badge-active { max-width: 90%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.avatar-cards-grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,235px),1fr))}
.avatar-preview-face{aspect-ratio:4/5;height:auto}
.avatar-preview-img{object-position:50% 12%}
.avatar-card-footer button{white-space:nowrap}
.avatar-card-footer small{font-size:12px}
.avatar-item-card { max-width: 360px; cursor: default; }
/* Absolute so a portrait preview cannot stretch the preview frame. */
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
