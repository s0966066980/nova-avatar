<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-greeting"
    role="tabpanel"
    aria-labelledby="railTab-greeting"
  >
    <section class="setting-card" style="grid-column: 1 / -1;">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-chat-square-quote-fill" style="color: var(--brand-light);"></i> 舞台歡迎詞與訪客推薦提問</div>
          <div class="card-subtitle-desc">設定獨立舞台進場歡迎語、自動語音歡迎與訪客一鍵點選的推薦提問。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingStage"
          @click="handleApplyStageWelcome"
        >
          <i class="bi bi-check2" :class="{ spin: applyingStage }"></i> 套用歡迎詞與提問
        </button>
      </div>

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
    </section>

    <ProximitySettings :active="active" />
  </div>
</template>

<script setup>
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import ProximitySettings from '../ProximitySettings.vue'

defineProps({
  active: { type: Boolean, default: false }
})

const emit = defineEmits(['notification'])

const {
  applyingStage,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedRecommendedPrompts,
  stageWelcomeError,
  stageRecommendedPromptsError,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  applyStageSettings
} = useRuntimeSettings()

const handleApplyStageWelcome = async () => {
  try {
    await applyStageSettings()
    emit('notification', { type: 'success', title: '舞台歡迎詞與提問已套用', message: '已同步至數位人舞台' })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法儲存歡迎詞與提問', message: error.message })
  }
}
</script>
