// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const greetingTab = readFileSync(
  new URL('../src/components/settings/GreetingSettingsTab.vue', import.meta.url),
  'utf8'
)

async function withMockedApi(run, { initialStage = {} } = {}) {
  const originalFetch = globalThis.fetch
  const calls = []
  let stage = {
    idle_reset_seconds: 10,
    ...initialStage
  }
  let welcomePreviewResponse = null
  let promptsPreviewResponse = null
  let saveFailure = null

  globalThis.fetch = async (url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null
    calls.push({ url, method: options.method || 'GET', body })

    if (url === '/api/settings') {
      return {
        ok: true,
        status: 200,
        json: async () => ({ code: 0, data: { llm: {}, avatar: {}, stage } })
      }
    }
    if (url === '/api/llm/rules') {
      return { ok: true, status: 200, json: async () => ({ code: 0, data: {} }) }
    }
    if (url === '/api/stage') {
      if (saveFailure) {
        return {
          ok: false,
          status: saveFailure.status || 500,
          json: async () => ({ code: -1, msg: saveFailure.msg || '儲存失敗' })
        }
      }
      stage = { ...stage, ...body }
      return { ok: true, status: 200, json: async () => ({ code: 0, data: stage }) }
    }
    if (url === '/api/stage/welcome/preview') {
      const resp = welcomePreviewResponse || {
        ok: true,
        status: 200,
        payload: {
          code: 0,
          data: {
            text: '你好！我是 Nova 展場導覽助理，歡迎跟我對話。',
            length: 23,
            in_range: true,
            attempts: 1,
            mode: body?.welcome_mode || 'ai'
          }
        }
      }
      return {
        ok: resp.ok,
        status: resp.status,
        json: async () => resp.payload
      }
    }
    if (url === '/api/stage/recommended-prompts/preview') {
      const resp = promptsPreviewResponse || {
        ok: true,
        status: 200,
        payload: {
          code: 0,
          data: {
            items: ['今天有哪些主題導覽？', '展區與休息區在哪裡？'],
            count: 2,
            attempts: 1,
            used_kb: Boolean(body?.recommended_prompts_use_kb),
            kb_names: body?.recommended_prompts_use_kb ? ['展場導覽手冊'] : [],
            mode: body?.recommended_prompts_mode || 'ai'
          }
        }
      }
      return {
        ok: resp.ok,
        status: resp.status,
        json: async () => resp.payload
      }
    }
    throw new Error(`Unexpected fetch ${url}`)
  }

  try {
    const settings = useRuntimeSettings()
    await settings.loadRuntimeSettings()
    settings.welcomePreview.value = null
    settings.welcomePreviewError.value = ''
    settings.recommendedPromptsPreview.value = null
    settings.recommendedPromptsPreviewError.value = ''
    await run({
      settings,
      calls,
      setWelcomePreviewResponse(resp) { welcomePreviewResponse = resp },
      setPromptsPreviewResponse(resp) { promptsPreviewResponse = resp },
      setSaveFailure(err) { saveFailure = err }
    })
  } finally {
    globalThis.fetch = originalFetch
  }
}

test('runtime.stage hydrates all 9 AI greeting defaults and saved values independently', async () => {
  await withMockedApi(async ({ settings }) => {
    assert.equal(settings.runtime.stage.welcome_mode, 'scripts')
    assert.equal(settings.runtime.stage.welcome_prompt, '')
    assert.equal(settings.runtime.stage.welcome_min_chars, 20)
    assert.equal(settings.runtime.stage.welcome_max_chars, 60)
    assert.equal(settings.runtime.stage.recommended_prompts_mode, 'scripts')
    assert.equal(settings.runtime.stage.recommended_prompts_prompt, '')
    assert.equal(settings.runtime.stage.recommended_prompts_count, 4)
    assert.equal(settings.runtime.stage.recommended_prompts_max_chars, 24)
    assert.equal(settings.runtime.stage.recommended_prompts_use_kb, true)
    assert.equal(settings.stageDirty.value, false)
  })

  await withMockedApi(
    async ({ settings }) => {
      assert.equal(settings.selectedWelcomeMode.value, 'ai')
      assert.equal(settings.selectedWelcomePrompt.value, '親切簡短歡迎')
      assert.equal(settings.selectedWelcomeMinChars.value, 15)
      assert.equal(settings.selectedWelcomeMaxChars.value, 45)
      assert.equal(settings.selectedRecommendedPromptsMode.value, 'scripts')
      assert.equal(settings.selectedRecommendedPromptsPrompt.value, '產生常見問題')
      assert.equal(settings.selectedRecommendedPromptsCount.value, 3)
      assert.equal(settings.selectedRecommendedPromptsMaxChars.value, 18)
      assert.equal(settings.selectedRecommendedPromptsUseKb.value, false)
      assert.equal(settings.stageDirty.value, false)
    },
    {
      initialStage: {
        welcome_mode: 'ai',
        welcome_prompt: '親切簡短歡迎',
        welcome_min_chars: 15,
        welcome_max_chars: 45,
        recommended_prompts_mode: 'scripts',
        recommended_prompts_prompt: '產生常見問題',
        recommended_prompts_count: 3,
        recommended_prompts_max_chars: 18,
        recommended_prompts_use_kb: false
      }
    }
  )
})

