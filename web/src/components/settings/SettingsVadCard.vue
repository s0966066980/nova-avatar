<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <!-- 左欄：Silero VAD 免持收音 -->
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-soundwave"></i> {{ t('Silero VAD 語音端點偵測') }}</div>
        <div class="card-subtitle-desc">{{ t('自動判斷發話開始與停頓；播放期間暫停收音，可點選插話。') }}</div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">{{ t('啟用免持自動收音') }}</span>
        <span class="field-sub-hint">{{ t('開口即錄，停頓超過閥值自動送出') }}</span>
      </div>
      <div class="field-control-area">
        <label class="std-switch">
          <input type="checkbox" v-model="vadDraft.enabled">
          <span class="std-slider-track"></span>
        </label>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">{{ t('發話判定門檻 (Threshold)') }}</span>
        <span class="field-sub-hint">{{ t('閥值愈高抗噪愈佳，建議 0.45–0.55') }}</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <input
            type="range"
            class="std-range"
            min="0.1"
            max="0.9"
            step="0.05"
            v-model.number="vadDraft.threshold"
          >
          <span class="std-val-pill">{{ vadDraft.threshold }}</span>
        </div>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">{{ t('最小靜音判定時間 (ms)') }}</span>
        <span class="field-sub-hint">{{ t('停頓超過此毫秒數即視為發話完畢；以 32 ms 為一格，192 ms＝6 格') }}</span>
      </div>
      <div class="field-control-area">
        <div class="std-slider-combo">
          <!-- Silero VAD counts silence in 32 ms frames, so the steps are whole frames. -->
          <input
            type="range"
            class="std-range"
            min="128"
            max="1504"
            step="32"
            v-model.number="vadDraft.min_silence_ms"
          >
          <span class="std-val-pill">{{ vadDraft.min_silence_ms }}ms</span>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
// The page footer saves this card.
import { t } from '../../composables/useI18n.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

const { vadDraft } = useRuntimeSettings()
</script>
