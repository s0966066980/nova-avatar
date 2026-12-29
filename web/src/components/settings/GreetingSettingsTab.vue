<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="settings-section greeting-static-settings">
    <div class="settings-panel-header d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
      <div>
        <h3 class="settings-section-title mb-1">舞台歡迎詞與推薦提問</h3>
        <p class="text-muted small mb-0">設定訪客開啟舞台時的靜態歡迎文字與最多 4 題快速提問。</p>
      </div>
      <div class="d-flex align-items-center gap-2">
        <span v-if="saveFeedback" class="small text-success">{{ saveFeedback }}</span>
        <button
          type="button"
          class="btn btn-sm btn-primary"
          :disabled="!stageDirty || applyingStage"
          @click="handleSave"
        >
          {{ applyingStage ? '儲存中…' : '儲存設定' }}
        </button>
      </div>
    </div>

    <div v-if="stageError" class="alert alert-danger py-2 px-3 small mb-3" role="alert">
      {{ stageError }}
    </div>

    <div class="card border-0 shadow-sm mb-3">
      <div class="card-body">
        <div class="mb-3">
          <label class="form-label fw-semibold" for="stage-welcome-text">進場歡迎詞（最多 500 字）</label>
          <textarea
            id="stage-welcome-text"
            v-model="selectedWelcomeText"
            class="form-control"
            rows="3"
            maxlength="500"
            placeholder="例如：您好，歡迎光臨，有任何問題都可以直接問我。"
          ></textarea>
          <div v-if="stageWelcomeError" class="text-danger small mt-1">
            舞台歡迎詞最多 500 字。
          </div>
        </div>
        <div class="form-check form-switch">
          <input
            id="stage-welcome-speak"
            v-model="selectedWelcomeSpeak"
            class="form-check-input"
            type="checkbox"
          />
          <label class="form-check-label" for="stage-welcome-speak">
            訪客進場後自動語音播報歡迎詞
          </label>
        </div>
      </div>
    </div>

    <div class="card border-0 shadow-sm">
      <div class="card-body">
        <div class="d-flex align-items-center justify-content-between mb-2">
          <label class="form-label fw-semibold mb-0">訪客推薦提問（0–4 題）</label>
          <button
            id="stage-add-recommended-prompt"
            type="button"
            class="btn btn-sm btn-outline-secondary"
            :disabled="selectedRecommendedPrompts.length >= 4"
            @click="addRecommendedPrompt"
          >
            新增提問
          </button>
        </div>

        <p v-if="!selectedRecommendedPrompts.length" class="text-muted small mb-0">
          尚未設定推薦提問。
        </p>

        <div
          v-for="(_, index) in selectedRecommendedPrompts"
          :key="index"
          class="input-group input-group-sm mb-2"
        >
          <input
            v-model="selectedRecommendedPrompts[index]"
            type="text"
            class="form-control"
            maxlength="200"
            :placeholder="`推薦提問 ${index + 1}`"
            :aria-label="`推薦提問 ${index + 1}`"
          />
          <button
            type="button"
            class="btn btn-outline-danger"
            @click="removeRecommendedPrompt(index)"
          >
            移除
          </button>
        </div>
        <div v-if="stageRecommendedPromptsError" class="text-danger small mt-1">
          最多 4 題，每題不可超過 200 字。
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref } from 'vue'
import { useStageSettings } from '../../composables/settings/useStageSettings.js'

defineProps({
  active: { type: Boolean, default: false }
})

const {
  applyingStage,
  stageError,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedRecommendedPrompts,
  stageWelcomeError,
  stageRecommendedPromptsError,
  stageDirty,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  applyStageSettings
} = useStageSettings()

const saveFeedback = ref('')

async function handleSave() {
  saveFeedback.value = ''
  try {
    await applyStageSettings()
    saveFeedback.value = '已儲存'
  } catch {
    // Error is exposed through stageError.
  }
}
</script>