test('dual-mode validation blocks dirty/save when AI prompt empty or numeric ranges invalid', async () => {
  await withMockedApi(async ({ settings }) => {
    // Switching welcome to AI without prompt is invalid
    settings.selectedWelcomeMode.value = 'ai'
    assert.equal(settings.stageWelcomePromptError.value, true)
    assert.equal(settings.stageGreetingInvalid.value, true)
    assert.equal(settings.stageDirty.value, false)

    // Recommended prompts remain independent in scripts mode
    assert.equal(settings.selectedRecommendedPromptsMode.value, 'scripts')
    assert.equal(settings.stageRecommendedPromptsPromptError.value, false)

    // Providing prompt fixes welcome prompt error
    settings.selectedWelcomePrompt.value = '簡短問候現場訪客'
    assert.equal(settings.stageWelcomePromptError.value, false)
    assert.equal(settings.stageGreetingInvalid.value, false)
    assert.equal(settings.stageDirty.value, true)

    // Welcome min > max invalid
    settings.selectedWelcomeMinChars.value = 80
    settings.selectedWelcomeMaxChars.value = 40
    assert.equal(settings.stageWelcomeRangeError.value, true)
    assert.equal(settings.stageGreetingInvalid.value, true)
    assert.equal(settings.stageDirty.value, false)

    // Restore valid range
    settings.selectedWelcomeMinChars.value = 20
    settings.selectedWelcomeMaxChars.value = 60
    assert.equal(settings.stageWelcomeRangeError.value, false)
    assert.equal(settings.stageDirty.value, true)

    // Overlong welcome prompt invalid
    settings.selectedWelcomePrompt.value = 'x'.repeat(12001)
    assert.equal(settings.stageWelcomePromptError.value, true)
    assert.equal(settings.stageGreetingInvalid.value, true)
    settings.selectedWelcomePrompt.value = '簡短問候現場訪客'

    // Switching prompts to AI without prompt is invalid
    settings.selectedRecommendedPromptsMode.value = 'ai'
    assert.equal(settings.stageRecommendedPromptsPromptError.value, true)
    assert.equal(settings.stageGreetingInvalid.value, true)
    assert.equal(settings.stageDirty.value, false)

    settings.selectedRecommendedPromptsPrompt.value = '產生導覽問題'
    assert.equal(settings.stageRecommendedPromptsPromptError.value, false)
    assert.equal(settings.stageDirty.value, true)

    // Count / max_chars out of range invalid
    for (const badCount of [0, 5, 2.5, 'bad']) {
      settings.selectedRecommendedPromptsCount.value = badCount
      assert.equal(settings.stageRecommendedPromptsConfigError.value, true)
      assert.equal(settings.stageDirty.value, false)
    }
    settings.selectedRecommendedPromptsCount.value = 3
    for (const badMax of [5, 201, 12.5, '']) {
      settings.selectedRecommendedPromptsMaxChars.value = badMax
      assert.equal(settings.stageRecommendedPromptsConfigError.value, true)
      assert.equal(settings.stageDirty.value, false)
    }
    settings.selectedRecommendedPromptsMaxChars.value = 20
    assert.equal(settings.stageRecommendedPromptsConfigError.value, false)
    assert.equal(settings.stageGreetingInvalid.value, false)
    assert.equal(settings.stageDirty.value, true)
  })
})

