// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const saves = []
const Profiles = { default: { emits: ['open-knowledge-workbench', 'open-google-quota'], setup: (_, { emit }) => () => h('div', [
  '數位人設定檔',
  h('button', { type: 'button', onClick: () => emit('open-knowledge-workbench') }, '前往知識庫工作台'),
  h('button', { type: 'button', onClick: () => emit('open-google-quota') }, '前往管理額度護欄')
]) } }
// The real status list, loaded the way the panel's own imports are, so the rail rows stay covered.
const SystemStatus = await loadComponent(new URL('../src/components/settings/SettingsSystemStatus.vue', import.meta.url), {
  '../../composables/useRuntimeSettings': { useRuntimeSettings },
  '../../systemStatus.js': await import('../src/systemStatus.js')
})
// The real stage preview; its composer is stubbed like the panel's other heavy children.
const StagePreview = await loadComponent(new URL('../src/components/settings/SettingsStagePreview.vue', import.meta.url), {
  '../ConversationComposer.vue': { default: { setup: () => () => h('div', '舞台文字輸入預覽') } },
  '../../composables/useRuntimeSettings': { useRuntimeSettings },
  '../../conversationAttachments.js': await import('../src/conversationAttachments.js'),
  '../../stage/scenePreview.js': await import('../src/stage/scenePreview.js'),
  '../../stage/stageBoardLayout.js': await import('../src/stage/stageBoardLayout.js')
})
// The real interaction cards; they read the same settings singleton as the panel and emit `apply`.
const cardStubs = {
  '../../composables/useRuntimeSettings': { useRuntimeSettings },
  '../../composables/useI18n': { useI18n: () => ({ t: key => key, setLocale() {} }) }
}
const VisitorCard = await loadComponent(new URL('../src/components/settings/SettingsVisitorCard.vue', import.meta.url), cardStubs)
const VadCard = await loadComponent(new URL('../src/components/settings/SettingsVadCard.vue', import.meta.url), cardStubs)
const SttCard = await loadComponent(new URL('../src/components/settings/SettingsSttCard.vue', import.meta.url), cardStubs)
// The real tab bodies and footer; their trash and apply actions come from the panel, so only
// the shared settings state and the recycle bin (stubbed like the panel's) are wired here.
const tabStubs = { ...cardStubs, './SettingsRecycleBin.vue': { default: { props: ['title', 'rows', 'labelKey', 'busy', 'purgeable'], emits: ['restore', 'purge'], setup: () => () => h('div') } } }
const AvatarTab = await loadComponent(new URL('../src/components/settings/SettingsAvatarTab.vue', import.meta.url), tabStubs)
const StageTab = await loadComponent(new URL('../src/components/settings/SettingsStageTab.vue', import.meta.url), tabStubs)
const ExperienceTab = await loadComponent(new URL('../src/components/settings/SettingsExperienceTab.vue', import.meta.url), cardStubs)
const Footer = await loadComponent(new URL('../src/components/settings/SettingsFooter.vue', import.meta.url))
const Panel = await loadComponent(new URL('../src/components/SettingsPanel.vue', import.meta.url), {
  './ConversationComposer.vue': { default: { setup: () => () => h('div', '舞台文字輸入預覽') } },
  './ConversationPanel.vue': { default: { props: ['sessionId'], emits: ['session-summary'], setup: (props, { emit }) => {
    emit('session-summary', { sessionId: props.sessionId, locale: 'en-US' })
    return () => h('div', `對話記憶設定 #${props.sessionId}`)
  } } },
  './AvatarProfiles.vue': Profiles,
  './KnowledgeWorkbench.vue': { default: { props: ['active'], emits: ['status-updated', 'notification'], setup: () => () => h('div', '知識庫工作台元件') } },
  './RoleComposition.vue': { default: { setup: (_, { expose }) => { expose({ dirtyCount: 2 }); return () => h('div', '角色組合與交接編輯器') } } },
  './IdleGreetingSettings.vue': { default: { setup: () => () => h('div', '閒置招呼獨立設定頁') } },
  './GoogleTtsQuotaCard.vue': { default: { setup: () => () => h('div', '雲端語音額度護欄') } },
  './settings/SettingsStagePreview.vue': { default: StagePreview },
  './settings/SettingsSystemStatus.vue': { default: SystemStatus },
  './settings/SettingsVisitorCard.vue': { default: VisitorCard },
  './settings/SettingsVadCard.vue': { default: VadCard },
  './settings/SettingsSttCard.vue': { default: SttCard },
  './settings/SettingsAvatarTab.vue': { default: AvatarTab },
  './settings/SettingsStageTab.vue': { default: StageTab },
  './settings/SettingsExperienceTab.vue': { default: ExperienceTab },
  './settings/SettingsFooter.vue': { default: Footer },
  './settings/SettingsVoiceAndQuota.vue': { default: { emits: ['notification'], setup: () => () => [h('div', { id: 'googleTtsQuotaCard' }, '雲端語音額度護欄')] } },
  './settings/SettingsConfirmDialog.vue': { default: { props: ['open', 'title', 'message', 'danger'], emits: ['confirm', 'cancel'], setup: () => () => h('div') } },
  './settings/SettingsRecycleBin.vue': { default: { props: ['title', 'rows', 'labelKey', 'busy', 'purgeable'], emits: ['restore', 'purge'], setup: () => () => h('div') } },
  '../composables/useI18n': { useI18n: () => ({ t: key => key, setLocale() {} }) },
  '../composables/useRuntimeSettings': { useRuntimeSettings: () => ({ ...useRuntimeSettings(),
    loadRuntimeSettings: async () => {}, loadOllamaModels: async () => {},
    loadBackgrounds: async () => {}, loadArchivedCharacters: async () => {},
    applyStageSettings: async () => { saves.push('stage') },
    applyVisitorSettings: async () => { saves.push('interaction') },
    applyVadSettings: async () => { saves.push('vad'); return {} },
    applySttSettings: async () => { saves.push('stt'); return {} }
  }) }
})

