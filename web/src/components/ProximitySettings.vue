<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section class="setting-card proximity-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-person-bounding-box" aria-hidden="true"></i> 人物靠近自動打招呼（YOLO）</div>
        <div class="card-subtitle-desc">偵測訪客進入指定距離並停留後，主動於舞台播放歡迎詞（不中斷進行中的對話）。</div>
      </div>
      <span class="proximity-badge" :class="statusKind" role="status" aria-atomic="true">
        {{ statusText }}
      </span>
    </div>

    <p v-if="statusError" class="proximity-alert" role="alert">{{ statusError }}</p>
    <p v-if="loadError" class="proximity-alert" role="alert">{{ loadError }}</p>

    <div class="setting-form-row">
      <div class="field-label-group">
        <span class="field-main-label">啟用人物靠近偵測</span>
        <span class="field-sub-hint">需先於主機安裝隔離 `.venv-yolo` 環境並放置模型權重。</span>
      </div>
      <div class="field-control-area">
        <label class="std-switch">
          <input v-model="draft.enabled" type="checkbox" :disabled="saving" aria-label="啟用人物靠近偵測">
          <span class="std-slider-track"></span>
        </label>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label class="field-main-label" for="proximity-trigger-distance">觸發距離（公尺）</label>
        <span class="field-sub-hint">最近人物中位數距離小於等於此值時觸發（預設 0.5m）。</span>
      </div>
      <div class="field-control-area">
        <input
          id="proximity-trigger-distance"
          v-model.number="draft.trigger_distance_m"
          type="number"
          min="0.2"
          max="5"
          step="0.1"
          class="std-input"
          :disabled="saving"
        >
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label class="field-main-label" for="proximity-cooldown">冷卻秒數</label>
        <span class="field-sub-hint">兩次自動打招呼之間的最短間隔（預設 30 秒）。</span>
      </div>
      <div class="field-control-area">
        <input
          id="proximity-cooldown"
          v-model.number="draft.cooldown_seconds"
          type="number"
          min="5"
          max="600"
          step="1"
          class="std-input"
          :disabled="saving"
        >
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label class="field-main-label" for="proximity-camera">攝影機來源</label>
        <span class="field-sub-hint">USB 鏡頭編號（例如 0）或裝置／串流路徑。</span>
      </div>
      <div class="field-control-area">
        <input
          id="proximity-camera"
          v-model.trim="draft.camera_source"
          type="text"
          maxlength="256"
          class="std-input"
          :disabled="saving"
        >
      </div>
    </div>

    <div class="proximity-actions">
      <button type="button" class="btn-primary-action" :disabled="saving || !dirty" @click="save">
        {{ saving ? '儲存中…' : '儲存靠近偵測設定' }}
      </button>
    </div>
    <p v-if="saveNotice" class="proximity-notice" role="status" aria-atomic="true">{{ saveNotice }}</p>
    <p v-if="saveError" class="proximity-alert" role="alert">{{ saveError }}</p>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'

const props = defineProps({
  active: { type: Boolean, default: false }
})

const loading = ref(false)
const saving = ref(false)
const loadError = ref('')
const saveError = ref('')
const saveNotice = ref('')

const saved = reactive({
  enabled: false,
  trigger_distance_m: 0.5,
  cooldown_seconds: 30,
  camera_source: '0'
})

const draft = reactive({
  enabled: false,
  trigger_distance_m: 0.5,
  cooldown_seconds: 30,
  camera_source: '0'
})

const runtimeStatus = reactive({
  available: false,
  running: false,
  state: 'disabled',
  error: '',
  nearest_distance_m: null,
  person_count: 0
})

const dirty = computed(() =>
  draft.enabled !== saved.enabled ||
  Number(draft.trigger_distance_m) !== Number(saved.trigger_distance_m) ||
  Number(draft.cooldown_seconds) !== Number(saved.cooldown_seconds) ||
  String(draft.camera_source || '').trim() !== String(saved.camera_source || '').trim()
)

const statusKind = computed(() => {
  if (!saved.enabled) return 'idle'
  if (runtimeStatus.state === 'error' || runtimeStatus.state === 'unavailable') return 'warn'
  if (runtimeStatus.running) return 'ready'
  return 'idle'
})

const statusText = computed(() => {
  if (!saved.enabled) return '未啟用'
  if (runtimeStatus.state === 'unavailable') return '環境未安裝'
  if (runtimeStatus.state === 'error') return '感測異常'
  if (runtimeStatus.running && runtimeStatus.nearest_distance_m !== null) {
    return `偵測中（最近 ${Number(runtimeStatus.nearest_distance_m).toFixed(2)}m）`
  }
  return runtimeStatus.running ? '偵測中' : '啟動中'
})

const statusError = computed(() => (saved.enabled ? runtimeStatus.error : ''))

function applySnapshot(data) {
  if (!data) return
  saved.enabled = Boolean(data.enabled)
  saved.trigger_distance_m = Number(data.trigger_distance_m ?? 0.5)
  saved.cooldown_seconds = Number(data.cooldown_seconds ?? 30)
  saved.camera_source = String(data.camera_source || '0')

  draft.enabled = saved.enabled
  draft.trigger_distance_m = saved.trigger_distance_m
  draft.cooldown_seconds = saved.cooldown_seconds
  draft.camera_source = saved.camera_source

  const st = data.status || {}
  runtimeStatus.available = Boolean(st.available)
  runtimeStatus.running = Boolean(st.running)
  runtimeStatus.state = String(st.state || 'disabled')
  runtimeStatus.error = String(st.error || '')
  runtimeStatus.nearest_distance_m = st.nearest_distance_m ?? null
  runtimeStatus.person_count = Number(st.person_count || 0)
}

async function fetchStatus() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await fetch('/api/proximity')
    const json = await res.json()
    if (!res.ok || json.code !== 0) {
      throw new Error(json.msg || '無法讀取人物靠近設定')
    }
    applySnapshot(json.data)
  } catch (err) {
    loadError.value = err?.message || '無法讀取人物靠近設定'
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  saveError.value = ''
  saveNotice.value = ''
  try {
    const res = await fetch('/api/proximity', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enabled: Boolean(draft.enabled),
        trigger_distance_m: Number(draft.trigger_distance_m),
        cooldown_seconds: Number(draft.cooldown_seconds),
        camera_source: String(draft.camera_source || '0').trim() || '0'
      })
    })
    const json = await res.json()
    if (!res.ok || json.code !== 0) {
      throw new Error(json.msg || '儲存人物靠近設定失敗')
    }
    applySnapshot(json.data)
    saveNotice.value = '已儲存人物靠近偵測設定'
  } catch (err) {
    saveError.value = err?.message || '儲存人物靠近設定失敗'
  } finally {
    saving.value = false
  }
}

watch(() => props.active, (active) => {
  if (active) fetchStatus()
})

onMounted(() => {
  if (props.active) fetchStatus()
})
</script>

<style scoped>
.proximity-card { grid-column: 1 / -1; }
.proximity-badge {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid rgba(148, 163, 184, 0.35);
}
.proximity-badge.ready { border-color: rgba(34, 197, 94, 0.5); color: #4ade80; }
.proximity-badge.warn { border-color: rgba(245, 158, 11, 0.6); color: #fbbf24; }
.proximity-alert { color: #f87171; font-size: 13px; margin: 8px 0; }
.proximity-notice { color: #4ade80; font-size: 13px; margin: 8px 0 0; }
.proximity-actions { display: flex; justify-content: flex-end; margin-top: 12px; }
</style>
