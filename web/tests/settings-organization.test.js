// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import test from 'node:test'
import assert from 'node:assert/strict'
import { h } from 'vue'
import { loadComponent, mount, all, button, textContent, settle, stubGlobals } from './helpers/componentHarness.js'
import { useRuntimeSettings } from '../src/composables/useRuntimeSettings.js'

const saves = []
const Profiles = { default: { emits: ['open-knowledge-workbench'], setup: (_, { emit }) => () => h('div', [
  '數位人設定檔',
  h('button', { type: 'button', onClick: () => emit('open-knowledge-workbench') }, '前往知識庫工作台')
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
}
const VisitorCard = await loadComponent(new URL('../src/components/settings/SettingsVisitorCard.vue', import.meta.url), cardStubs)
const VadCard = await loadComponent(new URL('../src/components/settings/SettingsVadCard.vue', import.meta.url), cardStubs)
const SttCard = await loadComponent(new URL('../src/components/settings/SettingsSttCard.vue', import.meta.url), cardStubs)
// The real tab bodies and footer; their trash and apply actions come from the panel, so only
// the shared settings state and the recycle bin (stubbed like the panel's) are wired here.
const tabStubs = { ...cardStubs, './SettingsRecycleBin.vue': { default: { props: ['title', 'rows', 'labelKey', 'busy', 'purgeable'], emits: ['restore', 'purge'], setup: () => () => h('div') } } }
const AvatarTab = await loadComponent(new URL('../src/components/settings/SettingsAvatarTab.vue', import.meta.url), tabStubs)
const StageAskCard = await loadComponent(new URL('../src/components/settings/SettingsStageAskCard.vue', import.meta.url), {
  ...cardStubs, '../../stage/stageAsk.js': await import('../src/stage/stageAsk.js')
})
const StageTab = await loadComponent(new URL('../src/components/settings/SettingsStageTab.vue', import.meta.url), { ...tabStubs, './SettingsStageAskCard.vue': { default: StageAskCard } })
const ExperienceTab = await loadComponent(new URL('../src/components/settings/SettingsExperienceTab.vue', import.meta.url), cardStubs)
const MouthQuality = await loadComponent(new URL('../src/components/settings/SettingsMouthQuality.vue', import.meta.url), cardStubs)
const Footer = await loadComponent(new URL('../src/components/settings/SettingsFooter.vue', import.meta.url))
const Panel = await loadComponent(new URL('../src/components/SettingsPanel.vue', import.meta.url), {
  './ConversationComposer.vue': { default: { setup: () => () => h('div', '舞台文字輸入預覽') } },
  './AvatarProfiles.vue': Profiles,
  './KnowledgeWorkbench.vue': { default: { props: ['active'], emits: ['status-updated', 'notification'], setup: () => () => h('div', '知識庫工作台元件') } },
  './RoleComposition.vue': { default: { setup: (_, { expose }) => { expose({ dirtyCount: 2 }); return () => h('div', '角色組合與交接編輯器') } } },
  './IdleGreetingSettings.vue': { default: { setup: () => () => h('div', '閒置招呼獨立設定頁') } },
  './settings/SettingsStagePreview.vue': { default: StagePreview },
  './settings/SettingsSystemStatus.vue': { default: SystemStatus },
  './settings/SettingsVisitorCard.vue': { default: VisitorCard },
  './settings/SettingsVadCard.vue': { default: VadCard },
  './settings/SettingsSttCard.vue': { default: SttCard },
  './settings/SettingsAvatarTab.vue': { default: AvatarTab },
  './settings/SettingsStageTab.vue': { default: StageTab },
  './settings/SettingsMouthQuality.vue': { default: MouthQuality },
  './settings/SettingsExperienceTab.vue': { default: ExperienceTab },
  './settings/SettingsFooter.vue': { default: Footer },
  './settings/SettingsConfirmDialog.vue': { default: { props: ['open', 'title', 'message', 'danger'], emits: ['confirm', 'cancel'], setup: () => () => h('div') } },
  './settings/SettingsRecycleBin.vue': { default: { props: ['title', 'rows', 'labelKey', 'busy', 'purgeable'], emits: ['restore', 'purge'], setup: () => () => h('div') } },
  '../composables/useRuntimeSettings': { useRuntimeSettings: () => ({ ...useRuntimeSettings(),
    loadRuntimeSettings: async () => {},
    loadBackgrounds: async () => {}, loadArchivedCharacters: async () => {},
    applyStageSettings: async () => { saves.push('stage') },
    applyVisitorSettings: async () => { saves.push('interaction') },
    applyVadSettings: async () => { saves.push('vad'); return {} },
    applySttSettings: async () => { saves.push('stt'); return {} }
  }) }
})

function stubPanelGlobals(fetch = async () => ({ ok: true, json: async () => ({ code: 0, data: {} }) })) {
  return stubGlobals({ window: { ResizeObserver: null }, localStorage: { getItem: () => null, setItem() {} }, fetch })
}

test('設定導覽直接提供閒置招呼；訪客互動是數位人設定的第三個分頁，排版頁只含視覺設定', async t => {
  const restore = stubPanelGlobals()
  const view = mount(Panel, { initialTab: 'stage' })
  t.after(() => { view.unmount(); restore() })
  await settle()
  assert.ok(button(view.root, '閒置招呼'), '側欄應有可直接找到的閒置招呼入口')
  const rail = all(view.root, node => node.props.class === 'rail-nav-list')[0]
  assert.deepEqual(all(rail, node => node.type === 'button').map(node => node.props.id), [
    'railTab-roles', 'railTab-knowledge', 'railTab-greeting', 'railTab-avatar', 'railTab-stage', 'railTab-experience'])
  assert.doesNotMatch(textContent(view.root), /對話記憶與語系|調整保留上限與語音/)
  assert.equal(all(view.root, node => node.props.id === 'catPanel-conversation').length, 0)
  assert.ok(!button(rail, '訪客互動'), '訪客互動與語音不在左側選單')
  // 知識庫與檢索 is its own category and opens its workbench on first visit without page-save footer.
  assert.doesNotMatch(textContent(all(view.root, node => node.props.id === 'catPanel-knowledge')[0]), /知識庫工作台元件/, '尚未造訪時不載入知識庫工作台')
  await all(rail, node => node.props.id === 'railTab-knowledge')[0].props.onClick()
  await settle()
  assert.match(textContent(all(view.root, node => node.props.id === 'catPanel-knowledge')[0]), /知識庫工作台元件/)
  assert.equal(all(view.root, node => node.type === 'footer')[0].style.display, 'none')
  await all(rail, node => node.props.id === 'railTab-roles')[0].props.onClick()
  await settle()
  await button(view.root, '前往知識庫工作台').props.onClick()
  await settle()
  assert.equal(all(rail, node => node.props.id === 'railTab-knowledge')[0].props['aria-selected'], true, '數位人設定檔可一鍵切換至知識庫與檢索分頁')
  const layout = all(view.root, node => node.props.id === 'settings-panel-stage')[0]
  assert.doesNotMatch(textContent(layout), /閒置招呼|招呼間隔|訪客對話重置/)
  assert.match(textContent(layout), /字幕|背景|看板/)
  const interaction = all(view.root, node => node.props.id === 'catPanel-interaction')[0]
  assert.match(textContent(interaction), /訪客對話重置/)
  assert.match(textContent(interaction), /收音/)
  await button(view.root, '閒置招呼').props.onClick()
  await settle()
  assert.equal(button(view.root, '閒置招呼').props['aria-selected'], true)
  assert.match(textContent(all(view.root, node => node.props.id === 'catPanel-greeting')[0]), /閒置招呼獨立設定頁/)
  assert.equal(layout.style.display, 'none')
})


test('儲存排版頁只套用本頁，不提交訪客設定且不離開目前頁面', async t => {
  const restore = stubPanelGlobals()
  const settings = useRuntimeSettings()
  const old = { boardX: settings.selectedBoardX.value, reset: settings.selectedVisitorResetSeconds.value, threshold: settings.vadDraft.threshold }
  settings.selectedBoardX.value = 55
  settings.selectedVisitorResetSeconds.value = 120
  settings.vadDraft.threshold = .8
  const view = mount(Panel, { initialTab: 'stage' })
  t.after(() => {
    view.unmount(); restore()
    settings.selectedBoardX.value = old.boardX; settings.selectedVisitorResetSeconds.value = old.reset; settings.vadDraft.threshold = old.threshold
  })
  await settle()
  saves.length = 0
  await button(view.root, '儲存並套用本頁設定').props.onClick()
  await settle()
  assert.deepEqual(saves, ['stage'])
  assert.equal(button(view.root, '舞台與看板排版').props['aria-selected'], true)
  assert.equal(settings.selectedVisitorResetSeconds.value, 120)
})

test('數位人、AI 與知識設定分成三個分頁，方向鍵切換，組合分頁顯示未儲存數', async t => {
  const previousDocument = globalThis.document
  const restore = stubPanelGlobals()
  // Keyboard focus follows the selected tab.
  const focused = []
  globalThis.document = { activeElement: null, getElementById: id => ({ focus: () => focused.push(id) }) }
  const view = mount(Panel, { initialTab: 'roles' })
  t.after(() => { view.unmount(); restore(); globalThis.document = previousDocument })
  await settle()
  const segments = () => all(view.root, node => node.props.class === 'role-segs')[0]
  const tabs = () => all(segments(), node => node.props.role === 'tab')
  // Comment nodes stand in for v-if branches that are not rendered.
  const visibleText = node => all(node, n => n.type === '#text').map(n => n.text).join('').trim()
  assert.deepEqual(tabs().map(visibleText), ['數位人設定檔', '角色組合與交接', '訪客互動與語音'])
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
  assert.equal(button(view.root, '訪客互動與語音').props['aria-selected'], true)
  assert.equal(button(view.root, '數位人、AI 與知識設定').props['aria-selected'], true, '仍在同一個左側分類')
  assert.match(textContent(panel('catPanel-interaction')), /訪客對話重置/)
  tabs()[2].props.onKeydown({ key: 'ArrowRight', preventDefault() {} })
  await settle()
  assert.equal(tabs()[0].props['aria-selected'], true, '方向鍵循環')
  assert.deepEqual(focused, ['roleSegTab-compose', 'roleSegTab-interaction', 'roleSegTab-profiles'])
})

test('最小靜音判定時間滑桿編輯 min_silence_ms，可選 192 ms（6 個 32 ms 幀）並顯示目前值', async t => {
  const restore = stubPanelGlobals()
  const settings = useRuntimeSettings()
  const old = settings.vadDraft.min_silence_ms
  settings.vadDraft.min_silence_ms = 192
  const view = mount(Panel, { initialTab: 'interaction' })
  t.after(() => {
    view.unmount(); restore()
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
  const restore = stubPanelGlobals()
  const settings = useRuntimeSettings()
  const old = { stt: { ...settings.speech.stt }, draft: { ...settings.sttDraft } }
  Object.assign(settings.speech.stt, { type: 'whisper', model_size: 'small', engines: [
    { id: 'whisper', label: 'faster-whisper', available: true, models: ['small', 'turbo'] },
    { id: 'nano', label: '新的中英辨識', available: true, models: ['nano-v1'] }
  ] })
  Object.assign(settings.sttDraft, { type: 'whisper', model_size: 'small' })
  const view = mount(Panel, { initialTab: 'interaction' })
  t.after(() => {
    view.unmount(); restore()
    Object.assign(settings.speech.stt, old.stt); Object.assign(settings.sttDraft, old.draft)
  })
  await settle()
  assert.ok(!button(view.root, '語音辨識與合成'), '全域語音頁已移除')
  assert.equal(all(view.root, node => node.props.id === 'catPanel-voice').length, 0)
  assert.equal(button(view.root, '訪客互動與語音').props['aria-selected'], true)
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

test('Avatar模型顯示人物素材管理、MuseTalk 權重、推論畫質與素材製作', async t => {
  const restore = stubPanelGlobals()
  const view = mount(Panel, { initialTab: 'avatar' })
  t.after(() => { view.unmount(); restore() })
  await settle()
  const navigation = all(view.root, node => node.props['aria-label'] === 'Avatar模型')[0]
  assert.deepEqual(all(navigation, node => node.type === 'button').map(textContent),
    ['人物素材管理', 'MuseTalk 權重', 'MuseTalk 推論畫質', 'MuseTalk 素材製作'])
  button(view.root, 'MuseTalk 素材製作').props.onClick()
  await settle()
  assert.equal(button(view.root, 'MuseTalk 素材製作').props['aria-pressed'], true)
})

test('每個設定頁只有頁尾一個儲存按鈕；系統偏好隨變更儲存，沒有儲存按鈕', async t => {
  const restore = stubPanelGlobals()
  t.after(restore)
  for (const [tab, panelId, count] of [['stage', 'settings-panel-stage', 1], ['interaction', 'catPanel-interaction', 1], ['experience', 'catPanel-experience', 0]]) {
    const view = mount(Panel, { initialTab: tab })
    await settle()
    const inside = all(view.root, node => node.props.id === panelId)[0]
    assert.equal(all(inside, node => node.type === 'button' && /^\s*(儲存|套用)/.test(textContent(node))).length, 0, tab)
    assert.equal(all(view.root, node => node.type === 'button' && textContent(node).includes('儲存並套用本頁設定')).length, count, tab)
    view.unmount()
  }
})

test('推論畫質只改所選設定檔的 mouth_quality，儲存後套用；設定檔頁有草稿時不送出', async t => {
  const profile = (id, name) => ({ id, name, engine: 'musetalk', avatar_id: 'a' })
  let library = { revision: 5, profiles_revision: 3, composition: { main: { profile_id: 'main' }, members: [] },
    profiles: [profile('main', '接待員'), profile('weather', '氣象員')] }
  const writes = [], notes = []
  const restore = stubPanelGlobals(async (path, options = {}) => {
    if (options.method === 'PUT') {
      const body = JSON.parse(options.body); writes.push(body)
      library = { ...library, profiles: body.profiles, revision: 6, profiles_revision: 4 }
    }
    if (path.endsWith('/apply')) writes.push('apply')
    return { ok: true, json: async () => ({ code: 0, library, runtime: { profiles_applied: true, active_revision: writes.includes('apply') ? 6 : 5 } }) }
  })
  const { useRoles } = await import('../src/composables/useRoles.js')
  await useRoles().roleRequest()
  const view = mount(MouthQuality, { profilesDirty: false, onNotification: message => notes.push(message) })
  t.after(() => { view.unmount(); restore(); useRoles().roleLibrary.value = null })
  await settle()
  const save = () => button(view.root, '儲存並套用')
  assert.equal(save().props.disabled, true, '沒有修改時不能儲存')
  all(view.root, n => n.props.id === 'quality-profile')[0].props['onUpdate:modelValue']('weather')
  await settle()
  all(view.root, n => n.props.id === 'quality-sharpen')[0].props.onInput({ target: { valueAsNumber: 1.2 } })
  view.props.profilesDirty = true
  await settle()
  assert.equal(save().props.disabled, true)
  view.props.profilesDirty = false
  await settle()
  await save().props.onClick()
  await settle()
  assert.equal(writes[0].expected_profiles_revision, 3)
  assert.deepEqual(writes[0].profiles.map(p => p.mouth_quality), [undefined, { paste_interpolation: 'lanczos', mouth_sharpen: 1.2 }])
  assert.equal(writes[1], 'apply')
  assert.match(notes[0], /推論畫質已儲存/)
  assert.equal(save().props.disabled, true)
})

test('點圖提問可新增、切換與刪除版本，未填完時不能儲存', async t => {
  const restore = stubPanelGlobals()
  const { askDraft, askError } = useRuntimeSettings()
  const { assignAskSets, stageDirty } = await import('../src/settings/stage.js')
  const items = ['一', '二', '三', '四'].map(question => ({ icon: 'pool', color: '#168a93', question }))
  assignAskSets({ ask_set: 0, ask_sets: [{ name: '飯店', items }] })
  const view = mount(StageAskCard)
  t.after(() => { view.unmount(); restore(); assignAskSets({ ask_set: 0, ask_sets: [] }) })
  await settle()
  assert.equal(button(view.root, '刪除版本').props.disabled, true, 'the only version stays')
  button(view.root, '新增版本').props.onClick()
  await settle()
  assert.deepEqual([askDraft.active, askDraft.sets.map(set => set.name)], [1, ['飯店', '飯店 複本']])
  assert.equal(stageDirty.value, true)
  askDraft.sets[1].items[0].question = ' '
  assert.match(askError.value, /四個問句都要填寫/)
  assert.equal(askDraft.sets[0].items[0].question, '一', 'the copy is independent')
  button(view.root, '刪除版本').props.onClick()
  await settle()
  assert.deepEqual([askDraft.active, askDraft.sets.length, askError.value], [0, 1, ''])
})
