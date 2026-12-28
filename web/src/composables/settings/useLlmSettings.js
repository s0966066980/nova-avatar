// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { computed, reactive, ref } from 'vue'
import { parseDeferredJson, parseJson, runtime } from './settingsApi.js'

const ollama = reactive({
  models: [],
  reachable: false,
  error: '',
  current: '',
  base_url: ''
})

const llamacpp = reactive({
  models: [],
  reachable: false,
  error: '',
  base_url: '',
  server_running: false,
  binary: ''
})

const cloud = reactive({
  presets: [],
  models: [],
  reachable: false,
  error: '',
  base_url: '',
  preset: 'gemini',
  key_configured: false,
  expected_env_var: 'NOVA_GEMINI_API_KEY',
  key_source: '',
  remote_models_by_preset: {}
})

const selectedProvider = ref('ollama')
const selectedCloudPreset = ref('gemini')
const selectedCloudBaseUrl = ref('')
const loadingModels = ref(false)
const applyingLlm = ref(false)
const modelsError = ref('')

const selectedLlm = ref('')
const selectedSystemPrompt = ref('')
const selectedRestrictionPrompt = ref('')
const selectedAssistantName = ref('')
const selectedOutputLocale = ref('zh-TW')
const selectedEnforceOutputLocale = ref(true)
const selectedForbiddenSelfNames = ref('')
const selectedResponseMaxChars = ref(120)
const selectedBoardMaxItems = ref(8)
const selectedSemanticWaitSeconds = ref(0.5)

const rulesDraft = reactive({ activation: '', speech: '', board: '' })
const rulesApplied = reactive({ revision: 1, activation: '', speech: '', board: '' })
const rulesDefaults = reactive({ revision: 1, activation: '', speech: '', board: '' })
const rulesLimits = reactive({ max_rule_chars: 12000, max_total_chars: 24000 })
const rulesLoading = ref(false)
const rulesSaving = ref(false)
const rulesError = ref('')
const rulesNotice = ref('')
const rulesDirty = computed(() => JSON.stringify(rulesDraft) !== JSON.stringify({
  activation: rulesApplied.activation || '',
  speech: rulesApplied.speech || '',
  board: rulesApplied.board || ''
}))

const responseLengthError = computed(() => {
  const value = Number(selectedResponseMaxChars.value)
  return !Number.isInteger(value) || value < 20 || value > 2000
})

const boardItemsError = computed(() => {
  const value = Number(selectedBoardMaxItems.value)
  return !Number.isInteger(value) || value < 1 || value > 12
})

const activeCloudPreset = computed(() => (
  cloud.presets.find((item) => item.id === selectedCloudPreset.value) || null
))

function buildPresetCloudModels(preset, remoteModels = []) {
  const seen = new Set()
  const items = []
  const recommended = preset?.recommended_models || []
  for (const name of recommended) {
    const clean = String(name || '').trim()
    if (!clean || seen.has(clean)) continue
    seen.add(clean)
    items.push({ name: clean, size: null, size_label: '推薦', family: '', parameter_size: '', recommended: true })
  }
  for (const item of remoteModels || []) {
    const clean = String(item?.name || '').trim()
    if (!clean || seen.has(clean)) continue
    seen.add(clean)
    items.push({ ...item, recommended: false })
  }
  return items
}

const currentProviderModels = computed(() => {
  if (selectedProvider.value === 'llamacpp') return llamacpp.models
  if (selectedProvider.value === 'openai') return cloud.models
  return ollama.models
})

const promptDirty = computed(() => (
  selectedSystemPrompt.value !== (runtime.llm.system_prompt || '') ||
  selectedRestrictionPrompt.value !== (runtime.llm.assistant_profile?.restriction_prompt || '') ||
  selectedAssistantName.value !== (runtime.llm.assistant_profile?.assistant_name || '') ||
  selectedOutputLocale.value !== (runtime.llm.assistant_profile?.output_locale || 'zh-TW') ||
  Boolean(selectedEnforceOutputLocale.value) !== Boolean(runtime.llm.assistant_profile?.enforce_output_locale ?? true) ||
  selectedForbiddenSelfNames.value !== (runtime.llm.assistant_profile?.forbidden_self_names || []).join('\n')
))

function normalizeBaseUrl(url) {
  return String(url || '').trim().replace(/\/+$/, '')
}

const llmDirty = computed(() => {
  if (!selectedLlm.value || responseLengthError.value || boardItemsError.value) return false
  if (selectedProvider.value === 'openai') {
    if (!normalizeBaseUrl(selectedCloudBaseUrl.value)) return false
    if (normalizeBaseUrl(selectedCloudBaseUrl.value) !== normalizeBaseUrl(runtime.llm.base_url)) {
      return true
    }
  }
  return (
    selectedProvider.value !== runtime.llm.provider ||
    selectedLlm.value !== runtime.llm.model ||
    Number(selectedResponseMaxChars.value) !== Number(runtime.llm.response_max_chars || 120) ||
    Number(selectedBoardMaxItems.value) !== Number(runtime.llm.board_max_items || 8) ||
    Number(selectedSemanticWaitSeconds.value) !== Number(runtime.llm.semantic_wait_seconds || 0.5)
  )
})

