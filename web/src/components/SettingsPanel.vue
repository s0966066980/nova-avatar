<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div class="settings-page-layout" id="settings-page-layout">

    <!-- 左側類別導覽軌 (Fixed Left Rail) -->
    <aside class="settings-sidebar-rail">
      <div class="rail-header">
        <div class="rail-title">
          <i class="bi bi-sliders2" style="color: var(--brand-light);"></i>
          <span>{{ t('settings.systemSettings') }}</span>
        </div>
        <div class="rail-desc">滿板雙欄視覺架構 · 所有選項一目了然</div>
      </div>
      <nav class="rail-nav-list" role="tablist" :aria-label="t('settings.tabs.label')">
        <button
          v-for="(tab, index) in settingsTabs"
          :key="tab.id"
          :id="`railTab-${tab.id}`"
          type="button"
          class="rail-nav-item"
          role="tab"
          :class="{ active: activeSettingsTab === tab.id }"
          :aria-selected="activeSettingsTab === tab.id"
          :aria-controls="`catPanel-${tab.id}`"
          :tabindex="activeSettingsTab === tab.id ? 0 : -1"
          @click="selectSettingsTab(tab.id)"
          @keydown="handleTabKeydown($event, index)"
        >
          <div class="rail-item-left">
            <i :class="tab.icon"></i>
            <span>{{ tab.label }}</span>
          </div>
          <span class="rail-item-badge" v-if="tab.badge">{{ tab.badge }}</span>
        </button>
      </nav>
    </aside>

    <!-- 右側主設定空間 -->
    <main class="settings-main-container">
      <div class="settings-content-scroll" ref="settingsContentRef">

        <div v-if="loadingSettings" class="runtime-state-banner" role="status">
          <i class="bi bi-arrow-repeat spin" aria-hidden="true"></i>
          <span>正在載入目前 Prompt、數位人與執行設定…</span>
        </div>
        <div v-else-if="settingsError" class="runtime-state-banner error" role="alert">
          <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
          <span>無法讀取目前設定：{{ settingsError }}</span>
          <button type="button" class="btn-retry" @click="loadRuntimePanel">重新載入</button>
        </div>

        <LlmSettingsTab
          :active="activeSettingsTab === 'ai'"
          @notification="forwardNotification"
        />

        <AvatarSettingsTab
          :active="activeSettingsTab === 'avatar'"
          :is-connected="isConnected"
          @notification="forwardNotification"
          @avatar-ready="emit('avatar-ready', $event)"
          @request-disconnect="emit('request-disconnect')"
          @request-confirm="openConfirm"
        />

        <StageSettingsTab
          :active="activeSettingsTab === 'stage'"
          @notification="forwardNotification"
          @request-confirm="openConfirm"
        />

        <GreetingSettingsTab
          :active="activeSettingsTab === 'greeting'"
          @notification="forwardNotification"
        />

        <SpeechSettingsTab
          :active="activeSettingsTab === 'voice'"
          :is-connected="isConnected"
          @notification="forwardNotification"
          @request-confirm="openConfirm"
        />

        <!-- ── 分類 5：知識庫檢索與工作台 ── -->
        <div
          v-show="activeSettingsTab === 'knowledge'"
          class="settings-category-panel unified-role-panel knowledge-hub-panel"
          id="catPanel-knowledge"
          role="tabpanel"
          aria-labelledby="railTab-knowledge"
        >
          <div class="knowledge-subtabs" role="tablist" aria-label="知識庫分頁">
            <button
              v-for="(tab, index) in knowledgeSubTabs"
              :key="tab.id"
              :id="`knowledgeSubTab-${tab.id}`"
              type="button"
              role="tab"
              class="knowledge-subtab-btn"
              :class="{ active: activeKnowledgeSubTab === tab.id }"
              :aria-selected="activeKnowledgeSubTab === tab.id"
              :aria-controls="`knowledgeSubPanel-${tab.id}`"
              :tabindex="activeKnowledgeSubTab === tab.id ? 0 : -1"
              @click="selectKnowledgeSubTab(tab.id)"
              @keydown="handleKnowledgeSubTabKeydown($event, index)"
            >
              <i :class="tab.icon" aria-hidden="true"></i>
              <span>{{ tab.label }}</span>
            </button>
          </div>

          <div
            v-show="activeKnowledgeSubTab === 'retrieval'"
            id="knowledgeSubPanel-retrieval"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="knowledgeSubTab-retrieval"
          >
            <KnowledgeSettings
              ref="knowledgeSettingsRef"
              :avatar-id="runtime.avatar.avatar_id"
              :active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'retrieval'"
            />
          </div>

          <div
            v-if="knowledgeWorkbenchVisited"
            v-show="activeKnowledgeSubTab === 'workbench'"
            id="knowledgeSubPanel-workbench"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="knowledgeSubTab-workbench"
          >
            <KnowledgeWorkbench
              ref="knowledgeWorkbenchRef"
              :active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'workbench'"
              @catalog-updated="refreshKnowledgeSettings"
              @notification="(msg, kind) => emit('notification', msg, kind)"
            />
          </div>
        </div>

        <SystemPrefsTab
          :active="activeSettingsTab === 'experience'"
          :settings="settings"
          :selected-theme-value="selectedThemeValue"
          @select-theme="selectTheme"
          @language-change="onLanguageChange"
        />

      </div>

      <!-- 滿板固定底部動作條 -->
      <footer class="settings-fixed-footer">
        <button type="button" class="btn-restore-gray" @click="requestResetSettings">
          <i class="bi bi-arrow-counterclockwise"></i> 還原所有預設
        </button>
        <div class="footer-right-actions">
          <span class="dirty-badge-text" id="dirtyIndicator" v-if="hasUnsavedChanges">
            <i class="bi bi-exclamation-circle-fill"></i> 有未儲存的變更
          </span>
          <button type="button" class="btn-apply-primary" @click="saveAndApplyFullSettings">
            <i class="bi bi-check-lg"></i> 儲存並套用設定
          </button>
        </div>
      </footer>
    </main>

    <!-- 確認對話方塊 -->
    <transition name="fade">
      <div v-if="confirmKind" class="confirm-dialog-overlay" @click="confirmKind = ''">
        <div class="confirm-dialog" @click.stop role="dialog" aria-modal="true">
          <div class="confirm-header">
            <i class="bi bi-exclamation-triangle"></i>
            <h4>{{ confirmDialogTitle }}</h4>
          </div>
          <div class="confirm-body">
            {{ confirmDialogMessage }}
          </div>
          <div class="confirm-footer">
            <button type="button" class="btn-secondary" @click="confirmKind = ''">{{ t('settings.cancel') }}</button>
            <button
              type="button"
              :class="['reset', 'delete-avatar', 'delete-background', 'purge-avatar'].includes(confirmKind) ? 'btn-danger' : 'btn-primary'"
              @click="confirmAction"
            >
              {{ t('settings.confirm') }}
            </button>
          </div>
        </div>
      </div>
    </transition>

  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from '../composables/useI18n'
