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
      <div class="card-title-text"><i class="bi bi-person-bounding-box"></i> {{ t('人物素材管理') }}</div>
      <div class="card-subtitle-desc">{{ t('在「數位人、AI 與知識設定」選用人物素材。設定檔使用中的素材無法刪除。') }}</div>
      </div>
      <button type="button" class="btn-apply-primary" @click="emit('make')">
        <i class="bi bi-plus-lg"></i> {{ t('製作新素材') }}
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
          <div class="avatar-specs-txt">{{ char.resolution || '1080x1920' }} · {{ char.fps || 25 }}fps · MuseTalk</div>
        </div>
        <div class="avatar-card-footer">
          <small>{{ char.green_screen ? t('綠幕角色 · 可換背景') : t('既有角色') }}</small>
          <button type="button" class="btn-secondary"
            :disabled="Boolean(usage[char.id]) || importing"
            :aria-label="t('刪除 {0}', char.label || char.id)"
            @click.stop="requestDeleteAvatar(char)">{{ t('刪除') }}</button>
        </div>
      </div>
    </div>
    <div v-else-if="!runtime.characters?.length && !loadingSettings" class="empty-state-card">
      <i class="bi bi-person-video3" aria-hidden="true"></i>
      <strong>{{ t('目前沒有可顯示的數位人角色') }}</strong>
      <span v-if="settingsError">{{ t('請先重新連線後端並重新載入設定。') }}</span>
      <span v-else>{{ t('請按「製作新素材」匯入正面短影片。') }}</span>
    </div>

    <SettingsRecycleBin
      :title="t('本機回收區')"
      :rows="archivedCharacters.items"
      label-key="avatar_id"
      purgeable
      @restore="item => handleRestoreAvatar(item.archive_name)"
      @purge="item => requestPermanentlyDeleteAvatar(item)" />

  </section>
  <section v-show="page === 'weights'" class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-cpu"></i> {{ t('MuseTalk 權重') }}</div>
        <div class="card-subtitle-desc">{{ t('所有 MuseTalk 人物共用一組權重，切換不會改動原始檔案。') }}</div>
      </div>
      <button type="button" class="btn-secondary" :disabled="applyingWeights" @click="handleReloadWeights">{{ t('重新讀取') }}</button>
    </div>
    <fieldset class="weights-list" :disabled="applyingWeights" :aria-label="t('選擇 MuseTalk 權重')">
      <label v-for="item in runtime.musetalk_weights.items" :key="item.id" class="weights-option">
        <input type="radio" name="musetalk-weights" :value="item.id" v-model="selectedWeights">
        <span>
          <strong>{{ t(item.label) }}</strong>
          <em v-if="item.id === runtime.musetalk_weights.selected">{{ t('使用中') }}</em>
          <small v-if="item.description">{{ t(item.description) }}</small>
        </span>
        <button v-if="item.id && item.id !== runtime.musetalk_weights.selected" type="button" class="btn-secondary weights-delete"
          :aria-label="t('刪除 {0}', item.label)" @click.prevent="weightsToDelete = item">{{ t('刪除') }}</button>
      </label>
    </fieldset>
    <p v-if="missingWeights" class="card-footnote" role="alert">{{ t('目前設定的權重「{0}」已不存在，請改選其他權重並套用。', runtime.musetalk_weights.selected) }}</p>
    <p v-if="runtime.avatar.type !== 'musetalk'" class="card-footnote">{{ t('目前使用其他推理引擎，選擇會在切換到 MuseTalk 時生效。') }}</p>
    <div class="import-row">
      <button type="button" class="btn-apply-primary" :disabled="applyingWeights || missingSelection || (!weightsDirty && runtime.model_ready)" @click="handleApplyWeights">
        {{ applyingWeights ? t('載入中…') : t('套用權重') }}
      </button>
    </div>
    <p v-if="!runtime.musetalk_weights.can_upload" class="card-footnote">{{ t('目前的 PyTorch 版本有安全漏洞，已停用網頁上傳。請在主機上將可信來源的檔案放進 models/musetalk/weights/。') }}</p>
    <form v-else class="weights-add" @submit.prevent="handleUploadWeights">
      <div class="card-title-text">{{ t('新增權重') }}</div>
      <p class="card-subtitle-desc">{{ t('只上傳可信來源的檔案，並自行確認權重授權。') }}</p>
      <label>{{ t('名稱（英文、數字、. - _）') }}<input v-model.trim="newWeights.name" name="weights-name" required pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*"></label>
      <label>{{ t('說明（選填）') }}<input v-model.trim="newWeights.description" name="weights-description" maxlength="300"></label>
      <label>unet.pth<FilePicker name="weights-unet" accept=".pth" required @change="newWeights.unet = $event.target.files[0]" /></label>
      <label>musetalk.json<FilePicker name="weights-config" accept=".json" required @change="newWeights.config = $event.target.files[0]" /></label>
      <button type="submit" class="btn-secondary" :disabled="uploadingWeights || !newWeights.name || !newWeights.unet || !newWeights.config">
        {{ uploadingWeights ? t('上傳中…請勿關閉頁面') : t('上傳權重') }}
      </button>
    </form>
    <SettingsRecycleBin
      :title="t('權重回收桶')"
      :rows="runtime.musetalk_weights.archived"
      label-key="id"
      purgeable
      @restore="handleRestoreWeights"
      @purge="item => weightsToPurge = item" />
    <SettingsConfirmDialog
      :open="!!weightsToPurge"
      :title="t('永久刪除 MuseTalk 權重')"
      :message="t('永久刪除「{0}」，無法復原。', weightsToPurge?.id)"
      danger
      @confirm="handlePurgeWeights"
      @cancel="weightsToPurge = null" />
    <SettingsConfirmDialog
      :open="!!weightsToDelete"
      :title="t('刪除 MuseTalk 權重')"
      :message="t('將「{0}」移入回收桶（models/musetalk/weights/.deleted），可以復原；磁碟空間要在回收桶永久刪除後才會釋放。', weightsToDelete?.label)"
      danger
      @confirm="handleDeleteWeights"
      @cancel="weightsToDelete = null" />
  </section>
  <section v-show="page === 'make'" class="setting-card">
    <div class="card-title-text"><i class="bi bi-film"></i> {{ t('匯入自訂短影片') }}</div>
    <p class="card-subtitle-desc">{{ t('建立 MuseTalk 人物素材，不會訓練模型或切換舞台人物。') }}</p>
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
      @dragover.prevent
      @drop.prevent="onImportDrop"
      @click="importFileInput?.click()"
    >
      <i class="bi bi-film import-dropzone-icon" aria-hidden="true"></i>
      <span v-if="importFile">{{ t('{0} (點擊替換)', importFile.name) }}</span>
      <span v-else>{{ t('拖曳 MP4 / MOV 正面影片至此，或點擊選取檔案') }}</span>
    </button>
    <label class="import-check">
      <input type="checkbox" v-model="importGreenScreen"> {{ t('上傳影片為綠幕素材（建立後可使用舞台背景）') }}
    </label>
    <div v-if="importFile" class="import-row">
      <input
        type="text"
        class="chat-text-entry"
        v-model="importAvatarId"
        :aria-label="t('人物素材識別碼')"
        :placeholder="t('人物素材識別碼（選填）')"
      >
    </div>
    <h3 class="card-section-title">{{ t('臉部裁切設定') }}</h3>
    <fieldset v-if="runtime.face_detectors.length" class="weights-list" :disabled="importing">
      <legend class="field-main-label">{{ t('臉部偵測器') }}</legend>
      <label v-for="item in runtime.face_detectors" :key="item.id" class="weights-option">
        <input type="radio" name="face-detector" :value="item.id" v-model="importFaceDetector" :disabled="!item.available">
        <span>
          <strong>{{ t(item.label) }}</strong>
          <small>{{ t(item.available ? item.description : item.reason) }}</small>
        </span>
      </label>
    </fieldset>
    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="bbox-shift" class="field-main-label">{{ t('臉框垂直位移') }}</label>
        <span class="field-sub-hint">{{ t('調整唇部框選區域上下偏移') }}</span>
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
        <label for="extra-margin" class="field-main-label">{{ t('下巴留白') }}</label>
        <span class="field-sub-hint">{{ t('外擴邊距控制') }}</span>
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

    <p class="card-footnote">{{ t('只在製作時寫入。要修改既有素材，請重新匯入影片。') }}</p>
    <div class="import-row">
      <button type="button" class="btn-apply-primary" :disabled="!canStartImport" @click="handleImportCharacter">
        {{ importing ? t('製作中…') : t('開始建立') }}
      </button>
      <template v-if="created">
        <span role="status">{{ t('已建立 {0}，請在設定檔選用。', created) }}</span>
        <button type="button" class="btn-secondary" @click="emit('profiles')">{{ t('前往數位人設定') }}</button>
      </template>
    </div>
  </section>