test('設定導覽直接提供閒置招呼；訪客互動是數位人設定的第三個分頁，排版頁只含視覺設定', async t => {
  const oldWindow = globalThis.window, oldStorage = globalThis.localStorage, oldFetch = globalThis.fetch
  globalThis.window = { ResizeObserver: null }
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  const view = mount(Panel, { initialTab: 'stage' })
  t.after(() => { view.unmount(); globalThis.window = oldWindow; globalThis.localStorage = oldStorage; globalThis.fetch = oldFetch })
  await settle()
  assert.ok(button(view.root, '閒置招呼'), '側欄應有可直接找到的閒置招呼入口')
  const rail = all(view.root, node => node.props.class === 'rail-nav-list')[0]
  assert.deepEqual(all(rail, node => node.type === 'button').map(node => node.props.id), [
    'railTab-conversation', 'railTab-roles', 'railTab-knowledge', 'railTab-greeting', 'railTab-avatar', 'railTab-stage', 'railTab-experience'])
  assert.ok(!button(rail, '訪客互動'), '訪客互動與語音辨識不在左側選單')
  // 知識庫與檢索 is its own category and opens its workbench on first visit without page-save footer.
  assert.doesNotMatch(textContent(all(view.root, node => node.props.id === 'catPanel-knowledge')[0]), /知識庫工作台元件/, '尚未造訪時不載入知識庫工作台')
  await all(rail, node => node.props.id === 'railTab-knowledge')[0].props.onClick()
  await settle()
  assert.match(textContent(all(view.root, node => node.props.id === 'catPanel-knowledge')[0]), /知識庫工作台元件/)
  assert.equal(all(view.root, node => node.type === 'footer')[0].style.display, 'none')
  await all(rail, node => node.props.id === 'railTab-roles')[0].props.onClick()
  await settle()
  await button(view.root, '前往管理額度護欄').props.onClick()
  await settle()
  assert.equal(button(view.root, '訪客互動與語音辨識').props['aria-selected'], true, '數位人設定檔可一鍵切換至 Google Cloud TTS 額度護欄所在分頁')
  await button(view.root, '前往知識庫工作台').props.onClick()
  await settle()
  assert.equal(all(rail, node => node.props.id === 'railTab-knowledge')[0].props['aria-selected'], true, '數位人設定檔可一鍵切換至知識庫與檢索分頁')
  const layout = all(view.root, node => node.props.id === 'settings-panel-stage')[0]
  assert.doesNotMatch(textContent(layout), /閒置招呼|招呼間隔|訪客對話重置/)
  assert.match(textContent(layout), /字幕|背景|看板/)
  const interaction = all(view.root, node => node.props.id === 'catPanel-interaction')[0]
  assert.match(textContent(interaction), /訪客對話重置/)
  assert.match(textContent(interaction), /收音/)
  assert.match(textContent(interaction), /雲端語音額度護欄/, '設定頁掛載 Google Cloud TTS 額度護欄')
  await button(view.root, '閒置招呼').props.onClick()
  await settle()
  assert.equal(button(view.root, '閒置招呼').props['aria-selected'], true)
  assert.match(textContent(all(view.root, node => node.props.id === 'catPanel-greeting')[0]), /閒置招呼獨立設定頁/)
  assert.equal(layout.style.display, 'none')
})