export function applyLlmSnapshot(data) {
  runtime.llm = data.llm
  const snapshotRules = data.llm?.reply_rules
  if (snapshotRules) {
    Object.assign(rulesApplied, snapshotRules)
    Object.assign(rulesDraft, {
      activation: snapshotRules.activation || '',
      speech: snapshotRules.speech || '',
      board: snapshotRules.board || ''
    })
  }
  selectedProvider.value = data.llm?.provider || selectedProvider.value || 'ollama'
  if (data.llm?.cloud_preset) {
    selectedCloudPreset.value = data.llm.cloud_preset
  }
  if (data.llm?.provider === 'openai' && data.llm?.base_url) {
    selectedCloudBaseUrl.value = data.llm.base_url
  }
  if (data.llm) {
    cloud.key_configured = Boolean(data.llm.key_configured)
    cloud.expected_env_var = data.llm.expected_env_var || cloud.expected_env_var
    cloud.key_source = data.llm.key_source || ''
  }
  if (!selectedLlm.value || selectedLlm.value === runtime.llm.model) {
    selectedLlm.value = data.llm?.model || ''
  }
  selectedSystemPrompt.value = data.llm?.system_prompt || ''
  selectedRestrictionPrompt.value = data.llm?.assistant_profile?.restriction_prompt || ''
  selectedAssistantName.value = data.llm?.assistant_profile?.assistant_name || ''
  selectedOutputLocale.value = data.llm?.assistant_profile?.output_locale || 'zh-TW'
  selectedEnforceOutputLocale.value = Boolean(data.llm?.assistant_profile?.enforce_output_locale ?? true)
  selectedForbiddenSelfNames.value = (data.llm?.assistant_profile?.forbidden_self_names || []).join('\n')
  selectedResponseMaxChars.value = Number(data.llm?.response_max_chars || 120)
  selectedBoardMaxItems.value = Number(data.llm?.board_max_items || 8)
  selectedSemanticWaitSeconds.value = Number(data.llm?.semantic_wait_seconds || 0.5)
}

async function loadReplyRules() {
  rulesLoading.value = true
  rulesError.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/rules'))
    Object.assign(rulesApplied, data.rules || {})
    runtime.llm.reply_rules = { ...rulesApplied }
    Object.assign(rulesDraft, {
      activation: data.rules?.activation || '',
      speech: data.rules?.speech || '',
      board: data.rules?.board || ''
    })
    Object.assign(rulesDefaults, data.defaults || {})
    Object.assign(rulesLimits, data.limits || {})
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesLoading.value = false
  }
}

function restoreDefaultRules() {
  rulesDraft.activation = rulesDefaults.activation || ''
  rulesDraft.speech = rulesDefaults.speech || ''
  rulesDraft.board = rulesDefaults.board || ''
  rulesNotice.value = '已回填預設規則，請按儲存並套用。'
}

async function applyReplyRules() {
  if (!rulesDirty.value) return rulesApplied
  rulesSaving.value = true
  rulesError.value = ''
  rulesNotice.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/rules', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_revision: rulesApplied.revision,
        rules: { ...rulesDraft }
      })
    }))
    Object.assign(rulesApplied, data.rules || {})
    runtime.llm.reply_rules = { ...rulesApplied }
    rulesNotice.value = '已套用，從下一輪生效。'
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesSaving.value = false
  }
}

async function applyLlmBehavior() {
  rulesSaving.value = true
  rulesError.value = ''
  rulesNotice.value = ''
  try {
    const data = await parseJson(await fetch('/api/llm/behavior', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        expected_revision: rulesApplied.revision,
        assistant_profile: {
          assistant_name: selectedAssistantName.value,
          system_prompt: selectedSystemPrompt.value,
          restriction_prompt: selectedRestrictionPrompt.value,
          output_locale: selectedOutputLocale.value,
          enforce_output_locale: Boolean(selectedEnforceOutputLocale.value),
          forbidden_self_names: selectedForbiddenSelfNames.value.split('\n').map((value) => value.trim()).filter(Boolean)
        },
        rules: { ...rulesDraft }
      })
    }))
    runtime.llm.system_prompt = data.system_prompt
    runtime.llm.assistant_profile = data.assistant_profile
    Object.assign(rulesApplied, data.rules)
    runtime.llm.reply_rules = { ...rulesApplied }
    rulesNotice.value = '角色與規則已儲存，切換模型後繼續共用。'
    return data
  } catch (error) {
    rulesError.value = error.message
    throw error
  } finally {
    rulesSaving.value = false
  }
}

