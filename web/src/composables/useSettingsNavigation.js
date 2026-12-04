// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Tab, segment and keyboard navigation state of the settings center. Pure view
// state: the data layer lives in src/settings/.
import { computed, nextTick, ref } from 'vue'

export function useSettingsNavigation({ initialTab, t, settingsContentRef }) {
  // 訪客互動與語音辨識 is the third segment of the roles page; 'interaction' still opens it.
  const activeSettingsTab = ref(['ai', 'rag', 'roles', 'interaction'].includes(initialTab) ? 'roles' : initialTab || 'roles')
  const roleSegment = ref(initialTab === 'interaction' ? 'interaction' : 'profiles')
  const composeVisited = ref(false)
  const roleSegments = [
    { id: 'profiles', icon: 'bi bi-person-badge', label: '數位人設定檔', panel: 'roleSeg-profiles' },
    { id: 'compose', icon: 'bi bi-diagram-3', label: '角色組合與交接', panel: 'roleSeg-compose' },
    { id: 'interaction', icon: 'bi bi-mic', label: '訪客互動與語音辨識', panel: 'catPanel-interaction' }
  ]
  // What the footer saves: the interaction segment keeps its own page actions.
  const activePage = computed(() => activeSettingsTab.value === 'roles' && roleSegment.value === 'interaction' ? 'interaction' : activeSettingsTab.value)
  const knowledgeVisited = ref(initialTab === 'knowledge')
  const greetingVisited = ref(initialTab === 'greeting')
  const trainingVisited = ref(initialTab === 'voiceTraining')
  const roleInitialSection = ref(initialTab === 'rag' ? 'rag' : initialTab === 'ai' ? 'model' : 'identity')

  const settingsTabs = computed(() => [
    { id: 'conversation', icon: 'bi bi-chat-square-text', label: '對話記憶與語系' },
    { id: 'roles', icon: 'bi bi-people-fill', label: '數位人、AI 與知識設定' },
    { id: 'knowledge', icon: 'bi bi-database-fill-gear', label: '知識庫與檢索' },
    { id: 'greeting', icon: 'bi bi-chat-heart', label: '閒置招呼' },
    { id: 'avatar', icon: 'bi bi-person-video3', label: '數位人與畫質' },
    { id: 'voiceTraining', icon: 'bi bi-soundwave', label: t('settings.voiceTraining.tab') },
    { id: 'stage', icon: 'bi bi-badge-cc-fill', label: '舞台與看板排版' },
    { id: 'experience', icon: 'bi bi-palette-fill', label: '系統偏好與自訂' }
  ])

  const selectRoleSegment = (segment) => {
    roleSegment.value = segment
    if (segment === 'compose') composeVisited.value = true
  }

  const handleSegmentKeydown = (event, currentIndex) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
    if (!step) return
    event.preventDefault()
    const next = roleSegments[(currentIndex + step + roleSegments.length) % roleSegments.length].id
    selectRoleSegment(next)
    nextTick(() => globalThis.document?.getElementById(`roleSegTab-${next}`)?.focus())
  }

  const selectSettingsTab = (tabId) => {
    if (tabId === 'knowledge') knowledgeVisited.value = true
    if (tabId === 'greeting') greetingVisited.value = true
    if (tabId === 'voiceTraining') trainingVisited.value = true
    if (tabId === 'interaction') {
      selectRoleSegment('interaction')
      tabId = 'roles'
    }
    if (tabId === 'ai' || tabId === 'rag') {
      roleInitialSection.value = tabId === 'rag' ? 'rag' : 'model'
      selectRoleSegment('profiles')
      tabId = 'roles'
    }
    activeSettingsTab.value = tabId
    if (settingsContentRef.value) settingsContentRef.value.scrollTop = 0
  }

  const handleTabKeydown = (event, currentIndex) => {
    const lastIndex = settingsTabs.value.length - 1
    let nextIndex = currentIndex
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
      nextIndex = currentIndex === lastIndex ? 0 : currentIndex + 1
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
      nextIndex = currentIndex === 0 ? lastIndex : currentIndex - 1
    } else {
      return
    }
    event.preventDefault()
    const nextId = settingsTabs.value[nextIndex].id
    selectSettingsTab(nextId)
    // Roving tabindex: keyboard focus follows the selected tab.
    nextTick(() => globalThis.document?.getElementById(`railTab-${nextId}`)?.focus())
  }

  // A trained voice model is chosen in a digital-human profile: open the profile list.
  const openProfilesForVoice = () => {
    selectSettingsTab('roles')
    selectRoleSegment('profiles')
  }

  const openGoogleQuotaSettings = () => {
    selectSettingsTab('interaction')
    nextTick(() => {
      globalThis.document?.getElementById?.('googleTtsQuotaCard')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
    })
  }

  return {
    activeSettingsTab,
    roleSegment,
    composeVisited,
    roleSegments,
    activePage,
    knowledgeVisited,
    greetingVisited,
    trainingVisited,
    roleInitialSection,
    settingsTabs,
    selectRoleSegment,
    handleSegmentKeydown,
    selectSettingsTab,
    handleTabKeydown,
    openProfilesForVoice,
    openGoogleQuotaSettings
  }
}
