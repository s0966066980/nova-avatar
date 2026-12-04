<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <section class="setting-card">
    <div class="card-title-row"><div><h2 class="card-title-text">訪客互動</h2><p class="card-subtitle-desc">管理訪客何時開始說話、何時送出，以及上一場對話何時清除。</p></div><button type="button" class="btn-apply-primary" :disabled="applyingVisitor || visitorResetError" @click="emit('apply')">套用訪客清場時間</button></div>
    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="visitor-idle-reset-seconds" class="field-main-label">訪客對話重置時間</label>
        <span class="field-sub-hint">完整重置清除本場記憶、附件與草稿並返回主角色；舞台空場後再等招呼間隔。</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <input
            id="visitor-idle-reset-seconds"
            type="number"
            class="std-range"
            min="3"
            max="300"
            step="1"
            v-model.number="selectedVisitorResetSeconds"
            :aria-invalid="visitorResetError"
          >
          <span class="std-val-pill">{{ selectedVisitorResetSeconds }} 秒</span>
        </div>
      </div>
    </div>

    <label class="field-main-label" for="clear-display-seconds">只清畫面時間（秒，保留記憶與附件）</label>
    <input id="clear-display-seconds" type="number" min="1" :max="selectedVisitorResetSeconds" v-model.number="selectedClearDisplaySeconds" class="std-input">
    <p v-if="visitorError" role="alert">{{ visitorError }}</p>
    <p>控制台與舞台各自依上述時間清畫面、清空對話並返回主數位人，停止、返回與收音操作不影響另一邊；閒置招呼只在舞台播放。</p>
  </section>
</template>

<script setup>
// The apply action stays with the settings panel, which owns the save flow.
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

const emit = defineEmits(['apply'])
const {
  selectedVisitorResetSeconds,
  selectedClearDisplaySeconds,
  visitorResetError,
  visitorError,
  applyingVisitor
} = useRuntimeSettings()
</script>