test('儲存排版頁只套用本頁，不提交訪客設定且不離開目前頁面', async t => {
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch
  const storageDescriptor = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  globalThis.window = { ResizeObserver: null }
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => null, setItem() {} } })
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  const settings = useRuntimeSettings()
  const old = { captionX: settings.selectedCaptionX.value, reset: settings.selectedVisitorResetSeconds.value, threshold: settings.vadDraft.threshold }
  settings.selectedCaptionX.value = 55
  settings.selectedVisitorResetSeconds.value = 120
  settings.vadDraft.threshold = .8
  let closed = 0
  const view = mount(Panel, { initialTab: 'stage', onCloseSettings: () => { closed++ } })
  t.after(() => {
    view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch
    Object.defineProperty(globalThis, 'localStorage', storageDescriptor)
    settings.selectedCaptionX.value = old.captionX; settings.selectedVisitorResetSeconds.value = old.reset; settings.vadDraft.threshold = old.threshold
  })
  await settle()
  saves.length = 0
  await button(view.root, '儲存並套用本頁設定').props.onClick()
  await settle()
  assert.deepEqual(saves, ['stage'])
  assert.equal(closed, 0)
  assert.equal(button(view.root, '舞台與看板排版').props['aria-selected'], true)
  assert.equal(settings.selectedVisitorResetSeconds.value, 120)
})

