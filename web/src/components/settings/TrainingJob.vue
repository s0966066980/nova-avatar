<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <article>
    <h3>{{ job.avatar || job.options.name }} · {{ label }}</h3>
    <p>
      {{ job.options.architecture }} · {{ job.options.seconds }} 秒 · 批次 {{ job.options.batch_size }}
      <span v-if="job.bytes"> · {{ (job.bytes / 1024 ** 2).toFixed(1) }} MiB</span>
    </p>
    <small v-if="job.options.start_at && job.status === 'queued'">排定於 {{ new Date(job.options.start_at * 1000).toLocaleString('zh-TW') }}</small>
    <p v-if="job.error" role="alert">{{ job.error }}</p>
    <p v-for="(change, i) in job.adjustments" :key="i">{{ change }}</p>
    <template v-if="!compare">
      <div class="rowline">
        <strong>{{ job.status === 'review' ? '下一步 · ' : '' }}{{ steps[job.stage] }}</strong>
        <span>{{ job.epoch || 0 }} / {{ job.options.epochs }} 輪</span>
      </div>
      <progress aria-label="訓練輪次" :value="job.epoch || 0" :max="job.options.epochs" />
      <small v-if="job.status === 'running' && job.started">
        此階段已耗時 {{ duration(elapsed) }}
        <template v-if="job.stage === 'train' && job.epoch">
          · 預估剩餘 {{ duration(elapsed * (job.options.epochs / job.epoch - 1)) }}
        </template>
      </small>
      <figure v-if="graph">
        <figcaption>訓練損失 · {{ job.history.at(-1)[1] }}</figcaption>
        <svg viewBox="0 0 480 90" role="img" aria-label="訓練損失曲線">
          <polyline :points="graph" stroke="currentColor" stroke-width="2" fill="none"/>
        </svg>
      </figure>
      <div class="rowline actions">
        <template v-if="job.command">{{ job.command === 'pause' ? '正在準備暫停…' : '正在取消…' }}</template>
        <template v-else>
          <button v-if="active" :disabled="busy" @click="action('pause')">暫停</button>
          <button v-else-if="job.status !== 'completed'" :disabled="busy" class="primary" @click="action('resume')">
            {{ job.status === 'review' ? '確認並繼續' : '繼續' }}
          </button>
          <button v-if="!['completed', 'cancelled'].includes(job.status)" :disabled="busy" @click="action('cancel')">取消任務</button>
          <button :disabled="busy" @click="emit('edit', job)">修改後重新建立</button>
          <button v-if="!active && job.files.includes('train.mp4')" :disabled="busy" @click="action('cleanup')">清理前處理快取</button>
        </template>
      </div>
      <form v-if="job.status === 'completed'" class="rowline" @submit.prevent="action('extend', epochs)">
        <label>續訓總輪數<input type="number" required v-model.number="epochs" :min="job.options.epochs + 1" max="5000"></label>
        <button :disabled="busy">追加訓練</button>
      </form>
      <details v-if="job.files.includes('script.txt')" @toggle="readScript">
        <summary>查看講稿</summary>
        <p class="script">{{ script }}</p>
        <button v-if="script && job.options.tts !== 'upload'" @click="emit('edit', job, script)">編輯講稿後重新建立</button>
      </details>
      <audio v-if="job.files.includes('audio.wav')" :src="base + 'audio.wav'" controls preload="none" />
      <label v-if="clips.length">影片預覽
        <select v-model="clip"><option v-for="file in clips" :key="file" :value="file">{{ clipName(file) }}</option></select>
      </label>
      <video v-if="clip" :src="base + clip" controls :loop="clip === 'idle.mp4'" preload="metadata" playsinline />
    </template>
    <template v-else>
      <div class="pair">
        <figure>
          <figcaption>MuseTalk</figcaption>
          <video ref="muse" :src="base + 'train.mp4'" playsinline controls preload="metadata"
            @play="playTogether" @pause="feather?.pause()" @seeking="sync" @timeupdate="sync" />
          <small>{{ metrics('') }}</small>
        </figure>
        <figure>
          <figcaption>FeatherTalk</figcaption>
          <video ref="feather" :src="base + 'feather.mp4'" playsinline muted preload="metadata" />
          <small>{{ metrics('feather_') }}</small>
        </figure>
      </div>
      <button class="primary" @click="playTogether">同步播放</button>
      <p v-if="playError" role="alert">{{ playError }}</p>
      <details v-if="job.files.includes('idle.mp4')">
        <summary>待機動作</summary>
        <video :src="base + 'idle.mp4'" controls loop preload="none" playsinline />
      </details>
    </template>
  </article>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({ job: Object, label: String, compare: Boolean, busy: Boolean })
