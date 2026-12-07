// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { isTurnCommitError } from '../src/consoleTurnCommit.js'
import { stageErrorGuidance } from '../src/stageLocale.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

test('cloud LLM preset selection and model apply never expose secrets in browser requests', async () => {
  const originalFetch = globalThis.fetch
  const requests = []
  const profile = {
    assistant_name: '雲端助手',
    system_prompt: '用繁體中文簡潔回答。',
    restriction_prompt: '',
    output_locale: 'zh-TW',
    enforce_output_locale: true,
    forbidden_self_names: []
  }
  const presets = [
    {
      id: 'gemini',
      label: 'Google Gemini (AI Studio)',
      base_url: 'https://generativelanguage.googleapis.com/v1beta/openai/',
      env_var: 'NOVA_GEMINI_API_KEY',
      recommended_models: ['gemini-2.5-flash', 'gemini-2.5-flash-lite'],
      privacy_tier: 'free_training_warning',
      requires_api_key: true,
      key_configured: true,
      key_source: 'config/llm.env (NOVA_GEMINI_API_KEY)',
      error: ''
    },
    {
      id: 'groq',
      label: 'Groq',
      base_url: 'https://api.groq.com/openai/v1',
      env_var: 'NOVA_GROQ_API_KEY',
      recommended_models: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant'],
      privacy_tier: 'standard_api',
      requires_api_key: true,
      key_configured: false,
      key_source: '',
      error: ''
    },
    {
      id: 'custom',
      label: '自訂 (OpenAI 相容)',
      base_url: '',
      env_var: 'NOVA_LLM_API_KEY',
      recommended_models: [],
      privacy_tier: 'custom',
      requires_api_key: false,
      key_configured: false,
      key_source: '',
      error: ''
    }
  ]

  globalThis.fetch = async (url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null
    requests.push({ url, body })
    if (url === '/api/settings') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            llm: {
              provider: 'llamacpp',
              model: 'gemma-4-E2B_q4_0-it',
              base_url: 'http://127.0.0.1:8080/v1',
              cloud_preset: 'gemini',
              key_configured: false,
              expected_env_var: 'NOVA_GEMINI_API_KEY',
              key_source: '',
              system_prompt: profile.system_prompt,
              assistant_profile: profile
            },
            avatar: {}
          }
        })
      }
    }
    if (url.startsWith('/api/llm/models')) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            current: { provider: 'llamacpp', model: 'gemma-4-E2B_q4_0-it', base_url: 'http://127.0.0.1:8080/v1' },
            providers: {
              ollama: { reachable: false, error: '', models: [], base_url: 'http://localhost:11434/v1' },
              llamacpp: { reachable: true, error: '', models: [{ name: 'gemma-4-E2B_q4_0-it' }], base_url: 'http://127.0.0.1:8080/v1' },
              openai: {
                reachable: true,
                error: '',
                models: [{ name: 'gemini-2.5-flash', recommended: true }, { name: 'gemini-2.5-pro', recommended: false }],
                base_url: 'https://generativelanguage.googleapis.com/v1beta/openai/',
                preset: 'gemini',
                key_configured: true,
                expected_env_var: 'NOVA_GEMINI_API_KEY',
                key_source: 'config/llm.env (NOVA_GEMINI_API_KEY)',
                presets
              }
            }
          }
        })
      }
    }
    if (url === '/api/llm/rules') {
      return { ok: true, status: 200, json: async () => ({ code: 0, data: { rules: { revision: 1 }, defaults: {} } }) }
    }
    if (url === '/api/llm/model') {
      assert.equal(Object.hasOwn(body, 'api_key'), false)
      return {
        ok: true,
        status: 200,
        json: async () => ({
          code: 0,
          data: {
            model: body.model,
            provider: body.provider,
            base_url: body.base_url,
            cloud_preset: body.cloud_preset,
            key_configured: true,
            expected_env_var: 'NOVA_GEMINI_API_KEY',
            key_source: 'config/llm.env (NOVA_GEMINI_API_KEY)',
            system_prompt: profile.system_prompt,
            assistant_profile: profile
          }
        })
      }
    }
    throw new Error(`Unexpected fetch ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await settings.loadRuntimeSettings()
    await settings.loadOllamaModels()

    settings.selectProvider('openai')
    assert.equal(settings.selectedCloudPreset.value, 'gemini')
    assert.equal(settings.selectedCloudBaseUrl.value, 'https://generativelanguage.googleapis.com/v1beta/openai/')
    assert.equal(settings.selectedLlm.value, 'gemini-2.5-flash')
    assert.equal(settings.cloud.key_configured, true)

    settings.selectCloudPreset('groq')
    assert.equal(settings.selectedCloudBaseUrl.value, 'https://api.groq.com/openai/v1')
    assert.equal(settings.selectedLlm.value, 'llama-3.3-70b-versatile')
    assert.equal(settings.cloud.key_configured, false)
    assert.match(settings.modelsError.value, /NOVA_GROQ_API_KEY/)

    settings.selectCloudPreset('gemini')
    settings.selectedLlm.value = 'gemini-2.5-flash-lite'
    await settings.applyLlmModel()

    const applyReq = requests.find((item) => item.url === '/api/llm/model')
    assert.equal(applyReq.body.provider, 'openai')
    assert.equal(applyReq.body.cloud_preset, 'gemini')
    assert.equal(applyReq.body.base_url, 'https://generativelanguage.googleapis.com/v1beta/openai/')
    assert.equal(applyReq.body.model, 'gemini-2.5-flash-lite')
    assert.equal(settings.runtime.llm.provider, 'openai')
    assert.equal(settings.runtime.llm.cloud_preset, 'gemini')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('cloud LLM error codes map cleanly in console turn commit and stage guidance', () => {
  assert.equal(isTurnCommitError('llm_rate_limit'), true)
  assert.equal(isTurnCommitError('llm_auth_error'), true)
  assert.equal(isTurnCommitError('llm_model_not_found'), true)

  const rateGuideZh = stageErrorGuidance('llm_rate_limit', 'zh-TW')
  assert.equal(rateGuideZh.actionKind, 'dismiss')
  assert.match(rateGuideZh.message, /額度|請求過多/)

  const authGuideEn = stageErrorGuidance('llm_auth_error', 'en-US')
  assert.equal(authGuideEn.actionKind, 'dismiss')
  assert.match(authGuideEn.message, /configured/i)
})