function applyProviderBlock(target, block) {
  target.models = block.models || []
  target.reachable = Boolean(block.reachable)
  target.error = block.error || ''
  target.base_url = block.base_url || ''
}

async function loadOllamaModels(options = {}) {
  loadingModels.value = true
  modelsError.value = ''
  try {
    const query = new URLSearchParams()
    const reqPreset = options?.preset || (selectedProvider.value === 'openai' ? selectedCloudPreset.value : '')
    const reqBaseUrl = options?.baseUrl ?? (selectedProvider.value === 'openai' ? selectedCloudBaseUrl.value : '')
    if (reqPreset) query.set('preset', reqPreset)
    if (reqBaseUrl) query.set('base_url', reqBaseUrl)
    const endpoint = query.toString() ? `/api/llm/models?${query.toString()}` : '/api/llm/models'
    const data = await parseJson(await fetch(endpoint))
    const current = data.current || {}
    const providers = data.providers || {}

    if (providers.ollama) {
      applyProviderBlock(ollama, providers.ollama)
    } else {
      applyProviderBlock(ollama, data)
    }
    ollama.current = current.model || runtime.llm.model

    if (providers.llamacpp) {
      applyProviderBlock(llamacpp, providers.llamacpp)
      llamacpp.server_running = Boolean(providers.llamacpp.server_running)
      llamacpp.binary = providers.llamacpp.binary || ''
    }

    if (providers.openai) {
      applyProviderBlock(cloud, providers.openai)
      cloud.presets = Array.isArray(providers.openai.presets) ? providers.openai.presets : cloud.presets
      cloud.preset = providers.openai.preset || cloud.preset
      cloud.key_configured = Boolean(providers.openai.key_configured)
      cloud.expected_env_var = providers.openai.expected_env_var || cloud.expected_env_var
      cloud.key_source = providers.openai.key_source || ''
      const remoteOnly = (providers.openai.models || []).filter((item) => !item.recommended)
      cloud.remote_models_by_preset[cloud.preset] = remoteOnly
      if (!selectedCloudPreset.value || (current.provider === 'openai' && !options?.preset)) {
        selectedCloudPreset.value = cloud.preset
      }
      if (!selectedCloudBaseUrl.value && providers.openai.base_url) {
        selectedCloudBaseUrl.value = providers.openai.base_url
      }
    }

    if (current.provider && !options?.preserveSelection) {
      selectedProvider.value = current.provider
    }
    if (current.model && !options?.preserveSelection) {
      selectedLlm.value = current.model
    }

    const active = selectedProvider.value === 'llamacpp'
      ? llamacpp
      : selectedProvider.value === 'openai'
        ? cloud
        : ollama
    modelsError.value = active.reachable ? '' : (active.error || '')
    return data
  } catch (error) {
    ollama.reachable = false
    ollama.models = []
    modelsError.value = error.message
    throw error
  } finally {
    loadingModels.value = false
  }
}

async function applyLlmModel(
  model = selectedLlm.value,
  provider = selectedProvider.value,
  responseMaxChars = selectedResponseMaxChars.value,
  boardMaxItems = selectedBoardMaxItems.value
) {
  applyingLlm.value = true
  try {
    const payload = {
      model,
      provider,
      response_max_chars: Number(responseMaxChars),
      board_max_items: Number(boardMaxItems),
      semantic_wait_seconds: Number(selectedSemanticWaitSeconds.value)
    }
    if (provider === 'openai') {
      payload.cloud_preset = selectedCloudPreset.value
      payload.base_url = selectedCloudBaseUrl.value
    }
    const result = await parseDeferredJson(await fetch('/api/llm/model', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }))
    const data = result.data || {}
    if (result.pending) {
      return { ...data, pending: true, msg: result.msg }
    }
    runtime.llm.model = data.model
    runtime.llm.provider = data.provider || provider
    runtime.llm.base_url = data.base_url || runtime.llm.base_url
    if (data.cloud_preset !== undefined) runtime.llm.cloud_preset = data.cloud_preset
    if (data.key_configured !== undefined) runtime.llm.key_configured = Boolean(data.key_configured)
    if (data.expected_env_var !== undefined) runtime.llm.expected_env_var = data.expected_env_var
    if (data.key_source !== undefined) runtime.llm.key_source = data.key_source
    runtime.llm.system_prompt = data.system_prompt || runtime.llm.system_prompt
    runtime.llm.assistant_profile = data.assistant_profile || runtime.llm.assistant_profile
    runtime.llm.response_max_chars = Number(data.response_max_chars || responseMaxChars)
    runtime.llm.board_max_items = Number(data.board_max_items || boardMaxItems)
    runtime.llm.semantic_wait_seconds = Number(data.semantic_wait_seconds || selectedSemanticWaitSeconds.value)
    ollama.current = data.model
    selectedLlm.value = data.model
    selectedProvider.value = data.provider || provider
    if (data.cloud_preset) selectedCloudPreset.value = data.cloud_preset
    if (selectedProvider.value === 'openai' && data.base_url) selectedCloudBaseUrl.value = data.base_url
    selectedResponseMaxChars.value = runtime.llm.response_max_chars
    selectedBoardMaxItems.value = runtime.llm.board_max_items
    selectedSemanticWaitSeconds.value = runtime.llm.semantic_wait_seconds
    modelsError.value = ''
    return data
  } finally {
    applyingLlm.value = false
  }
}