import { useRuntimeSettings } from '../composables/useRuntimeSettings'
import KnowledgeSettings from './KnowledgeSettings.vue'
import KnowledgeWorkbench from './KnowledgeWorkbench.vue'
import LlmSettingsTab from './settings/LlmSettingsTab.vue'
import AvatarSettingsTab from './settings/AvatarSettingsTab.vue'
import StageSettingsTab from './settings/StageSettingsTab.vue'
import GreetingSettingsTab from './settings/GreetingSettingsTab.vue'
import SpeechSettingsTab from './settings/SpeechSettingsTab.vue'
import SystemPrefsTab from './settings/SystemPrefsTab.vue'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS, readMigratedStorage } from '../storageKeys.js'
import '../styles/settings-panel.css'

const { t, setLocale } = useI18n()
const props = defineProps({
  isConnected: { type: Boolean, default: false },
  currentTheme: { type: String, default: 'obsidian' },
  initialTab: { type: String, default: 'ai' }
})

const emit = defineEmits([
  'settings-changed',
  'notification',
  'request-disconnect',
  'avatar-ready',
  'switch-theme',
  'close-settings'
])

const showSettings = ref(true)
const isFullBleed = ref(true)
const normalizeSettingsTab = (tabId) => {
  if (!tabId) return 'ai'
  return tabId === 'rag' ? 'knowledge' : tabId
}

const activeSettingsTab = ref(normalizeSettingsTab(props.initialTab))
const activeKnowledgeSubTab = ref('retrieval')
const knowledgeWorkbenchVisited = ref(false)
const knowledgeSubTabs = [
  { id: 'retrieval', label: '知識庫檢索', icon: 'bi bi-journal-text' },
  { id: 'workbench', label: '知識庫工作台', icon: 'bi bi-database-fill-gear' }
]
const knowledgeSettingsRef = ref(null)
const knowledgeWorkbenchRef = ref(null)
const settingsContentRef = ref(null)

