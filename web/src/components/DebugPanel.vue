<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div v-if="showDebug" class="debug-panel">
    <div class="debug-header" @click="toggleCollapse">
      <i class="bi" :class="collapsed ? 'bi-chevron-down' : 'bi-chevron-up'"></i>
      除錯資訊
    </div>
    <div v-show="!collapsed" class="debug-content">
      <div class="debug-item">
        <strong>後端協議:</strong>
        <span class="text-success">即時影音</span>
      </div>
      <div class="debug-item">
        <strong>連線狀態:</strong> {{ connectionStatus }}
      </div>
      <div class="debug-item">
        <strong>會話ID:</strong> {{ sessionId }}
      </div>
      <div class="debug-item">
        <strong>後端API:</strong> localhost:8010
      </div>
      <div class="debug-item">
        <strong>Video元素:</strong> 
        <span :class="videoExists ? 'text-success' : 'text-danger'">
          {{ videoExists ? '✅ 存在' : '❌ 不存在' }}
        </span>
      </div>
      <div class="debug-item">
        <strong>瀏覽器:</strong> {{ userAgent }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  connectionStatus: String,
  sessionId: Number
})

const showDebug = ref(true)
const collapsed = ref(false)
const videoExists = ref(false)
const userAgent = ref('')

const toggleCollapse = () => {
  collapsed.value = !collapsed.value
}

let videoCheckTimer = null

onMounted(() => {
  userAgent.value = navigator.userAgent.split(' ').slice(-2).join(' ')
  
  videoCheckTimer = setInterval(() => {
    videoExists.value = document.getElementById('video') !== null
  }, 1000)
})

onUnmounted(() => {
  if (videoCheckTimer) {
    clearInterval(videoCheckTimer)
    videoCheckTimer = null
  }
})
</script>

<style scoped>
.debug-panel {
  position: fixed;
  bottom: 84px;
  right: 20px;
  max-width: 300px;
  background: var(--bg-solid);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0;
  min-width: 260px;
  font-size: 12px;
  z-index: 1200;
  box-shadow: var(--shadow-2);
}

.debug-header {
  padding: 10px 15px;
  background: var(--bg-raised);
  border-bottom: 1px solid var(--border);
  border-radius: 8px 8px 0 0;
  cursor: pointer;
  font-weight: bold;
  display: flex;
  align-items: center;
  gap: 8px;
}

.debug-header:hover {
  background: var(--bg-hover);
}

.debug-content {
  padding: 15px;
}

.debug-item {
  margin-bottom: 8px;
  line-height: 1.6;
}

.text-success {
  color: #4ade80;
}

.text-danger {
  color: #f87171;
}
</style>
