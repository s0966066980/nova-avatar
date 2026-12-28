<!-- Copyright (c) 2026 HongXian0903
     SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-musetalk-weights"
    role="tabpanel"
    aria-labelledby="subTab-avatar-stage-weights"
  >
    <!-- 左欄：權重清單與切換 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-cpu"></i> MuseTalk UNet 權重管理</div>
          <div class="card-subtitle-desc">切換或管理即時嘴型推論所使用的 UNet 權重，若目前有連線將於斷線後自動套用。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="!canApplyWeights"
          @click="handleApplyWeights"
        >
          <i class="bi bi-check2" :class="{ spin: applyingWeights }"></i> 套用權重
        </button>
      </div>

      <div
        v-if="activeWeightMissing"
        class="runtime-state-banner error"
        role="alert"
        style="margin-bottom: 12px; min-height: 0; padding: 8px 12px; font-size: 12px;"
      >
        <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
        <span>目前設定的權重「{{ musetalkWeights.active }}」已不存在，請重新選擇並套用有效權重。</span>
      </div>

      <div
        v-if="weightsError"
        class="runtime-state-banner error"
        role="alert"
        style="margin-bottom: 12px; min-height: 0; padding: 8px 12px; font-size: 12px;"
      >
        <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
        <span>{{ weightsError }}</span>
      </div>

      <div v-if="musetalkWeights.items.length" class="weights-list">
        <label
          v-for="item in musetalkWeights.items"
          :key="item.id || '__default__'"
          class="option-card-btn weights-item-card"
          :class="{ selected: selectedWeightsId === item.id }"
        >
          <div class="weights-item-header">
            <div class="weights-item-radio">
              <input
                type="radio"
                name="musetalk-weights"
                :value="item.id"
                v-model="selectedWeightsId"
                :disabled="applyingWeights || uploadingWeights"
              >
              <span class="opt-title">{{ item.label || item.id || '原始權重' }}</span>
            </div>
            <div class="weights-badge-group">
              <span v-if="item.id === musetalkWeights.active" class="opt-badge">使用中</span>
              <span v-if="isPendingWeight(item.id)" class="opt-badge weights-badge-pending">待套用</span>
              <span
                class="opt-badge"
                :class="item.trt_engine_ready ? 'weights-badge-trt' : 'weights-badge-pytorch'"
              >
                {{ item.trt_engine_ready ? 'TRT 引擎已就緒' : 'PyTorch 推論' }}
              </span>
            </div>
          </div>
          <span v-if="item.description" class="opt-detail">{{ item.description }}</span>
          <div class="weights-item-footer">
            <small class="weights-item-id">{{ item.id === '' ? '預設官方權重' : `ID：${item.id}` }}</small>
            <button
              type="button"
              class="btn-secondary"
              style="padding: 3px 8px; font-size: 11px;"
              :disabled="isDeleteDisabled(item.id)"
              :aria-label="`刪除權重 ${item.label || item.id || '原始權重'}`"
              @click.stop.prevent="requestDeleteWeights(item)"
            >
              刪除
            </button>
          </div>
        </label>
      </div>
      <div v-else class="empty-state-card">
        <i class="bi bi-cpu" aria-hidden="true"></i>
        <strong>目前沒有可用的 MuseTalk 權重</strong>
        <span>請先確認後端已就緒，或從右側上傳自訂 UNet 權重。</span>
      </div>

      <details v-if="musetalkWeights.archived.length" class="weights-recycle-bin">
        <summary>權重回收桶（{{ musetalkWeights.archived.length }}）</summary>
        <div
          v-for="item in musetalkWeights.archived"
          :key="item.archive_name"
          class="weights-archived-row"
        >
          <span>{{ item.id }}</span>
          <div class="weights-archived-actions">
            <button
              type="button"
              class="btn-secondary"
              style="padding: 3px 8px; font-size: 11px;"
              @click="handleRestoreWeights(item.archive_name)"
            >
              復原
            </button>
            <button
              type="button"
              class="btn-danger"
              style="padding: 3px 8px; font-size: 11px;"
              :aria-label="`永久刪除權重 ${item.id}`"
              @click="requestPurgeWeights(item)"
            >
              永久刪除
            </button>
          </div>
        </div>
      </details>
    </section>

    <!-- 右欄：上傳自訂權重 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-cloud-arrow-up-fill"></i> 新增自訂 MuseTalk 權重</div>
          <div class="card-subtitle-desc">上傳 UNet 權重檔（unet.pth，上限 8 GiB）與模型設定檔（musetalk.json，上限 1 MiB）。</div>
        </div>
      </div>

      <form class="weights-upload-form" @submit.prevent="handleUploadWeights">
        <div class="setting-form-row">
          <div class="field-label-group">
            <label for="weights-upload-name" class="field-main-label">權重名稱</label>
            <span class="field-sub-hint">用於識別此組權重，例如 anime_v2</span>
          </div>
          <div class="field-control-area">
            <input
              id="weights-upload-name"
              type="text"
              class="std-input"
              v-model.trim="uploadName"
              placeholder="請輸入權重名稱"
              :disabled="uploadingWeights"
              required
            >
          </div>
        </div>

        <div class="setting-form-row align-start">
          <div class="field-label-group">
            <label for="weights-upload-desc" class="field-main-label">說明</label>
            <span class="field-sub-hint">選填，建議註明適用角色風格或訓練來源</span>
          </div>
          <div class="field-control-area">
            <textarea
              id="weights-upload-desc"
              class="std-textarea"
              rows="2"
              maxlength="300"
              v-model.trim="uploadDescription"
              placeholder="例如：動漫風格微調 UNet"
              :disabled="uploadingWeights"
            ></textarea>
          </div>
        </div>

        <div class="setting-form-row">
          <div class="field-label-group">
            <label for="weights-upload-unet" class="field-main-label">UNet 權重檔（unet.pth）</label>
            <span class="field-sub-hint">檔案上限 8 GiB</span>
          </div>
          <div class="field-control-area">
            <input
              ref="unetInputRef"
              id="weights-upload-unet"
              type="file"
              accept=".pth,.pt,.bin"
              :disabled="uploadingWeights"
              @change="onUnetFileChange"
            >
          </div>
        </div>

        <div class="setting-form-row">
          <div class="field-label-group">
            <label for="weights-upload-config" class="field-main-label">設定檔（musetalk.json）</label>
            <span class="field-sub-hint">檔案上限 1 MiB</span>
          </div>
          <div class="field-control-area">
            <input
              ref="configInputRef"
              id="weights-upload-config"
              type="file"
              accept=".json,application/json"
              :disabled="uploadingWeights"
              @change="onConfigFileChange"
            >
          </div>
        </div>

        <div v-if="uploadingWeights" class="runtime-state-banner" role="status" style="min-height: 0; padding: 8px 12px; font-size: 12px;">
          <i class="bi bi-arrow-repeat spin" aria-hidden="true"></i>
          <span>正在上傳權重檔案，大型檔案可能需要數分鐘，請勿關閉頁面…</span>
        </div>

        <div v-if="uploadError" class="runtime-state-banner error" role="alert" style="min-height: 0; padding: 8px 12px; font-size: 12px;">
          <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
          <span>{{ uploadError }}</span>
        </div>

        <div style="display: flex; justify-content: flex-end; margin-top: 8px;">
          <button
            type="submit"
            class="btn-apply-primary"
            :disabled="!canUploadWeights"
          >
            <i class="bi bi-upload" :class="{ spin: uploadingWeights }"></i>
            {{ uploadingWeights ? '上傳中…' : '上傳權重' }}
          </button>
        </div>
      </form>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { pendingNotification } from '../../composables/settings/settingsApi.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

