<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div v-if="endpoint" class="cloud-model-settings" :aria-busy="busy">
    <template v-if="endpoint.cloud">
      <p>{{ t('雲端端點會收到本輪文字、語音轉寫、相關對話歷史、角色 Prompt 與回覆規則。原始錄音、附件及附件萃取內容留在本機。模型請求可能計費。') }}</p>
      <p id="answer-model-key-status" aria-live="polite">API Key{{ t('：') }}{{ credentialLabel }}</p>
      <label v-if="status.credential_source !== 'server'">API Key
        <input v-model="key" :type="showKey ? 'text' : 'password'" maxlength="4096"
          autocomplete="off" spellcheck="false" autocapitalize="none"
          aria-describedby="answer-model-key-status cloud-model-feedback"
          :disabled="busy || disabled">
      </label>
      <div class="cloud-model-actions">
        <button v-if="status.credential_source !== 'server'" type="button" :disabled="!key || busy || disabled" :aria-pressed="showKey" @click="showKey = !showKey">{{ showKey ? t('隱藏金鑰') : t('顯示金鑰') }}</button>
        <button v-if="status.credential_source !== 'server'" type="button" :disabled="!key.trim() || busy || disabled" @click="findModelsForKey">{{ t('查詢此金鑰的模型') }}</button>
        <button v-if="status.credential_source !== 'server'" type="button" :disabled="!key.trim() || !model.trim() || busy || disabled" @click="saveKey">{{ t('測試並儲存金鑰') }}</button>
        <button v-if="status.credential_source === 'console'" type="button" :disabled="busy || disabled" @click="removeKey">{{ t('移除金鑰') }}</button>
        <button type="button" :disabled="!model.trim() || busy || disabled" @click="testConnection">{{ t('測試連線') }}</button>
      </div>
      <label class="cloud-model-check">
        <input type="checkbox" :checked="status.allow_knowledge" :disabled="busy || disabled" @change="setDisclosure($event.target)">
        {{ t('允許將此數位人知識範圍的相關摘錄送至此端點') }}
      </label>
    </template>
    <div class="cloud-model-actions">
      <button type="button" :disabled="!sessionId || !model.trim() || busy || disabled" @click="tryModel">{{ t('套用至目前控制台對話') }}</button>
      <span v-if="!sessionId">{{ t('請先連線到控制台對話。') }}</span>
    </div>
    <p id="cloud-model-feedback" :role="failed ? 'alert' : 'status'">{{ feedback }}</p>
  </div>
</template>

<script setup>
import { t } from '../composables/useI18n.js'
import { computed, ref, watch } from 'vue'

const props = defineProps({
  endpoint: { type: Object, default: null },
  model: { type: String, default: '' },
  sessionId: { type: Number, default: 0 },
  disabled: Boolean
})
const emit = defineEmits(['models', 'credentials'])
const busy = ref(false)
const failed = ref(false)
const feedback = ref('')
const key = ref('')
const showKey = ref(false)
const status = ref({})
const endpointStatus = new Map()
let revision = 0
const credentialLabel = computed(() => ({
  server: t('由伺服器設定'), console: t('已設定'), missing: t('未設定')
})[status.value.credential_source] || t('未設定'))

watch(() => props.endpoint, endpoint => {
  revision++
  status.value = { ...endpoint, ...endpointStatus.get(endpoint?.name) }
  key.value = ''
  showKey.value = false
  feedback.value = ''
  failed.value = false
  busy.value = false
}, { immediate: true })

async function request(path, method, body) {
  const result = await fetch(path, {
    method,
    ...(body ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})
  })
  const response = await result.json()
  if (!result.ok || response.code !== 0) throw Error(t(response.msg) || t('操作失敗，請再試一次'))
  return response
}

async function run(action) {
  if (busy.value) return
  const current = revision
  busy.value = true
  failed.value = false
  feedback.value = ''
  try {
    const result = await action()
    if (current !== revision) return
    if (result.data?.credential_source) {
      endpointStatus.set(props.endpoint.name, result.data)
      status.value = { ...status.value, ...result.data }
    }
    if (result.models) emit('models', { endpoint: props.endpoint.name, models: result.models })
    if (result.credentials) emit('credentials', { endpoint: props.endpoint.name, source: result.data.credential_source })
    feedback.value = t(result.msg)
  } catch (error) {
    if (current === revision) {
      failed.value = true
      feedback.value = error.message
    }
  } finally {
    if (current === revision) busy.value = false
  }
}

const endpointPath = () => '/api/llm/endpoints/' + encodeURIComponent(props.endpoint.name)

function saveKey() {
  const replacement = key.value
  key.value = ''
  showKey.value = false
  run(async () => ({
    ...(await request(endpointPath() + '/credentials', 'PUT', { api_key: replacement, model: props.model })),
    credentials: true,
    msg: t('串流測試通過，金鑰已儲存。')
  }))
}

function testConnection() {
  run(() => request(endpointPath() + '/test', 'POST', { model: props.model }))
}

function removeKey() {
  if (!window.confirm(t('要移除此端點的 API Key 嗎？'))) return
  run(async () => ({ ...(await request(endpointPath() + '/credentials', 'DELETE')), credentials: true, msg: t('金鑰已移除。') }))
}

function setDisclosure(checkbox) {
  const allow = checkbox.checked
  checkbox.checked = Boolean(status.value.allow_knowledge)
  run(async () => ({
    ...(await request(endpointPath() + '/disclosure', 'PUT', { allow_knowledge: allow })),
    msg: allow ? t('此端點已允許接收知識庫摘錄。') : t('已停止送出知識庫摘錄及相關歷史。')
  }))
}

function findModelsForKey() {
  run(async () => {
    const { data } = await request(endpointPath() + '/models', 'POST', { api_key: key.value.trim() })
    return { models: data.models, msg: data.models.length
      ? t('已更新回答模型清單，請選擇模型。') : t('此端點沒有回傳可列出的模型，可手動輸入模型 ID。') }
  })
}

function tryModel() {
  if (!window.confirm(t('要讓控制台目前的角色試用此回答模型嗎？更換端點會開始新的控制台對話。'))) return
  run(async () => {
    await request('/api/llm/console-model', 'POST', {
      endpoint: props.endpoint.name, model: props.model, sessionid: props.sessionId
    })
    return { msg: t('控制台目前的角色已開始試用此回答模型。') }
  })
}
</script>

<style scoped>
.cloud-model-settings { display: grid; gap: 0.65rem; overflow-wrap: anywhere; }
.cloud-model-settings p { margin: 0; }
.cloud-model-settings p:empty { display: none; }
.cloud-model-actions { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
.cloud-model-check { display: flex; align-items: baseline; gap: 0.5rem; }
.cloud-model-settings label:not(.cloud-model-check) { display: grid; gap: 0.35rem; }
.cloud-model-settings input:not([type="checkbox"]) {
  width: 100%;
  padding: 0.6rem 0.75rem;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-input);
  color: var(--text-primary);
}
.cloud-model-actions button {
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
}
.cloud-model-actions button:disabled { opacity: 0.55; }
.cloud-model-settings :focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 3px; }
</style>
