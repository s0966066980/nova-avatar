<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="training setting-card">
    <header class="rowline">
      <div class="filters" role="group" aria-label="角色訓練功能">
        <button v-for="name in pages" :key="name" type="button" :aria-pressed="page === name"
          @click="changePage(name)">{{ name }}</button>
      </div>
      <small v-if="snapshot.maintenance">舞台維護中</small>
      <small v-if="gpu.total">GPU {{ gpu.usage }}% · {{ gpu.used }} / {{ gpu.total }} MiB · {{ gpu.temperature }}°C</small>
      <small v-if="snapshot.free">磁碟可用 {{ (snapshot.free / 1024 ** 3).toFixed(1) }} GiB</small>
    </header>
    <p v-if="snapshot.restore_error" role="alert">{{ snapshot.restore_error }}</p>
    <p v-if="error || pollingError" role="alert">{{ error || pollingError }}</p>
    <p v-if="notification" role="status">{{ notification }}</p>
    <TrainingForm v-show="page === '建立訓練'" :key="formKey" :initial="initial" :avatars="snapshot.avatars" :busy="busy" @submit="submit" />
    <div v-if="page === '角色版本'" class="versions">
      <button type="button" @click="emit('profiles')">前往數位人設定</button>
      <label>匯入角色 ZIP<input type="file" accept=".zip" :disabled="busy" @change="importZip"></label>
      <div v-for="a in versions" :key="a.id" class="rowline">
        <strong>{{ a.label || a.id }}</strong>
        <a :href="'/api/training-export/' + encodeURIComponent(a.id)" :download="a.id + '.zip'">匯出角色</a>
      </div>
      <p v-if="!versions.length">尚無 FeatherTalk 角色。</p>
      <small>匯入或完成訓練後，可在數位人設定檔中試講及套用。</small>
    </div>
    <template v-else-if="page !== '建立訓練'">
      <p v-if="!rows.length">目前沒有符合的訓練紀錄。</p>
      <div v-else class="browse">
        <div class="jobs">
          <button v-for="j in rows" :key="j.id" :aria-pressed="current?.id === j.id" @click="selected = j.id">
            <strong>{{ j.options.name }}</strong>
            <span>{{ states[j.status] }} · {{ j.options.avatar_id }}</span>
            <small>{{ new Date(j.created * 1000).toLocaleString('zh-TW') }}</small>
          </button>
        </div>
        <TrainingJob v-if="current" :key="current.id" :job="current" :label="states[current.status]"
          :compare="page === '品質比較'" :busy="busy" @action="act" @edit="edit" />
      </div>
    </template>
  </section>
</template>

<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { runtime } from '../../settings/shared.js'
import TrainingForm from './TrainingForm.vue'
import TrainingJob from './TrainingJob.vue'

const emit = defineEmits(['profiles'])
const props = defineProps({ active: Boolean })
const pages = ['建立訓練', '訓練佇列', '訓練紀錄', '角色版本', '品質比較']
const states = {
  queued: '等待中', running: '執行中', paused: '已暫停', cancelled: '已取消',
  failed: '失敗', review: '等待確認', completed: '已完成', interrupted: '已中斷'
}
const page = ref(pages[0])
const snapshot = ref({ avatars: [], jobs: [] })
const gpu = computed(() => snapshot.value.gpu || {})
const versions = computed(() => snapshot.value.avatars.filter(a => a.type === 'feathertalk'))
const rows = computed(() => {
  const jobs = snapshot.value.jobs
  if (page.value === '訓練佇列') return jobs.filter(j => !['completed', 'cancelled'].includes(j.status))
  if (page.value === '品質比較') return jobs.filter(j => j.files.includes('feather.mp4')).reverse()
  return [...jobs].reverse()
})
const selected = ref('')
const current = computed(() => rows.value.find(j => j.id === selected.value) || rows.value[0])
const formKey = ref(0)
const initial = ref(null)
const revising = ref('')
const busy = ref(false)
const error = ref('')
const notification = ref('')
const pollingError = ref('')

function changePage(name) {
  page.value = name
  notification.value = ''
  error.value = ''
}

async function request(url, payload) {
  let options
  if (payload instanceof FormData) options = { method: 'POST', body: payload }
  else if (payload) options = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }
  const response = await fetch(url, options)
  const data = await response.json()
  if (!response.ok) throw Error(data.msg || '訓練服務暫時無法使用。')
  return data
}

let timer
let requestId = 0
let closed = false
function stopPolling() {
  clearTimeout(timer)
  requestId++
}
async function refresh() {
  if (closed) return
  stopPolling()
  const id = requestId
  try {
    const data = await request('/api/training')
    if (requestId !== id) return
    snapshot.value = data
    // Share catalog changes with the profile editor without reloading unsaved settings.
    if (runtime.characters.length !== data.avatars.length ||
        data.avatars.some((a, i) => runtime.characters[i].id !== a.id)) {
      runtime.characters = data.avatars
    }
    pollingError.value = ''
  } catch (e) {
    if (requestId === id) pollingError.value = e.message
  } finally {
    if (requestId === id && props.active) timer = setTimeout(refresh, 3000)
  }
}
watch(() => props.active, active => active ? refresh() : stopPolling(), { immediate: true })
onUnmounted(() => {
  closed = true
  stopPolling()
})

