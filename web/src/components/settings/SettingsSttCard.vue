<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <!-- 語音辨識：引擎與模型都依伺服器的引擎清單呈現 -->
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-translate"></i> 語音辨識</div>
        <div class="card-subtitle-desc">把訪客說的話轉成文字。數位人的聲音在各數位人設定檔的「聲音」設定。</div>
      </div>
      <button
        type="button"
        class="btn-apply-primary btn-apply-compact"
        :disabled="applyingStt"
        @click="emit('apply')"
      >
        <i class="bi bi-check2" :class="{ spin: applyingStt }"></i> 套用語音辨識
      </button>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="stt-engine" class="field-main-label">辨識引擎</label>
        <span v-if="selectedSttEngine?.description" class="field-sub-hint">{{ selectedSttEngine.description }}</span>
      </div>
      <div class="field-control-area">
        <select id="stt-engine" class="std-select" v-model="sttDraft.type">
          <option
            v-for="engine in sttEngineOptions"
            :key="engine.id"
            :value="engine.id"
            :disabled="engine.available === false && engine.id !== sttDraft.type"
          >
            {{ engine.label || engine.id }}{{ engine.available === false ? '（未安裝）' : '' }}
          </option>
        </select>
      </div>
    </div>

    <div class="setting-form-row" v-if="sttModelOptions.length">
      <div class="field-label-group">
        <label for="stt-model-size" class="field-main-label">辨識模型</label>
      </div>
      <div class="field-control-area">
        <select id="stt-model-size" class="std-select" v-model="sttDraft.model_size">
          <option v-for="model in sttModelOptions" :key="model" :value="model">{{ model }}</option>
        </select>
      </div>
    </div>

    <!-- 預熱進度條 -->
    <div
      v-if="applyingStt"
      class="stt-prewarm-progress"
      role="status"
      aria-live="polite"
    >
      <div
        class="progress-track"
        role="progressbar"
        :aria-label="t('settings.speech.prewarmProgressLabel')"
        :aria-valuetext="t('settings.speech.prewarming')"
      >
        <div class="progress-fill progress-fill-indeterminate"></div>
      </div>
      <p class="stt-prewarm-hint">{{ t('settings.speech.prewarmProgressHint') }}</p>
    </div>
  </section>
</template>

<script setup>
// The apply action stays with the settings panel, which owns the save flow.
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

const emit = defineEmits(['apply'])
const { t } = useI18n()
const {
  sttDraft,
  sttEngineOptions,
  selectedSttEngine,
  sttModelOptions,
  applyingStt
} = useRuntimeSettings()
</script>

<style scoped>
.stt-prewarm-progress {
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-subtle);
}

.stt-prewarm-hint {
  font-size: 12px;
  color: var(--text-tertiary);
  margin-top: 4px;
}

.progress-track {
  height: 4px;
  width: 100%;
  background: var(--bg-surface);
  border-radius: 2px;
  overflow: hidden;
  position: relative;
}

.progress-fill-indeterminate {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 40%;
  background: linear-gradient(90deg, var(--brand), var(--brand-light));
  border-radius: 2px;
  animation: indeterminate 1.5s infinite ease-in-out;
}

@keyframes indeterminate {
  0% { left: -40%; }
  50% { left: 40%; width: 50%; }
  100% { left: 100%; width: 20%; }
}

@media (prefers-reduced-motion: reduce) {
  .progress-fill-indeterminate {
    animation: none;
    left: 0;
    width: 100%;
  }
}
</style>
