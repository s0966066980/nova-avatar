<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <form @submit.prevent="submit">
    <fieldset :disabled="busy">
      <legend>人物素材</legend>
      <div class="fields">
        <label>來源
          <select v-model="draft.avatar_id" required>
            <option v-for="a in sources" :key="a.id" :value="a.id">{{ a.label || a.id }}</option>
            <option value="+">上傳新的閉嘴影片</option>
          </select>
        </label>
        <label>新角色名稱
          <input v-model.trim="draft.name" required maxlength="90" pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*" title="以英數字開頭，可包含底線、連字號及句點">
        </label>
        <template v-if="draft.avatar_id === '+'">
          <label>閉嘴影片<input type="file" required accept=".mp4,.mov,.webm" @change="source = $event.target.files[0]"></label>
          <label class="check"><input type="checkbox" v-model="green"> 綠幕素材</label>
        </template>
        <label v-if="runtime.face_detectors.length" class="wide">臉部偵測器
          <select v-model="draft.face_detector" required>
            <option v-for="item in runtime.face_detectors" :key="item.id" :value="item.id" :disabled="!item.available">{{ item.description }}</option>
          </select>
          <small v-for="item in runtime.face_detectors.filter(d => !d.available)" :key="item.id">{{ item.label }}：{{ item.reason }}</small>
        </label>
      </div>
    </fieldset>
    <fieldset :disabled="busy">
      <legend>訓練影片</legend>
      <div class="fields">
        <label>長度（秒）<input v-model.number="draft.seconds" type="number" min="1" max="3600" required></label>
        <label>語音來源
          <select v-model="draft.tts">
            <option v-for="engine in engines" :key="engine.id" :value="engine.id">{{ engine.label }}</option>
            <option value="upload">上傳 WAV 或 MP3</option>
          </select>
        </label>
        <label v-if="draft.tts === 'upload'" class="wide">訓練音訊<input type="file" required accept=".wav,.mp3" @change="audio = $event.target.files[0]"></label>
        <template v-else>
          <label>語系
            <select v-model="draft.language"><option value="zh-TW">繁體中文（臺灣）</option><option value="en-US">美式英語</option></select>
          </label>
          <label>聲線
            <select v-model="draft.voice" required>
              <option v-for="v in voices" :key="v.id" :value="v.id">{{ v.label || v.name || v.id }}</option>
            </select>
          </label>
          <label v-if="draft.tts === 'googletts'">語速倍率<input type="number" v-model.number="draft.rate" min="0.5" max="2" step=".05" required></label>
          <button type="button" @click="sample" :disabled="sampling || !draft.voice">{{ sampling ? '合成中…' : '試聽聲音' }}</button>
          <audio class="wide" v-if="preview" :src="preview" controls autoplay />
          <label class="wide">講稿來源
            <select v-model="mode"><option value="auto">自動生成</option><option value="prompt">自訂生成指令</option><option value="manual">手動輸入</option></select>
          </label>
          <template v-if="mode !== 'manual'">
            <label>回答模型端點
              <select v-model="draft.endpoint_id" required @change="changeEndpoint">
                <option v-for="e in endpoints" :key="e.name" :value="e.name">{{ e.name }}</option>
              </select>
            </label>
            <label>模型 ID
              <input v-model.trim="draft.model_id" required list="training-models" maxlength="256">
              <datalist id="training-models"><option v-for="model in models" :key="model" :value="model" /></datalist>
            </label>
            <small v-if="modelHint" class="wide">{{ modelHint }}</small>
          </template>
          <label v-if="mode === 'prompt'" class="wide">生成指令<textarea rows="3" v-model.trim="draft.prompt" required maxlength="4000"></textarea></label>
          <label v-if="mode === 'manual'" class="wide">講稿<textarea rows="6" v-model.trim="draft.script" required maxlength="50000"></textarea></label>
        </template>
      </div>
    </fieldset>
    <fieldset :disabled="busy">
      <legend>訓練設定</legend>
      <div class="fields">
        <label>模型架構
          <select v-model="draft.architecture"><option value="feathertalk">FeatherTalk</option><option value="mobileone">MobileOne</option></select>
        </label>
        <label>訓練方案
          <select v-model="preset" @change="applyPreset">
            <option v-for="([epochs, batch], name) in presets" :key="name" :value="name">{{ name }}（{{ epochs }} 輪 × {{ batch }}）</option>
            <option value="custom">自訂</option>
          </select>
        </label>
        <template v-if="preset === 'custom'">
          <label>總輪數<input type="number" min="1" max="5000" required v-model.number="draft.epochs"></label>
          <label>批次大小<input type="number" min="1" max="128" required v-model.number="draft.batch_size"></label>
        </template>
        <label>執行模式
          <select v-model="draft.staged"><option :value="false">全自動</option><option :value="true">分階段確認</option></select>
        </label>
        <label>開始時間
          <select v-model="schedule"><option value="wait">對話結束後</option><option value="now">立即中斷對話並開始</option><option value="later">指定時間</option></select>
        </label>
        <label v-if="schedule === 'later'" class="wide">預定時間（本機時區）<input v-model="start" type="datetime-local" required></label>
      </div>
    </fieldset>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="rowline">
      <small>訓練期間舞台暫停服務。{{ draft.seconds * 25 }} 幀 · 25 FPS</small>
      <button type="submit" class="primary" :disabled="busy">加入訓練佇列</button>
    </div>
  </form>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings.js'