defineProps({
  active: { type: Boolean, default: false }
})

const emit = defineEmits(['notification', 'request-confirm'])

const {
  musetalkWeights,
  selectedWeightsId,
  pendingWeightsId,
  pendingSettings,
  applyingWeights,
  uploadingWeights,
  weightsError,
  applyMusetalkWeights,
  uploadMusetalkWeights,
  deleteMusetalkWeights,
  restoreMusetalkWeights,
  purgeMusetalkWeights
} = useRuntimeSettings()

const uploadName = ref('')
const uploadDescription = ref('')
const unetFile = ref(null)
const configFile = ref(null)
const uploadError = ref('')
const unetInputRef = ref(null)
const configInputRef = ref(null)

const activeWeightMissing = computed(() => (
  musetalkWeights.items.length > 0 &&
  !musetalkWeights.items.some((item) => item.id === musetalkWeights.active)
))

const canApplyWeights = computed(() => (
  !applyingWeights.value &&
  !uploadingWeights.value &&
  musetalkWeights.items.some((item) => item.id === selectedWeightsId.value) &&
  selectedWeightsId.value !== musetalkWeights.active
))

const canUploadWeights = computed(() => (
  !uploadingWeights.value &&
  Boolean(uploadName.value.trim()) &&
  Boolean(unetFile.value) &&
  Boolean(configFile.value)
))