test('對話設定分類沿用目前場次、轉送摘要，設定中心不再有返回控制台按鈕', async t => {
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch, previousStorage = globalThis.localStorage
  globalThis.window = { ResizeObserver: null }
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  const summaries = []
  let returned = 0
  const view = mount(Panel, { initialTab: 'conversation', sessionId: 7,
    onConversationSummary: value => summaries.push(value), onCloseSettings: () => returned++ })
  t.after(() => { view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch; globalThis.localStorage = previousStorage })
  await settle()
  assert.equal(button(view.root, '對話記憶與語系').props['aria-selected'], true)
  assert.match(textContent(all(view.root, node => node.props.id === 'catPanel-conversation')[0]), /對話記憶設定 #7/)
  assert.deepEqual(summaries, [{ sessionId: 7, locale: 'en-US' }])
  assert.equal(all(view.root, node => node.props.class === 'settings-fixed-footer')[0].style.display, 'none',
    '記憶與語系沿用自己的套用操作，不顯示其他分類的儲存鈕')
  assert.ok(!button(view.root, '返回控制台'), '回到控制台改用頂列的檢視切換')
  assert.equal(returned, 0)
})

test('數位人、AI 與知識設定分成三個分頁，方向鍵切換，組合分頁顯示未儲存數', async t => {
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch, previousStorage = globalThis.localStorage
  const previousDocument = globalThis.document
  globalThis.window = { ResizeObserver: null }
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  // Keyboard focus follows the selected tab.
  const focused = []
  globalThis.document = { activeElement: null, getElementById: id => ({ focus: () => focused.push(id) }) }
  const view = mount(Panel, { initialTab: 'roles' })
  t.after(() => {
    view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch; globalThis.localStorage = previousStorage
    globalThis.document = previousDocument
  })
  await settle()
  const segments = () => all(view.root, node => node.props.class === 'role-segs')[0]
  const tabs = () => all(segments(), node => node.props.role === 'tab')
  // Comment nodes stand in for v-if branches that are not rendered.
  const visibleText = node => all(node, n => n.type === '#text').map(n => n.text).join('').trim()
  assert.deepEqual(tabs().map(visibleText), ['數位人設定檔', '角色組合與交接', '訪客互動與語音辨識'])
  assert.deepEqual(tabs().map(node => node.props['aria-selected']), [true, false, false])
  const panel = id => all(view.root, node => node.props.id === id)[0]
  assert.match(textContent(panel('roleSeg-profiles')), /數位人設定檔/)
  assert.equal(visibleText(panel('roleSeg-compose')), '', '組合編輯器第一次開啟分頁時才載入')
  tabs()[0].props.onKeydown({ key: 'ArrowRight', preventDefault() {} })
  await settle()
  assert.deepEqual(tabs().map(node => node.props['aria-selected']), [false, true, false])
  assert.match(textContent(panel('roleSeg-compose')), /角色組合與交接編輯器/)
  assert.match(textContent(tabs()[1]), /2/, '組合分頁顯示未儲存的成員數')
  tabs()[1].props.onKeydown({ key: 'ArrowRight', preventDefault() {} })
  await settle()
  assert.equal(button(view.root, '訪客互動與語音辨識').props['aria-selected'], true)
  assert.equal(button(view.root, '數位人、AI 與知識設定').props['aria-selected'], true, '仍在同一個左側分類')
  assert.match(textContent(panel('catPanel-interaction')), /訪客對話重置/)
  tabs()[2].props.onKeydown({ key: 'ArrowRight', preventDefault() {} })
  await settle()
  assert.equal(tabs()[0].props['aria-selected'], true, '方向鍵循環')
  assert.deepEqual(focused, ['roleSegTab-compose', 'roleSegTab-interaction', 'roleSegTab-profiles'])
})

test('最小靜音判定時間滑桿編輯 min_silence_ms，可選 192 ms（6 個 32 ms 幀）並顯示目前值', async t => {
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch, previousStorage = globalThis.localStorage
  globalThis.window = { ResizeObserver: null }
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  const settings = useRuntimeSettings()
  const old = settings.vadDraft.min_silence_ms
  settings.vadDraft.min_silence_ms = 192
  const view = mount(Panel, { initialTab: 'interaction' })
  t.after(() => {
    view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch; globalThis.localStorage = previousStorage
    settings.vadDraft.min_silence_ms = old
  })
  await settle()
  const row = all(view.root, n => n.props.class === 'setting-form-row' && textContent(n).includes('最小靜音判定時間'))[0]
  const slider = all(row, n => n.type === 'input' && n.props.type === 'range')[0]
  const [min, max, step] = ['min', 'max', 'step'].map(key => Number(slider.props[key]))
  assert.ok(min >= 100 && max <= 3000, '刻度在伺服器接受的 100–3000 ms 內')
  assert.ok(min <= 192 && 192 <= max)
  assert.equal(step % 32, 0, '分段器以 32 ms 幀計算')
  assert.equal((192 - min) % step, 0, '192 ms 必須是可選刻度')
  assert.equal((max - min) % step, 0, '最大值也落在刻度上')
  assert.equal(slider.value, 192, '滑桿顯示目前的 min_silence_ms')
  assert.match(textContent(row), /192\s*ms/)
  slider.props['onUpdate:modelValue'](224)
  await settle()
  assert.equal(settings.vadDraft.min_silence_ms, 224)
  assert.equal('min_silence_duration_ms' in settings.vadDraft, false, '不可寫入伺服器不認得的欄位')
  assert.match(textContent(row), /224\s*ms/)
})

test('語音辨識併入訪客互動頁，依後端引擎資料呈現，且不再有全域語音合成設定', async t => {
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch, previousStorage = globalThis.localStorage
  globalThis.window = { ResizeObserver: null }
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })
  const settings = useRuntimeSettings()
  const old = { stt: { ...settings.speech.stt }, draft: { ...settings.sttDraft } }
  Object.assign(settings.speech.stt, { type: 'whisper', model_size: 'small', engines: [
    { id: 'whisper', label: 'faster-whisper', available: true, models: ['small', 'turbo'] },
    { id: 'nano', label: '新的中英辨識', available: true, models: ['nano-v1'] }
  ] })
  Object.assign(settings.sttDraft, { type: 'whisper', model_size: 'small' })
  const view = mount(Panel, { initialTab: 'interaction' })
  t.after(() => {
    view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch; globalThis.localStorage = previousStorage
    Object.assign(settings.speech.stt, old.stt); Object.assign(settings.sttDraft, old.draft)
  })
  await settle()
  assert.ok(!button(view.root, '語音辨識與合成'), '全域語音頁已移除')
  assert.equal(all(view.root, node => node.props.id === 'catPanel-voice').length, 0)
  assert.equal(button(view.root, '訪客互動與語音辨識').props['aria-selected'], true)
  const panel = () => all(view.root, node => node.props.id === 'catPanel-interaction')[0]
  assert.match(textContent(panel()), /語音辨識/)
  assert.doesNotMatch(textContent(panel()), /TTS|語音合成/)
  const engines = all(panel(), node => node.props.id === 'stt-engine')[0]
  assert.deepEqual(engines.options.map(textContent).map(s => s.trim()), ['faster-whisper', '新的中英辨識'])
  const models = () => all(panel(), node => node.props.id === 'stt-model-size')[0].options.map(textContent)
  assert.deepEqual(models(), ['small', 'turbo'])

  settings.sttDraft.type = 'nano'
  await settle()
  assert.deepEqual(models(), ['nano-v1'])

  saves.length = 0
  await button(view.root, '儲存並套用本頁設定').props.onClick()
  await settle()
  assert.ok(saves.includes('stt'), '本頁儲存會套用語音辨識草稿')
  assert.ok(!saves.includes('stage'))
})