const emit = defineEmits(['action', 'edit'])
const steps = { source: '建立 MuseTalk 素材', script: '生成講稿', audio: '語音合成', render: '製作影片', prepare: '前處理', train: '角色訓練', compare: '生成比較片', publish: '建立角色' }
const active = computed(() => ['running', 'queued'].includes(props.job.status))
const elapsed = computed(() => Date.now() / 1000 - props.job.started)
function duration(seconds) {
  return Math.max(0, Math.floor(seconds / 60)) + ' 分 ' + Math.max(0, Math.floor(seconds % 60)) + ' 秒'
}
const epochs = ref(props.job.options.epochs + 10)
function action(name, epochs) {
  if (name === 'cancel' && !window.confirm('確定取消這項訓練？已完成的有效檢查點會保留。')) return
  if (name === 'cleanup' && !window.confirm('將前處理快取移至回收區？續訓時需重新建立。')) return
  emit('action', props.job.id, { action: name, epochs })
}
const graph = computed(() => {
  const values = props.job.history?.map(pair => pair[1]) || []
  if (values.length < 2) return ''
  const min = Math.min(...values)
  const range = Math.max(...values) - min || 1
  return values.map((loss, i) => [480 * i / (values.length - 1), 85 - 80 * (loss - min) / range].join(',')).join(' ')
})
const base = '/api/training/' + encodeURIComponent(props.job.id) + '/'
const script = ref('')
async function readScript(event) {
  if (!event.target.open) return
  try {
    const response = await fetch(base + 'script.txt')
    if (!response.ok) throw Error('讀取講稿失敗')
    script.value = await response.text()
  } catch {
    script.value = ''
    emit('action', null, '無法讀取講稿，請重新展開。')
  }
}
const clip = ref('')
const clips = computed(() => props.job.files.filter(file => file.endsWith('.mp4')).sort((a, b) => b.localeCompare(a, 'en', { numeric: true })))
watch(clips, choices => {
  if (!choices.includes(clip.value)) clip.value = choices[0] || ''
}, { immediate: true })
function clipName(file) {
  const names = { 'idle.mp4': '待機循環', 'feather.mp4': 'FeatherTalk 結果', 'train.mp4': 'MuseTalk 訓練影片' }
  return names[file] || '第 ' + file.match(/\d+/)?.[0] + ' 輪'
}
function metrics(prefix) {
  const value = key => props.job[prefix + key]?.toFixed(1) ?? '—'
  return value('fps') + ' FPS · 首幀 ' + value('first_frame_ms') + ' ms · ' + value('vram_mb') + ' MiB'
}
const muse = ref(null)
const feather = ref(null)
const playError = ref('')
function sync() {
  if (muse.value && feather.value && Math.abs(muse.value.currentTime - feather.value.currentTime) > 0.08) {
    feather.value.currentTime = muse.value.currentTime
  }
}
async function playTogether() {
  playError.value = ''
  try {
    sync()
    if (muse.value.paused) await muse.value.play()
    await feather.value.play()
  } catch {
    muse.value?.pause()
    playError.value = '影片載入失敗，請確認兩段影片已完成。'
  }
}
</script>