const isPendingWeight = (id) => (
  Boolean(pendingSettings?.items?.includes('MuseTalk 權重') && pendingWeightsId.value === id)
)

const isDeleteDisabled = (id) => (
  id === '' ||
  id === musetalkWeights.active ||
  isPendingWeight(id) ||
  applyingWeights.value ||
  uploadingWeights.value
)

const onUnetFileChange = (event) => {
  unetFile.value = event.target?.files?.[0] || null
}

const onConfigFileChange = (event) => {
  configFile.value = event.target?.files?.[0] || null
}

const handleApplyWeights = async () => {
  try {
    const result = await applyMusetalkWeights(selectedWeightsId.value)
    if (result?.pending) {
      emit('notification', pendingNotification('權重變更已排程', result))
      return
    }
    emit('notification', {
      type: 'success',
      title: 'MuseTalk 權重已切換',
      message: selectedWeightsId.value || '預設官方權重'
    })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法切換權重', message: error.message })
  }
}

const handleUploadWeights = async () => {
  if (!canUploadWeights.value) return
  uploadError.value = ''
  try {
    await uploadMusetalkWeights({
      name: uploadName.value.trim(),
      description: uploadDescription.value.trim(),
      config: configFile.value,
      unet: unetFile.value
    })
    emit('notification', { type: 'success', title: '權重上傳完成', message: uploadName.value.trim() })
    uploadName.value = ''
    uploadDescription.value = ''
    unetFile.value = null
    configFile.value = null
    if (unetInputRef.value) unetInputRef.value.value = ''
    if (configInputRef.value) configInputRef.value.value = ''
  } catch (error) {
    uploadError.value = error.message
    emit('notification', { type: 'error', title: '上傳權重失敗', message: error.message })
  }
}

const requestDeleteWeights = (item) => {
  if (isDeleteDisabled(item.id)) return
  emit('request-confirm', {
    kind: 'delete-weights',
    title: '確定刪除 MuseTalk 權重？',
    message: `「${item.label || item.id}」會移至權重回收桶，可於下方復原。`,
    onConfirm: async () => {
      try {
        await deleteMusetalkWeights(item.id)
        emit('notification', { type: 'success', title: '已移至權重回收桶', message: item.label || item.id })
      } catch (error) {
        emit('notification', { type: 'error', title: '刪除權重失敗', message: error.message })
      }
    }
  })
}

const handleRestoreWeights = async (archiveName) => {
  try {
    await restoreMusetalkWeights(archiveName)
    emit('notification', { type: 'success', title: '已復原權重', message: archiveName })
  } catch (error) {
    emit('notification', { type: 'error', title: '復原權重失敗', message: error.message })
  }
}

const requestPurgeWeights = (item) => {
  emit('request-confirm', {
    kind: 'purge-weights',
    title: '確定永久刪除權重？',
    message: `將徹底移除「${item.id}」的權重備份與對應 TensorRT 引擎快取且無法復原。`,
    onConfirm: async () => {
      try {
        await purgeMusetalkWeights(item.archive_name)
        emit('notification', { type: 'success', title: '已永久刪除權重', message: item.id })
      } catch (error) {
        emit('notification', { type: 'error', title: '永久刪除權重失敗', message: error.message })
      }
    }
  })
}
</script>