</template>

<script setup>
import { computed, ref, reactive } from 'vue'
import SettingsConfirmDialog from './SettingsConfirmDialog.vue'
import SettingsRecycleBin from './SettingsRecycleBin.vue'
import { t } from '../../composables/useI18n.js'
import FilePicker from '../FilePicker.vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { useRoles } from '../../composables/useRoles.js'

defineProps({
  page: { type: String, default: 'library' },
  requestDeleteAvatar: { type: Function, required: true },
  handleRestoreAvatar: { type: Function, required: true },
  requestPermanentlyDeleteAvatar: { type: Function, required: true }
})
const emit = defineEmits(['make', 'profiles', 'notification'])
const {
  runtime, loadingSettings, archivedCharacters, qualityDraft, settingsError,
  loadRuntimeSettings, importCharacter, importing,
  selectedWeights, applyingWeights, weightsDirty, loadMuseTalkWeights, applyMuseTalkWeights,
  uploadingWeights, uploadMuseTalkWeights, deleteMuseTalkWeights, restoreMuseTalkWeights, purgeMuseTalkWeights
} = useRuntimeSettings()
const { roleLibrary } = useRoles()
const usage = computed(() => {
  const labels = Object.create(null)
  for (const profile of roleLibrary?.value?.profiles || []) {
    const id = profile.avatar_id
    labels[id] = labels[id] ? labels[id] + t('、') + profile.name : profile.name
  }
  const current = runtime.avatar?.avatar_id
  if (current && !labels[current]) labels[current] = t('使用中')
  return labels
})
const hasWeights = (id) => runtime.musetalk_weights.items.some(item => item.id === id)
const missingWeights = computed(() => runtime.musetalk_weights.items.length > 0 && !hasWeights(runtime.musetalk_weights.selected))
const missingSelection = computed(() => !hasWeights(selectedWeights.value))
// Runs an action and reports its outcome: the message it returns, or its error.
const report = async (action) => {
  try {
    const message = await action()
    if (message) emit('notification', message, 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}
const handleReloadWeights = () => report(loadMuseTalkWeights)
const handleApplyWeights = () => report(async () => {
  const result = await applyMuseTalkWeights()
  return result.pending ? t('已儲存，控制台與舞台都斷線後套用') : t('已套用 MuseTalk 權重')
})
const newWeights = reactive({ name: '', description: '', unet: null, config: null })
const handleUploadWeights = (event) => report(async () => {
  await uploadMuseTalkWeights(newWeights)
  Object.assign(newWeights, { name: '', description: '', unet: null, config: null })
  event?.target?.reset?.()
  return t('已新增 MuseTalk 權重')
})
const weightsToDelete = ref(null)
const handleDeleteWeights = () => {
  const { id } = weightsToDelete.value
  weightsToDelete.value = null
  return report(async () => {
    await deleteMuseTalkWeights(id)
    return t('已將權重移入回收桶')
  })
}
const handleRestoreWeights = (item) => report(async () => {
  await restoreMuseTalkWeights(item.archive_name)
  return t('已復原 MuseTalk 權重')
})
const weightsToPurge = ref(null)
const handlePurgeWeights = () => {
  const { archive_name: archiveName } = weightsToPurge.value
  weightsToPurge.value = null
  return report(async () => {
    await purgeMuseTalkWeights(archiveName)
    return t('已永久刪除 MuseTalk 權重')
  })
}
const created = ref('')
const importFile = ref(null)
const importAvatarId = ref('')
const importGreenScreen = ref(true)
const importFaceDetector = ref('s3fd')
const importFileInput = ref(null)
const canStartImport = computed(() => !!importFile.value && !importing.value)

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
  await report(async () => {
    const result = await importCharacter({
      file: importFile.value,
      engine: 'musetalk',
      avatarId: importAvatarId.value.trim(),
      greenScreen: importGreenScreen.value,
      faceDetector: importFaceDetector.value
    })
    await loadRuntimeSettings()
    created.value = result.avatar_id
    importFile.value = null
    importAvatarId.value = ''
    importFaceDetector.value = 's3fd'
    if (importFileInput.value) importFileInput.value.value = ''
    return t('人物素材已建立，請到數位人設定檔選用')
  })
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
.weights-list { margin: 12px 0; padding: 0; border: 0; display: grid; gap: 8px; }
.weights-option {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 12px;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  background: var(--bg-input);
  cursor: pointer;
}
.weights-option:has(input:checked) { border-color: var(--brand); }
.weights-option em { margin-left: 8px; font-size: 12px; font-style: normal; color: var(--brand); }
.weights-delete { margin-left: auto; flex-shrink: 0; }
.weights-add { margin-top: 20px; display: grid; gap: 8px; justify-items: start; font-size: 12px; }
.weights-add label { display: grid; gap: 4px; width: 100%; }
.weights-option small { display: block; margin-top: 4px; font-size: 12px; color: var(--text-tertiary); overflow-wrap: anywhere; }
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
