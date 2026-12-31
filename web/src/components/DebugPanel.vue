<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Rewritten by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <details class="debug-panel" open>
    <summary>{{ t('除錯資訊') }}</summary>
    <dl>
      <template v-for="[label, value, tone] in rows" :key="label">
        <dt>{{ t(label) }}</dt>
        <dd :class="tone">{{ value }}</dd>
      </template>
    </dl>
  </details>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { t } from '../composables/useI18n.js'

const VIDEO_CHECK_MS = 1000

const props = defineProps({
  connectionStatus: { type: String, default: '' },
  sessionId: { type: Number, default: 0 }
})

const hasVideo = ref(false)
let videoCheck = 0

const rows = computed(() => [
  ['後端協議:', t('即時影音'), 'ok'],
  ['連線狀態:', props.connectionStatus],
  ['會話ID:', props.sessionId],
  ['後端API:', location.host],
  ['Video元素:', hasVideo.value ? t('✅ 存在') : t('❌ 不存在'), hasVideo.value ? 'ok' : 'bad'],
  ['瀏覽器:', navigator.userAgent.split(' ').slice(-2).join(' ')]
])

onMounted(() => {
  const check = () => { hasVideo.value = Boolean(document.getElementById('video')) }
  check()
  videoCheck = setInterval(check, VIDEO_CHECK_MS)
})
onUnmounted(() => clearInterval(videoCheck))
</script>

<style scoped>
/* Always dark: it lies over the avatar's picture in both themes. */
.debug-panel {
  position: fixed;
  inset: auto 20px 20px auto;
  z-index: 9999;
  width: min(320px, calc(100vw - 40px));
  overflow: hidden;
  border-radius: 8px;
  background: rgb(0 0 0 / 90%);
  color: #fff;
  font-size: 12px;
  box-shadow: 0 4px 12px rgb(0 0 0 / 30%);
}
summary { padding: 10px 15px; background: #333; font-weight: 700; cursor: pointer; }
summary:hover { background: #444; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 6px; margin: 0; padding: 15px; }
dt { font-weight: 700; }
dd { margin: 0; overflow-wrap: anywhere; }
.ok { color: #4ade80; }
.bad { color: #f87171; }
</style>
