// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { t } from '../composables/useI18n.js'
import { ref } from 'vue'
import { readBackendHealth } from '../systemStatus.js'

const READY_POLL_MS = 2000
const READY_TIMEOUT_MS = 60000
const REFRESH_MS = 30000

// Backend readiness for the console. start() begins the startup poll and
// stop() clears every timer it created (call it on unmount).
export function useBackendHealth({ showNotification }) {
  const backendReady = ref(false)  // 後端是否就緒
  const modelReady = ref(false)    // 是否已套用數字人引擎
  const llmPartialGpu = ref(false) // 本機 LLM 未全 GPU 執行（回覆會明顯變慢）
  let readyPoll = null
  let readyTimeout = null
  let healthRefresh = null
  let stopped = false

  let sequence = 0
  let applied = 0
  const checkBackendReady = async () => {
    const id = ++sequence
    let health
    try {
      const response = await fetch('/health')
      if (response.ok) health = readBackendHealth(await response.json())
    } catch {
      // A failed poll also invalidates the previous readiness snapshot.
    }
    if (id <= applied) return false
    applied = id
    backendReady.value = Boolean(health?.ready)
    modelReady.value = backendReady.value && health.modelReady
    llmPartialGpu.value = backendReady.value && health.llmPartialGpu
    return backendReady.value
  }

  const stop = () => {
    stopped = true
    applied = sequence
    clearInterval(readyPoll)
    clearTimeout(readyTimeout)
    clearInterval(healthRefresh)
    readyPoll = readyTimeout = healthRefresh = null
  }

  const start = () => {
    stop()
    stopped = false
    console.log('🔍 開始檢查後端狀態...')
    readyPoll = setInterval(async () => {
      const ready = await checkBackendReady()
      // A late in-flight check still counts after the timeout; only stop()
      // (unmount) or an already running refresh makes it a no-op.
      if (ready && !stopped && healthRefresh === null) {
        clearInterval(readyPoll)
        clearTimeout(readyTimeout)
        readyPoll = null
        showNotification(t('後端已就緒，可以開始連線'), 'success')
        // A model switch can move the LLM off the GPU; keep the warning current.
        healthRefresh = setInterval(checkBackendReady, REFRESH_MS)
      }
    }, READY_POLL_MS)

    // Give up after 60 seconds.
    readyTimeout = setTimeout(() => {
      if (!backendReady.value) {
        clearInterval(readyPoll)
        readyPoll = null
        showNotification(t('後端啟動逾時，請檢查服務狀態'), 'error')
      }
    }, READY_TIMEOUT_MS)
  }

  return { backendReady, modelReady, llmPartialGpu, checkBackendReady, start, stop }
}