test('previewStageWelcome and previewRecommendedPrompts call draft endpoints without mutating saved state', async () => {
  await withMockedApi(async ({ settings, calls }) => {
    settings.selectedWelcomeMode.value = 'ai'
    settings.selectedWelcomePrompt.value = '  親切問候訪客  '
    settings.selectedWelcomeMinChars.value = 18
    settings.selectedWelcomeMaxChars.value = 50

    const welcomeRes = await settings.previewStageWelcome('ja-JP')
    const welcomeCall = calls.find((c) => c.url === '/api/stage/welcome/preview')
    assert.ok(welcomeCall)
    assert.equal(welcomeCall.method, 'POST')
    assert.deepEqual(welcomeCall.body, {
      welcome_mode: 'ai',
      welcome_text: '',
      welcome_prompt: '親切問候訪客',
      welcome_min_chars: 18,
      welcome_max_chars: 50,
      locale: 'ja-JP'
    })
    assert.equal(welcomeRes.text, '你好！我是 Nova 展場導覽助理，歡迎跟我對話。')
    assert.equal(welcomeRes.length, 23)
    assert.equal(welcomeRes.in_range, true)
    assert.equal(settings.welcomePreview.value.text, welcomeRes.text)
    assert.equal(settings.previewingWelcome.value, false)
    // Must not mutate saved config
    assert.equal(settings.runtime.stage.welcome_mode, 'scripts')
    assert.equal(settings.runtime.stage.welcome_text, '')

    settings.selectedRecommendedPromptsMode.value = 'ai'
    settings.selectedRecommendedPromptsPrompt.value = '  建議三個問題  '
    settings.selectedRecommendedPromptsCount.value = 2
    settings.selectedRecommendedPromptsMaxChars.value = 20
    settings.selectedRecommendedPromptsUseKb.value = true

    const promptsRes = await settings.previewRecommendedPrompts('en-US')
    const promptsCall = calls.find((c) => c.url === '/api/stage/recommended-prompts/preview')
    assert.ok(promptsCall)
    assert.equal(promptsCall.method, 'POST')
    assert.deepEqual(promptsCall.body, {
      recommended_prompts_mode: 'ai',
      recommended_prompts: [],
      recommended_prompts_prompt: '建議三個問題',
      recommended_prompts_count: 2,
      recommended_prompts_max_chars: 20,
      recommended_prompts_use_kb: true,
      locale: 'en-US'
    })
    assert.deepEqual(promptsRes.items, ['今天有哪些主題導覽？', '展區與休息區在哪裡？'])
    assert.equal(promptsRes.used_kb, true)
    assert.deepEqual(promptsRes.kb_names, ['展場導覽手冊'])
    assert.equal(settings.previewingRecommendedPrompts.value, false)
    // Must not mutate saved config
    assert.equal(settings.runtime.stage.recommended_prompts_mode, 'scripts')
    assert.deepEqual(settings.runtime.stage.recommended_prompts, [])
  })
})

test('preview errors preserve draft and saved state cleanly', async () => {
  await withMockedApi(async ({ settings, setWelcomePreviewResponse, setPromptsPreviewResponse }) => {
    settings.selectedWelcomeMode.value = 'ai'
    settings.selectedWelcomePrompt.value = '保留這段歡迎詞草稿'
    settings.selectedWelcomeText.value = '原有固定歡迎詞'
    setWelcomePreviewResponse({
      ok: false,
      status: 502,
      payload: { code: -1, msg: 'AI 歡迎詞生成逾時，請稍後重試' }
    })

    await assert.rejects(settings.previewStageWelcome('zh-TW'), /逾時/)
    assert.equal(settings.welcomePreviewError.value, 'AI 歡迎詞生成逾時，請稍後重試')
    assert.equal(settings.previewingWelcome.value, false)
    assert.equal(settings.selectedWelcomePrompt.value, '保留這段歡迎詞草稿')
    assert.equal(settings.selectedWelcomeText.value, '原有固定歡迎詞')
    assert.equal(settings.runtime.stage.welcome_text, '')

    settings.selectedRecommendedPromptsMode.value = 'ai'
    settings.selectedRecommendedPromptsPrompt.value = '保留這段提問草稿'
    settings.selectedRecommendedPrompts.value = ['原有固定問題']
    setPromptsPreviewResponse({
      ok: false,
      status: 502,
      payload: { code: -1, msg: 'AI 推薦提問生成失敗，請確認 LLM 服務是否正常' }
    })

    await assert.rejects(settings.previewRecommendedPrompts('zh-TW'), /生成失敗/)
    assert.equal(settings.recommendedPromptsPreviewError.value, 'AI 推薦提問生成失敗，請確認 LLM 服務是否正常')
    assert.equal(settings.previewingRecommendedPrompts.value, false)
    assert.equal(settings.selectedRecommendedPromptsPrompt.value, '保留這段提問草稿')
    assert.deepEqual(settings.selectedRecommendedPrompts.value, ['原有固定問題'])
    assert.deepEqual(settings.runtime.stage.recommended_prompts, [])
  })
})