test('角色訓練位於 Avatar模型內，展開才載入佇列並隱藏一般設定儲存鈕', async t => {
  const previousStorage = globalThis.localStorage
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  t.after(() => { globalThis.localStorage = previousStorage })
  const previousWindow = globalThis.window, previousFetch = globalThis.fetch
  globalThis.window = { ResizeObserver: null }
  let calls = 0
  globalThis.fetch = async url => {
    if (url === '/api/training') {
      calls++
      return { ok: true, json: async () => ({ jobs: [], avatars: [] }) }
    }
    return { ok: true, json: async () => ({ code: 0, data: { endpoints: [] } }) }
  }
  const view = mount(Panel, { initialTab: 'avatar' })
  t.after(() => { view.unmount(); globalThis.window = previousWindow; globalThis.fetch = previousFetch })
  await settle()
  assert.equal(calls, 0)
  assert.equal(button(view.root, '人物素材管理').props['aria-pressed'], true)
  button(view.root, 'MuseTalk 素材製作').props.onClick()
  await settle()
  assert.equal(calls, 0)
  assert.equal(button(view.root, 'MuseTalk 素材製作').props['aria-pressed'], true)
  button(view.root, 'FeatherTalk 角色訓練').props.onClick()
  await settle()
  assert.equal(calls, 1)
  assert.ok(button(view.root, '訓練佇列'))
  assert.ok(!button(view.root, '儲存並套用本頁設定'))
})