import { EDGE_VOICES, GOOGLE_ENGLISH_VOICES, GOOGLE_VOICES } from '../../voiceSelection.js'

const props = defineProps({ avatars: Array, busy: Boolean, initial: Object })
const emit = defineEmits(['submit'])
const { runtime, speech, previewProfileVoice } = useRuntimeSettings()
const presets = { 快速測試: [10, 8], 標準: [60, 8], 完整: [200, 16] }
const preset = ref(props.initial ? 'custom' : '標準')
const draft = reactive({
  avatar_id: '', name: 'feathertalk', seconds: 180, script: '', prompt: '',
  endpoint_id: runtime.llm.endpoint, model_id: runtime.llm.model,
  tts: 'googletts', language: 'zh-TW', rate: 1, voice: '',
  architecture: 'feathertalk', epochs: 60, batch_size: 8, staged: false, face_detector: 's3fd',
  ...props.initial
})
const mode = ref(draft.script ? 'manual' : draft.prompt ? 'prompt' : 'auto')
const schedule = ref('wait')
const start = ref('')
const error = ref('')
const audio = ref(null)
const green = ref(true)
const source = ref(null)
const sources = computed(() => props.avatars.filter(a => a.type === 'musetalk'))
watch(sources, rows => {
  if (!draft.avatar_id && rows.length) draft.avatar_id = rows[0].id
}, { immediate: true })

function applyPreset() {
  if (preset.value === 'custom') return
  const [epochs, batch] = presets[preset.value]
  draft.epochs = epochs
  draft.batch_size = batch
}

const engines = computed(() => speech.tts.engines.filter(e => ['googletts', 'edgetts'].includes(e.id)))
const voices = computed(() => {
  const english = draft.language === 'en-US'
  const google = draft.tts === 'googletts'
  const key = (google ? 'google' : 'edge') + (english ? '_english_voices' : '_voices')
  if (speech.tts[key]?.length) return speech.tts[key]
  if (google) return english ? GOOGLE_ENGLISH_VOICES : GOOGLE_VOICES
  return english ? [{ id: 'en-US-JennyNeural' }] : EDGE_VOICES
})
watch(voices, choices => {
  if (!choices.some(v => v.id === draft.voice)) draft.voice = choices[0]?.id || ''
}, { immediate: true })

const sampling = ref(false)
const preview = ref('')
const voiceKey = computed(() => [draft.tts, draft.voice, draft.rate].join('/'))
watch(voiceKey, () => { preview.value = '' })
async function sample() {
  const key = voiceKey.value
  sampling.value = true
  error.value = ''
  try {
    const data = await previewProfileVoice({ type: draft.tts, ref_file: draft.voice, speaking_rate: draft.rate })
    if (key === voiceKey.value) preview.value = data
  } catch (e) {
    error.value = e.message
  } finally {
    sampling.value = false
  }
}

const endpoints = ref([])
const models = ref([])
const modelHint = ref('')
async function loadModels(endpoint = '') {
  try {
    const url = '/api/llm/models' + (endpoint ? '?endpoint=' + encodeURIComponent(endpoint) : '')
    const response = await fetch(url)
    const body = await response.json()
    if (!response.ok || body.code !== 0) throw Error(body.msg || '無法取得模型清單')
    if (endpoint && draft.endpoint_id !== endpoint) return
    const rows = body.data.endpoints
    if (!endpoint) endpoints.value = rows
    const selected = rows.find(e => e.name === draft.endpoint_id) || rows[0]
    if (!selected) return
    draft.endpoint_id = selected.name
    models.value = (selected.models || []).map(m => typeof m === 'string' ? m : m.name || m.id)
    if (!draft.model_id) draft.model_id = models.value[0] || ''
    modelHint.value = selected.error || (selected.cloud ? '生成指令將送至所選雲端端點。' : '')
  } catch (e) {
    modelHint.value = e.message
  }
}
onMounted(() => loadModels())
function changeEndpoint() {
  draft.model_id = ''
  models.value = []
  loadModels(draft.endpoint_id)
}

async function submit() {
  error.value = ''
  const immediate = schedule.value === 'now'
  const start_at = schedule.value === 'later' ? Date.parse(start.value) / 1000 : 0
  if (schedule.value === 'later' && !(start_at > Date.now() / 1000)) {
    error.value = '請指定未來的時間。'
    return
  }
  if (immediate && !window.confirm('立即開始會中斷目前對話並暫停舞台服務。確定繼續？')) return
  const options = { ...draft, immediate, start_at }
  if (mode.value !== 'manual' || options.tts === 'upload') options.script = ''
  if (mode.value !== 'prompt' || options.tts === 'upload') options.prompt = ''
  const video = options.avatar_id === '+' ? source.value : null
  if (video) options.green_screen = green.value
  emit('submit', options, options.tts === 'upload' ? audio.value : null, video)
}
</script>