test('promote-to-fixed actions copy preview into fixed mode without saving', async () => {
  await withMockedApi(async ({ settings }) => {
    settings.selectedWelcomeMode.value = 'ai'
    settings.selectedWelcomePrompt.value = '歡迎訪客'
    await settings.previewStageWelcome('zh-TW')
    assert.equal(settings.promoteWelcomePreviewToFixed(), true)
    assert.equal(settings.selectedWelcomeMode.value, 'scripts')
    assert.equal(settings.selectedWelcomeText.value, '你好！我是 Nova 展場導覽助理，歡迎跟我對話。')
    assert.equal(settings.runtime.stage.welcome_text, '')

    settings.selectedRecommendedPromptsMode.value = 'ai'
    settings.selectedRecommendedPromptsPrompt.value = '產生提問'
    await settings.previewRecommendedPrompts('zh-TW')
    assert.equal(settings.promoteRecommendedPromptsPreviewToFixed(), true)
    assert.equal(settings.selectedRecommendedPromptsMode.value, 'scripts')
    assert.deepEqual(settings.selectedRecommendedPrompts.value, ['今天有哪些主題導覽？', '展區與休息區在哪裡？'])
    assert.deepEqual(settings.runtime.stage.recommended_prompts, [])
  })
})

test('applyStageSettings persists all 9 new AI greeting fields including false use_kb', async () => {
  await withMockedApi(async ({ settings, calls }) => {
    settings.selectedWelcomeMode.value = 'ai'
    settings.selectedWelcomePrompt.value = '  歡迎來到 Nova 展區  '
    settings.selectedWelcomeMinChars.value = 12
    settings.selectedWelcomeMaxChars.value = 48
    settings.selectedWelcomeSpeak.value = true
    settings.selectedRecommendedPromptsMode.value = 'ai'
    settings.selectedRecommendedPromptsPrompt.value = '  請產生簡短導覽問題  '
    settings.selectedRecommendedPromptsCount.value = 3
    settings.selectedRecommendedPromptsMaxChars.value = 20
    settings.selectedRecommendedPromptsUseKb.value = false

    await settings.applyStageSettings()
    const saveCall = calls.find((c) => c.url === '/api/stage' && c.method === 'POST')
    assert.ok(saveCall)
    assert.equal(saveCall.body.welcome_mode, 'ai')
    assert.equal(saveCall.body.welcome_prompt, '歡迎來到 Nova 展區')
    assert.equal(saveCall.body.welcome_min_chars, 12)
    assert.equal(saveCall.body.welcome_max_chars, 48)
    assert.equal(saveCall.body.welcome_speak, true)
    assert.equal(saveCall.body.recommended_prompts_mode, 'ai')
    assert.equal(saveCall.body.recommended_prompts_prompt, '請產生簡短導覽問題')
    assert.equal(saveCall.body.recommended_prompts_count, 3)
    assert.equal(saveCall.body.recommended_prompts_max_chars, 20)
    assert.equal(saveCall.body.recommended_prompts_use_kb, false)

    assert.equal(settings.runtime.stage.welcome_mode, 'ai')
    assert.equal(settings.runtime.stage.recommended_prompts_use_kb, false)
    assert.equal(settings.stageDirty.value, false)
  })
})

test('GreetingSettingsTab.vue implements Variant A glass UI with preserved IDs and zero unsafe HTML sinks', () => {
  // Preserved IDs required by existing UX tests
  assert.match(greetingTab, /id="stage-welcome-text"/)
  assert.match(greetingTab, /id="stage-welcome-speak"/)
  assert.match(greetingTab, /:id="`stage-recommended-prompt-\$\{index\}`"/)
  assert.match(greetingTab, /id="stage-add-recommended-prompt"/)

  // Dual-mode controls and Variant A copy
  assert.match(greetingTab, /固定預寫文案/)
  assert.match(greetingTab, /AI 自動生成（Prompt）/)
  assert.match(greetingTab, /固定預寫提問/)
  assert.match(greetingTab, /參考本角色已綁定知識庫標題與前段摘要（上限 1,500 字元）/)
  assert.match(greetingTab, /預覽草稿/)
  assert.match(greetingTab, /轉為固定文案編輯/)
  assert.match(greetingTab, /轉為固定提問編輯/)
  assert.match(greetingTab, /即時 9:16 舞台預覽/)
  assert.match(greetingTab, /套用歡迎詞與提問/)

  // Locale selectors
  assert.match(greetingTab, /zh-TW/)
  assert.match(greetingTab, /en-US/)
  assert.match(greetingTab, /ja-JP/)
  assert.match(greetingTab, /ko-KR/)

  // Variant A responsive 2-column grid with sticky preview and single floating pill footer
  assert.match(greetingTab, /minmax\(0,\s*1fr\)\s+316px/)
  assert.match(greetingTab, /@media\s*\(max-width:\s*1080px\)/)
  assert.match(greetingTab, /position:\s*sticky/)
  assert.match(greetingTab, /greeting-save-bar/)

  // Disabled when invalid or saving
  assert.match(greetingTab, /:disabled="applyingStage \|\| stageGreetingInvalid"/)

  // Zero unsafe HTML sinks
  assert.doesNotMatch(greetingTab, /v-html/)
  assert.doesNotMatch(greetingTab, /\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b/)
})