const {
  runtime, loadingSettings, settingsError,
  loadRuntimeSettings, loadOllamaModels, loadBackgrounds, loadArchivedCharacters,
  applyLlmModel, applyLlmBehavior, applyStageSettings, applyAvatar,
  applyMouthQuality, applyVideoSettings, applyVadSettings, applySttSettings, applyTtsSettings,
  llmDirty, promptDirty, rulesDirty, stageDirty, avatarDirty,
  qualityDirty, videoDirty, vadDirty, sttDirty, ttsDirty,
  vad, vadDraft, isStageConfiguring
} = useRuntimeSettings()

const settingsTabs = computed(() => [
  { id: 'ai', icon: 'bi bi-cpu-fill', label: 'AI 模型與規則' },
  { id: 'avatar', icon: 'bi bi-person-video3', label: '數位人與畫質' },
  { id: 'stage', icon: 'bi bi-badge-cc-fill', label: '舞台與看板排版' },
  { id: 'greeting', icon: 'bi bi-person-bounding-box', label: '迎賓與靠近偵測' },
  { id: 'voice', icon: 'bi bi-soundwave', label: '語音活動與辨識' },
  { id: 'knowledge', icon: 'bi bi-database-fill-gear', label: '知識庫與工作台' },
  { id: 'experience', icon: 'bi bi-palette-fill', label: '系統偏好與自訂' }
])

const defaultSettings = {
  useStun: false,
  stunServer: 'stun:stun.miwifi.com:3478',
  customStunServer: '',
  autoRecord: false,
  recordFormat: 'mp4',
  showDebugPanel: false,
  showTimestamp: true,
  theme: 'obsidian',
  uiLanguage: 'zh-TW',
  videoSize: 100
}
const normalizeThemeValue = (theme) => (
  theme === 'bento' || theme === 'white' || theme === 'light' ? 'bento' : 'obsidian'
)
const settings = ref({ ...defaultSettings })
const selectedThemeValue = ref(normalizeThemeValue(props.currentTheme))

const forwardNotification = (payload, maybeType) => {
  if (payload && typeof payload === 'object') {
    emit('notification', payload.message ? `${payload.title ? `${payload.title}：` : ''}${payload.message}` : payload, payload.type || 'info')
    return
  }
  emit('notification', payload, maybeType)
}

const selectSettingsTab = (tabId) => {
  const normalized = normalizeSettingsTab(tabId)
  activeSettingsTab.value = normalized
  if (normalized === 'knowledge' && activeKnowledgeSubTab.value === 'workbench') {
    knowledgeWorkbenchVisited.value = true
  }
  if (settingsContentRef.value) settingsContentRef.value.scrollTop = 0
}

const selectKnowledgeSubTab = (subTabId) => {
  activeKnowledgeSubTab.value = subTabId
  if (subTabId === 'workbench') knowledgeWorkbenchVisited.value = true
}

const handleKnowledgeSubTabKeydown = (event, currentIndex) => {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  event.preventDefault()
  const nextIndex = (currentIndex + (event.key === 'ArrowRight' ? 1 : -1) + knowledgeSubTabs.length) % knowledgeSubTabs.length
  const nextTab = knowledgeSubTabs[nextIndex]
  selectKnowledgeSubTab(nextTab.id)
  document.getElementById(`knowledgeSubTab-${nextTab.id}`)?.focus()
}

const refreshKnowledgeSettings = () => {
  knowledgeSettingsRef.value?.load?.()
}

const handleTabKeydown = (event, currentIndex) => {
  const tabs = settingsTabs.value
  let nextIndex = -1
  if (event.key === 'ArrowDown' || event.key === 'ArrowRight') nextIndex = (currentIndex + 1) % tabs.length
  else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') nextIndex = (currentIndex - 1 + tabs.length) % tabs.length
  else if (event.key === 'Home') nextIndex = 0
  else if (event.key === 'End') nextIndex = tabs.length - 1
  if (nextIndex !== -1) {
    event.preventDefault()
    selectSettingsTab(tabs[nextIndex].id)
    document.getElementById(`railTab-${tabs[nextIndex].id}`)?.focus()
  }
}

const selectTheme = (theme) => {
  selectedThemeValue.value = theme
  settings.value.theme = theme
  emit('switch-theme', theme)
}

const onLanguageChange = () => setLocale(settings.value.uiLanguage)
const syncTheme = (theme) => {
  selectedThemeValue.value = normalizeThemeValue(theme)
  settings.value.theme = selectedThemeValue.value
}

const hasUnsavedChanges = computed(() => Boolean(
  llmDirty.value || promptDirty.value || rulesDirty.value || stageDirty.value ||
  avatarDirty.value || qualityDirty.value || videoDirty.value || vadDirty.value ||
  sttDirty.value || ttsDirty.value
))

