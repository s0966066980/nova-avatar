<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section class="proximity-preview-panel" aria-label="人物靠近偵測即時示意圖">
    <div class="preview-header">
      <div class="preview-title-group">
        <i class="bi bi-camera-video-fill" aria-hidden="true"></i>
        <span>人物偵測與距離即時示意圖（YOLO）</span>
        <span class="preview-badge" :class="badgeClass">{{ statusLabel }}</span>
      </div>
      <div class="preview-actions">
        <button type="button" class="sample-btn" @click="emit('open-settings')">
          <i class="bi bi-sliders"></i> 前往迎賓與靠近偵測設定
        </button>
        <button type="button" class="btn-icon-close" aria-label="關閉偵測畫面" @click="emit('close')">
          <i class="bi bi-x-lg"></i>
        </button>
      </div>
    </div>

    <div class="preview-metrics">
      <span>偵測人數：<strong>{{ personCount }}</strong></span>
      <span>最近距離：<strong>{{ nearestText }}</strong></span>
      <span>觸發門檻：<strong>{{ triggerDistanceText }}</strong></span>
    </div>

    <div v-if="running && previewUrl" class="preview-frame-box">
      <img
        :src="previewUrl"
        alt="YOLO 人物偵測與距離標註畫面"
        class="preview-frame-img"
        @error="imageMissing = true"
        @load="imageMissing = false"
      >
      <p v-if="imageMissing" class="preview-hint">正在等待 YOLO Worker 輸出第一張偵測畫面…</p>
    </div>
    <div v-else class="preview-empty">
      <p class="preview-hint">
        {{ emptyReason }}
      </p>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'

const emit = defineEmits(['close', 'open-settings'])

const enabled = ref(false)
const running = ref(false)
const stateText = ref('disabled')
const errorText = ref('')
const personCount = ref(0)
const nearestDistanceM = ref(null)
const triggerDistanceM = ref(0.5)
const previewUrl = ref('')
const imageMissing = ref(false)
let pollTimer = null
let polling = false

const badgeClass = computed(() => {
  if (!enabled.value) return 'idle'
  if (stateText.value === 'error' || stateText.value === 'unavailable') return 'warn'
  if (running.value) return 'ready'
  return 'idle'
})

const statusLabel = computed(() => {
  if (!enabled.value) return '未啟用'
  if (stateText.value === 'unavailable') return '環境未安裝'
  if (stateText.value === 'error') return '感測異常'
  if (running.value) return '偵測中'
  return '啟動中'
})

const nearestText = computed(() => (
  nearestDistanceM.value === null ? '—' : `${Number(nearestDistanceM.value).toFixed(2)} m`
))

const triggerDistanceText = computed(() => `${Number(triggerDistanceM.value).toFixed(2)} m`)

const emptyReason = computed(() => {
  if (!enabled.value) {
    return '尚未啟用「人物靠近自動打招呼（YOLO）」。請點擊右上方按鈕前往設定開啟。'
  }
  if (errorText.value) return errorText.value
  return '偵測服務啟動中，請稍候…'
})

async function pollProximity() {
  if (polling) return
  polling = true
  try {
    const res = await fetch('/api/proximity')
    const json = await res.json()
    if (!res.ok || json.code !== 0 || !json.data) return
    const data = json.data
    const st = data.status || {}
    enabled.value = Boolean(data.enabled)
    triggerDistanceM.value = Number(data.trigger_distance_m ?? 0.5)
    running.value = Boolean(st.running)
    stateText.value = String(st.state || 'disabled')
    errorText.value = String(st.error || '')
    personCount.value = Number(st.person_count || 0)
    nearestDistanceM.value = st.nearest_distance_m ?? null
    if (running.value) {
      previewUrl.value = `/api/proximity/preview.jpg?t=${Date.now()}`
    } else {
      previewUrl.value = ''
    }
  } catch {
    // keep polling quietly while panel is open
  } finally {
    polling = false
  }
}

onMounted(() => {
  pollProximity()
  pollTimer = setInterval(pollProximity, 200)
})

onUnmounted(() => {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
})
</script>

<style scoped>
.proximity-preview-panel {
  margin: 10px 14px 4px;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--border-subtle, rgba(148, 163, 184, 0.25));
  background: rgba(15, 23, 42, 0.55);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.preview-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
}
.preview-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.preview-badge {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid rgba(148, 163, 184, 0.35);
}
.preview-badge.ready { border-color: rgba(34, 197, 94, 0.55); color: #4ade80; }
.preview-badge.warn { border-color: rgba(245, 158, 11, 0.6); color: #fbbf24; }
.preview-metrics {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--text-secondary);
}
.preview-frame-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.preview-frame-img {
  max-width: 100%;
  max-height: 300px;
  border-radius: 8px;
  object-fit: contain;
  border: 1px solid rgba(148, 163, 184, 0.25);
}
@media (max-height: 820px) {
  .proximity-preview-panel {
    max-height: 44vh;
    overflow-y: auto;
  }
}
.preview-empty {
  padding: 16px 8px;
  text-align: center;
}
.preview-hint {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-tertiary);
}
.btn-icon-close {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 4px 6px;
}
</style>
