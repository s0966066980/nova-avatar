// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { computed, reactive, ref, watch } from 'vue'

const DEFAULT_COUNTIES = [
  '基隆市', '臺北市', '新北市', '桃園市', '新竹市', '新竹縣',
  '苗栗縣', '臺中市', '彰化縣', '南投縣', '雲林縣', '嘉義市',
  '嘉義縣', '臺南市', '高雄市', '屏東縣', '宜蘭縣', '花蓮縣',
  '臺東縣', '澎湖縣', '金門縣', '連江縣'
]

async function readWeatherJson(response) {
  const body = await response.json()
  if (!response.ok || body.code !== 0) throw new Error(body.msg || '氣象設定請求失敗')
  return body.data
}

export function useWeatherSettings(isActive) {
  const draft = reactive({ enabled: true, county: '', town: '' })
  const saved = reactive({ enabled: true, county: '', town: '' })
  const counties = ref([...DEFAULT_COUNTIES])
  const configured = ref(false)
  const sourceName = ref('中央氣象署開放資料平臺')
  const sourceUrl = ref('https://opendata.cwa.gov.tw')
  const loading = ref(false)
  const loadError = ref('')
  const saving = ref(false)
  const saveError = ref('')
  const saveNotice = ref('')
  const testing = ref(false)
  const testQuestion = ref('')
  const testError = ref('')
  const testResult = ref(null)
  let loadGeneration = 0

  const dirty = computed(() =>
    draft.enabled !== saved.enabled ||
    draft.county !== saved.county ||
    draft.town !== saved.town
  )

  const statusKind = computed(() =>
    loading.value ? 'loading' : configured.value ? 'ready' : 'unconfigured'
  )

  const statusText = computed(() =>
    loading.value ? '檢查中…' : configured.value ? '已設定 CWA 金鑰' : '尚未設定金鑰'
  )

  function onCountyChange() {
    if (!draft.county) {
      draft.town = ''
    }
  }

  function routeLabel(route) {
    if (route === 'specialist') return '氣象查詢 (specialist)'
    if (route === 'clarify') return '地點追問 (clarify)'
    return '一般對話 (answer)'
  }

  async function load() {
    const generation = ++loadGeneration
    const active = typeof isActive === 'function' ? isActive() : Boolean(isActive)
    if (!active) return
    loading.value = true
    saving.value = false
    testing.value = false
    loadError.value = ''
    saveNotice.value = ''
    testResult.value = null
    try {
      const data = await readWeatherJson(await fetch('/api/weather/settings'))
      if (generation !== loadGeneration) return
      saved.enabled = Boolean(data.enabled)
      saved.county = String(data.county || '')
      saved.town = String(data.town || '')
      draft.enabled = saved.enabled
      draft.county = saved.county
      draft.town = saved.town
      configured.value = Boolean(data.configured)
      if (Array.isArray(data.counties) && data.counties.length) {
        counties.value = [...data.counties]
      }
      if (data.source) sourceName.value = data.source
      if (data.source_url) sourceUrl.value = data.source_url
    } catch (error) {
      if (generation === loadGeneration) loadError.value = error.message
    } finally {
      if (generation === loadGeneration) loading.value = false
    }
  }

  async function save() {
    const generation = loadGeneration
    saveError.value = ''
    saveNotice.value = ''
    saving.value = true
    try {
      const payload = {
        enabled: draft.enabled,
        county: draft.county,
        town: draft.county ? draft.town : ''
      }
      const data = await readWeatherJson(await fetch('/api/weather/settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }))
      if (generation !== loadGeneration) return
      saved.enabled = Boolean(data.enabled)
      saved.county = String(data.county || '')
      saved.town = String(data.town || '')
      draft.enabled = saved.enabled
      draft.county = saved.county
      draft.town = saved.town
      configured.value = Boolean(data.configured)
      saveNotice.value = '已儲存，從下一輪對話生效。'
    } catch (error) {
      if (generation === loadGeneration) saveError.value = error.message
    } finally {
      if (generation === loadGeneration) saving.value = false
    }
  }

  async function runTest() {
    const generation = loadGeneration
    testing.value = true
    testError.value = ''
    testResult.value = null
    try {
      const result = await readWeatherJson(await fetch('/api/weather/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: testQuestion.value.trim() })
      }))
      if (generation === loadGeneration) testResult.value = result
    } catch (error) {
      if (generation === loadGeneration) testError.value = error.message
    } finally {
      if (generation === loadGeneration) testing.value = false
    }
  }

  if (typeof isActive === 'function') {
    watch(isActive, load, { immediate: true })
  }

  return {
    draft,
    counties,
    configured,
    sourceName,
    sourceUrl,
    loading,
    loadError,
    saving,
    saveError,
    saveNotice,
    testing,
    testQuestion,
    testError,
    testResult,
    dirty,
    statusKind,
    statusText,
    onCountyChange,
    routeLabel,
    load,
    save,
    runTest
  }
}