function selectCloudPreset(presetId) {
  const preset = cloud.presets.find((item) => item.id === presetId)
  selectedCloudPreset.value = presetId
  if (!preset) return
  cloud.preset = preset.id
  cloud.key_configured = Boolean(preset.key_configured)
  cloud.expected_env_var = preset.env_var || 'NOVA_LLM_API_KEY'
  cloud.key_source = preset.key_source || ''
  if (preset.id !== 'custom') {
    selectedCloudBaseUrl.value = preset.base_url || ''
  } else if (cloud.presets.some((item) => item.id !== 'custom' && normalizeBaseUrl(item.base_url) === normalizeBaseUrl(selectedCloudBaseUrl.value))) {
    selectedCloudBaseUrl.value = ''
  }
  const remote = cloud.remote_models_by_preset[preset.id] || []
  cloud.models = buildPresetCloudModels(preset, remote)
  if (
    runtime.llm.provider === 'openai' &&
    runtime.llm.cloud_preset === preset.id &&
    runtime.llm.model
  ) {
    selectedLlm.value = runtime.llm.model
  } else if (cloud.models.length) {
    selectedLlm.value = cloud.models[0].name
  } else {
    selectedLlm.value = ''
  }
  if (preset.requires_api_key && !preset.key_configured) {
    modelsError.value = `尚未設定 ${preset.label} API 金鑰，請在伺服器端 config/llm.env 設定 ${preset.env_var}`
  } else {
    modelsError.value = preset.error || ''
  }
}

function selectProvider(id) {
  selectedProvider.value = id
  if (id === 'openai') {
    const preset = activeCloudPreset.value || cloud.presets[0] || null
    if (preset) {
      if (!selectedCloudBaseUrl.value && preset.id !== 'custom') {
        selectedCloudBaseUrl.value = preset.base_url || ''
      }
      cloud.models = buildPresetCloudModels(preset, cloud.remote_models_by_preset[preset.id] || [])
      cloud.key_configured = Boolean(preset.key_configured)
      cloud.expected_env_var = preset.env_var || cloud.expected_env_var
      cloud.key_source = preset.key_source || ''
    }
    if (runtime.llm.provider === 'openai' && runtime.llm.model) {
      selectedLlm.value = runtime.llm.model
    } else if (cloud.models.length) {
      selectedLlm.value = cloud.models[0].name
    } else {
      selectedLlm.value = ''
    }
    modelsError.value = cloud.reachable ? '' : (cloud.error || '')
    return
  }
  const models = id === 'llamacpp' ? llamacpp.models : ollama.models
  if (runtime.llm.provider === id && runtime.llm.model) {
    selectedLlm.value = runtime.llm.model
  } else if (models.length) {
    selectedLlm.value = models[0].name
  } else {
    selectedLlm.value = ''
  }
  const active = id === 'llamacpp' ? llamacpp : ollama
  modelsError.value = active.reachable ? '' : (active.error || '')
}

export function useLlmSettings() {
  return {
    ollama,
    llamacpp,
    cloud,
    selectedProvider,
    selectedCloudPreset,
    selectedCloudBaseUrl,
    activeCloudPreset,
    selectCloudPreset,
    currentProviderModels,
    loadingModels,
    applyingLlm,
    modelsError,
    selectedLlm,
    selectedSystemPrompt,
    selectedRestrictionPrompt,
    selectedAssistantName,
    selectedOutputLocale,
    selectedEnforceOutputLocale,
    selectedForbiddenSelfNames,
    selectedResponseMaxChars,
    selectedBoardMaxItems,
    selectedSemanticWaitSeconds,
    rulesDraft,
    rulesApplied,
    rulesDefaults,
    rulesLimits,
    rulesLoading,
    rulesSaving,
    rulesError,
    rulesNotice,
    rulesDirty,
    loadReplyRules,
    restoreDefaultRules,
    applyReplyRules,
    applyLlmBehavior,
    promptDirty,
    responseLengthError,
    boardItemsError,
    llmDirty,
    loadOllamaModels,
    applyLlmModel,
    selectProvider
  }
}