async function run(task) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notification.value = ''
  try {
    await task()
    await refresh()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

function submit(options, audio, video) {
  return run(async () => {
    let payload = options
    let url = '/api/training'
    if (audio || video) {
      payload = new FormData()
      payload.append('options', JSON.stringify(options))
      if (audio) payload.append('file', audio)
      if (video) payload.append('source', video)
    } else if (revising.value) {
      url += '/' + encodeURIComponent(revising.value)
      payload = { action: 'revise', options }
    }
    const result = await request(url, payload)
    revising.value = ''
    selected.value = result.id
    page.value = '訓練佇列'
    notification.value = '已加入訓練佇列。'
  })
}

function act(id, payload) {
  if (!id) {
    error.value = payload
    return
  }
  return run(async () => {
    const result = await request('/api/training/' + encodeURIComponent(id), payload)
    if (payload.action === 'extend') {
      selected.value = result.id
      page.value = '訓練佇列'
    }
    notification.value = payload.action === 'cleanup' ? '已移至回收區。' : '已更新任務。'
  })
}

function edit(job, script = job.options.script) {
  revising.value = job.id
  initial.value = { ...job.options, script }
  formKey.value++
  changePage('建立訓練')
}

function importZip(event) {
  const file = event.target.files[0]
  if (!file) return
  const payload = new FormData()
  payload.append('file', file)
  event.target.value = ''
  return run(async () => {
    await request('/api/training-import', payload)
    notification.value = '角色已匯入。'
  })
}
</script>

<style>
.training.setting-card {
  grid-column: 1 / -1;
  display: block;
  min-width: 0;
  color: var(--text);
  font-size: 14px;
  overflow-wrap: anywhere;
}
.training .rowline, .training .filters { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.training .rowline { justify-content: space-between; }
.training header { border-bottom: 1px solid var(--border); padding-bottom: 14px; margin-bottom: 20px; }
.training .filters { gap: 4px; }
.training button, .training a {
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  background: var(--bg-surface); color: var(--text); min-height: 36px;
  font: inherit; font-weight: 600; padding: 7px 12px; cursor: pointer; text-decoration: none;
}
.training :is(button, a):hover { border-color: var(--brand); }
.training button:disabled { cursor: wait; opacity: .6; }
.training .filters button { border-color: transparent; color: var(--text-2); }
.training button[aria-pressed="true"] { color: var(--brand); background: var(--bg-sunken); border-color: var(--brand); }
.training button.primary { background: var(--brand); color: white; border-color: transparent; }
.training > form { display: grid; gap: 20px 28px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
.training fieldset { padding: 0; border: none; min-width: 0; margin: 0; }
.training fieldset:nth-child(2) { grid-column: 2; grid-row: 1 / 3; }
.training h3, .training legend { font-weight: 700; font-size: 16px; margin: 0 0 12px; }
.training .fields, .training .pair { display: grid; gap: 12px; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: end; }
.training .pair { align-items: start; }
.training label { display: grid; gap: 6px; min-width: 0; color: var(--text-2); font-size: 13px; }
.training label.check { display: flex; align-items: center; padding: 8px 0; }
.training input:not([type="checkbox"]), .training select, .training textarea {
  width: 100%; min-width: 0; min-height: 36px; padding: 7px 10px; font: inherit;
  border: 1px solid var(--border); background: var(--bg-input); color: var(--text); border-radius: var(--radius-sm);
}
.training .wide, .training > form > :is(p,div) { grid-column: 1 / -1; }
.training .browse { display: grid; grid-template-columns: minmax(170px, 24%) minmax(0,1fr); gap: 24px; }
.training .jobs, .training .jobs button, .training .versions { display: grid; gap: 8px; align-content: start; text-align: left; }
.training .jobs button { gap: 3px; overflow-wrap: anywhere; }
.training .actions { justify-content: start; }
.training .actions, .training details, .training figure, .training audio, .training .versions > * { margin: 14px 0; }
.training article { min-width: 0; }
.training summary { cursor: pointer; }
.training .script { white-space: pre-wrap; }
.training small { color: var(--text-2); font-size: 12px; }
.training [role="alert"] { color: var(--danger); }
.training [role="status"] { color: var(--brand); }
.training progress, .training audio, .training video { width: 100%; max-height: 38vh; accent-color: var(--brand); }
.training video { background: #111; margin-top: 8px; }
.training svg { width: 100%; max-height: 100px; color: var(--brand); background: var(--bg-sunken); }
@media (max-width: 1100px) {
  .training > form, .training .browse { grid-template-columns: minmax(0, 1fr); }
  .training fieldset:nth-child(2) { grid-column: auto; grid-row: auto; }
}
@media (max-width: 600px) {
  .training .fields { grid-template-columns: minmax(0, 1fr); }
}
</style>