const persistLocalSettings = () => {
  localStorage.setItem(STORAGE_KEYS.settings, JSON.stringify(settings.value))
  emit('settings-changed', settings.value)
}

const resetSettings = () => {
  settings.value = { ...defaultSettings }
  localStorage.removeItem(STORAGE_KEYS.settings)
  emit('settings-changed', settings.value)
  emit('notification', t('notifications.settingsReset'), 'success')
}

const saveAndApplyFullSettings = async () => {
  try {
    const promises = []
    let videoSave = null
    if (promptDirty.value || rulesDirty.value) await applyLlmBehavior()
    if (llmDirty.value) await applyLlmModel()
    if (stageDirty.value) promises.push(applyStageSettings())
    if (qualityDirty.value) promises.push(applyMouthQuality())
    if (videoDirty.value) {
      videoSave = applyVideoSettings()
      promises.push(videoSave)
    }
    if (avatarDirty.value) {
      promises.push(applyAvatar().then((data) => emit('avatar-ready', data)))
    }
    if (vadDirty.value) promises.push(applyVadSettings())
    if (sttDirty.value) promises.push(applySttSettings())
    if (ttsDirty.value) promises.push(applyTtsSettings())

    persistLocalSettings()
    if (promises.length > 0) {
      await Promise.all(promises)
      if (videoSave) {
        const result = await videoSave
        emit('notification', t(result.requires_reconnect ? 'settings.videoOutput.savedReconnect' : 'settings.videoOutput.saved'), 'success')
      } else {
        emit('notification', '✅ 設定已成功套用至全系統！', 'success')
      }
    } else {
      emit('notification', t('notifications.settingsSaved'), 'success')
    }
    emit('close-settings')
  } catch (err) {
    emit('notification', err.message, 'error')
  }
}

const confirmKind = ref('')
const confirmDialogTitle = ref('')
const confirmDialogMessage = ref('')
let pendingConfirmHandler = null

const openConfirm = ({ kind, title, message, onConfirm }) => {
  confirmKind.value = kind
  confirmDialogTitle.value = title
  confirmDialogMessage.value = message
  pendingConfirmHandler = onConfirm || null
}

const requestResetSettings = () => {
  openConfirm({
    kind: 'reset',
    title: t('settings.confirmTitle'),
    message: t('settings.confirmMessage'),
    onConfirm: resetSettings
  })
}

const confirmAction = () => {
  const handler = pendingConfirmHandler
  confirmKind.value = ''
  pendingConfirmHandler = null
  if (typeof handler === 'function') handler()
}

const loadRuntimePanel = async () => {
  const [runtimeResult] = await Promise.allSettled([
    loadRuntimeSettings(),
    loadOllamaModels(),
    loadBackgrounds().catch((error) => console.error('Failed to load backgrounds:', error)),
    loadArchivedCharacters().catch((error) => console.error('Failed to load archived avatars:', error))
  ])
  if (runtimeResult.status === 'fulfilled') {
    vadDraft.type = 'silero'
    if (vad.type !== 'silero' || (vad.enabled && vad.asr_mode !== 'server')) {
      await applyVadSettings().catch((error) => {
        console.error('Failed to normalize VAD settings:', error)
      })
    }
  } else {
    console.error('Failed to load runtime settings:', runtimeResult.reason)
  }
}

onMounted(() => {
  loadRuntimePanel()
  const savedSettings = readMigratedStorage(
    localStorage,
    STORAGE_KEYS.settings,
    LEGACY_STORAGE_KEYS.settings
  )
  if (savedSettings) {
    try {
      settings.value = { ...defaultSettings, ...JSON.parse(savedSettings) }
    } catch (e) {
      console.error(e)
    }
  }
  selectedThemeValue.value = normalizeThemeValue(props.currentTheme)
})

watch(activeSettingsTab, (tab) => {
  isStageConfiguring.value = (tab === 'stage')
}, { immediate: true })

watch(settings, () => {
  emit('settings-changed', settings.value)
}, { deep: true })

watch(() => props.currentTheme, (theme) => {
  if (theme) selectedThemeValue.value = normalizeThemeValue(theme)
})

const openSettings = (tab = 'ai') => {
  if (typeof tab === 'string') selectSettingsTab(tab)
  showSettings.value = true
}
const closeSettings = () => emit('close-settings')
const toggleSettings = () => { showSettings.value = !showSettings.value }

defineExpose({
  openSettings, closeSettings, toggleSettings,
  showSettings, isFullBleed, activeSettingsTab, selectSettingsTab, syncTheme
})
</script>
