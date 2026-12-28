<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div class="settings-page-layout" id="settings-page-layout">

    <!-- 左側類別導覽軌 (Fixed Left Rail · 5 大重點) -->
    <aside class="settings-sidebar-rail">
      <div class="rail-header">
        <div class="rail-title">
          <i class="bi bi-sliders2" style="color: var(--brand-light);"></i>
          <span>{{ t('settings.systemSettings') }}</span>
        </div>
        <div class="rail-desc">五大系統核心 · 分頁聚焦設定</div>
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
          <span
            v-if="tab.dirty"
            class="dirty-dot"
            title="有未儲存變更"
            aria-label="有未儲存變更"
          ></span>
        </button>
      </nav>
    </aside>

    <!-- 右側主設定空間 -->
    <main class="settings-main-container">
      <!-- 頂部水平子分頁導覽列 -->
      <div class="settings-subtabs-header" v-if="currentPillar">
        <div class="settings-pillar-title">
          <i :class="currentPillar.icon" aria-hidden="true"></i>
          <h2>{{ currentPillar.label }}</h2>
        </div>
        <div class="settings-subtabs-bar" role="tablist" :aria-label="`${currentPillar.label} 分頁`">
          <button
            v-for="(sub, index) in currentPillar.subTabs"
            :key="sub.id"
            :id="`subTab-${currentPillar.id}-${sub.id}`"
            type="button"
            role="tab"
            class="settings-subtab-btn"
            :class="{ active: activeSubTabs[currentPillar.id] === sub.id }"
            :aria-selected="activeSubTabs[currentPillar.id] === sub.id"
            :tabindex="activeSubTabs[currentPillar.id] === sub.id ? 0 : -1"
            @click="selectSubTab(currentPillar.id, sub.id)"
            @keydown="handleSubTabKeydown($event, currentPillar.id, index)"
          >
            <i :class="sub.icon" aria-hidden="true"></i>
            <span>{{ sub.label }}</span>
            <span
              v-if="sub.dirty"
              class="dirty-dot"
              title="此分頁有未儲存變更"
              aria-label="此分頁有未儲存變更"
            ></span>
          </button>
        </div>
      </div>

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

        <div
          v-if="pendingSettings.items.length || pendingSettings.error"
          class="runtime-state-banner pending-settings-banner"
          :class="{ error: Boolean(pendingSettings.error) }"
          role="status"
          aria-live="polite"
        >
          <i :class="pendingSettings.error ? 'bi bi-exclamation-triangle' : 'bi bi-clock-history'" aria-hidden="true"></i>
          <span v-if="pendingSettings.error">{{ pendingSettings.error }}</span>
          <span v-else>待套用設定（控制台與舞台皆斷線後自動生效）：{{ pendingSettings.items.join('、') }}</span>
        </div>

        <!-- ── 大重點 1：數位人與舞台 ── -->
        <div
          v-show="activeSettingsTab === 'avatar-stage'"
          class="settings-pillar-panel"
          id="catPanel-avatar-stage"
          role="tabpanel"
          aria-labelledby="railTab-avatar-stage"
        >
          <AvatarSettingsTab
            v-show="activeSubTabs['avatar-stage'] === 'character'"
            :active="activeSettingsTab === 'avatar-stage' && activeSubTabs['avatar-stage'] === 'character'"
            :is-connected="isConnected"
            @notification="forwardNotification"
            @avatar-ready="emit('avatar-ready', $event)"
            @request-disconnect="emit('request-disconnect')"
            @request-confirm="openConfirm"
          />

          <MusetalkWeightsPanel
            v-show="activeSubTabs['avatar-stage'] === 'weights'"
            :active="activeSettingsTab === 'avatar-stage' && activeSubTabs['avatar-stage'] === 'weights'"
            @notification="forwardNotification"
            @request-confirm="openConfirm"
          />

          <StageSettingsTab
            v-show="activeSubTabs['avatar-stage'] === 'background' || activeSubTabs['avatar-stage'] === 'board'"
            :active="activeSettingsTab === 'avatar-stage' && (activeSubTabs['avatar-stage'] === 'background' || activeSubTabs['avatar-stage'] === 'board')"
            :sub-tab="activeSubTabs['avatar-stage'] === 'background' ? 'background' : 'board'"
            @notification="forwardNotification"
            @request-confirm="openConfirm"
          />
        </div>

        <!-- ── 大重點 2：AI 對話與迎賓 ── -->
        <div
          v-show="activeSettingsTab === 'ai-greeting'"
          class="settings-pillar-panel"
          id="catPanel-ai-greeting"
          role="tabpanel"
          aria-labelledby="railTab-ai-greeting"
        >
          <LlmSettingsTab
            v-show="activeSubTabs['ai-greeting'] === 'model' || activeSubTabs['ai-greeting'] === 'rules'"
            :active="activeSettingsTab === 'ai-greeting' && (activeSubTabs['ai-greeting'] === 'model' || activeSubTabs['ai-greeting'] === 'rules')"
            :sub-tab="activeSubTabs['ai-greeting'] === 'rules' ? 'rules' : 'model'"
            @notification="forwardNotification"
          />

          <GreetingSettingsTab
            v-show="activeSubTabs['ai-greeting'] === 'greeting'"
            :active="activeSettingsTab === 'ai-greeting' && activeSubTabs['ai-greeting'] === 'greeting'"
            @notification="forwardNotification"
          />
        </div>

        <!-- ── 大重點 3：語音互動 ── -->
        <div
          v-show="activeSettingsTab === 'voice'"
          class="settings-pillar-panel"
          id="catPanel-voice"
          role="tabpanel"
          aria-labelledby="railTab-voice"
        >
          <SpeechSettingsTab
            :active="activeSettingsTab === 'voice'"
            :sub-tab="activeSubTabs.voice"
            :is-connected="isConnected"
            @notification="forwardNotification"
            @request-confirm="openConfirm"
          />
        </div>

        <!-- ── 大重點 4：知識庫與擴充能力 ── -->
        <div
          v-show="activeSettingsTab === 'knowledge'"
          class="settings-category-panel unified-role-panel knowledge-hub-panel"
          id="catPanel-knowledge"
          role="tabpanel"
          aria-labelledby="railTab-knowledge"
        >
          <div
            v-show="activeSubTabs.knowledge === 'retrieval'"
            id="knowledgeSubPanel-retrieval"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="subTab-knowledge-retrieval"
          >
            <KnowledgeSettings
              ref="knowledgeSettingsRef"
              :avatar-id="runtime.avatar.avatar_id"
              :active="activeSettingsTab === 'knowledge' && activeSubTabs.knowledge === 'retrieval'"
            />
          </div>

          <div
            v-if="knowledgeWorkbenchVisited"
            v-show="activeSubTabs.knowledge === 'workbench'"
            id="knowledgeSubPanel-workbench"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="subTab-knowledge-workbench"
          >
            <KnowledgeWorkbench
              ref="knowledgeWorkbenchRef"
              :active="activeSettingsTab === 'knowledge' && activeSubTabs.knowledge === 'workbench'"
              @catalog-updated="refreshKnowledgeSettings"
              @notification="(msg, kind) => emit('notification', msg, kind)"
            />
          </div>

          <div
            v-show="activeSubTabs.knowledge === 'weather'"
            id="knowledgeSubPanel-weather"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="subTab-knowledge-weather"
          >
            <WeatherSettings
              :active="activeSettingsTab === 'knowledge' && activeSubTabs.knowledge === 'weather'"
            />
          </div>

          <div
            v-show="activeSubTabs.knowledge === 'proximity'"
            id="knowledgeSubPanel-proximity"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="subTab-knowledge-proximity"
          >
            <ProximitySettings
              :active="activeSettingsTab === 'knowledge' && activeSubTabs.knowledge === 'proximity'"
            />
          </div>
        </div>

        <!-- ── 大重點 5：系統偏好 ── -->
        <div
          v-show="activeSettingsTab === 'experience'"
          class="settings-pillar-panel"
          id="catPanel-experience"
          role="tabpanel"
          aria-labelledby="railTab-experience"
        >
          <SystemPrefsTab
            :active="activeSettingsTab === 'experience'"
            :sub-tab="activeSubTabs.experience"
            :settings="settings"
            :selected-theme-value="selectedThemeValue"
            @select-theme="selectTheme"
            @language-change="onLanguageChange"
            @request-reset="requestResetSettings"
          />
        </div>

      </div>

      <!-- 滿板固定底部動作條 -->
      <footer class="settings-fixed-footer">
        <div class="footer-status-info">
          <span class="dirty-badge-text" id="dirtyIndicator" v-if="hasUnsavedChanges">
            <i class="bi bi-exclamation-circle-fill"></i> 目前有未儲存變更
          </span>
          <span v-else class="synced-status-text">
            <i class="bi bi-check-circle"></i> 所有設定皆已同步
          </span>
        </div>
        <div class="footer-right-actions">
          <button type="button" class="btn-apply-primary" @click="saveAndApplyFullSettings">
            <i class="bi bi-check-lg"></i> 儲存目前變更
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
              :class="['reset', 'delete-avatar', 'delete-background', 'purge-avatar', 'delete-weights', 'purge-weights'].includes(confirmKind) ? 'btn-danger' : 'btn-primary'"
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
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from '../composables/useI18n'
import { useRuntimeSettings } from '../composables/useRuntimeSettings'
import KnowledgeSettings from './KnowledgeSettings.vue'
import KnowledgeWorkbench from './KnowledgeWorkbench.vue'
import WeatherSettings from './WeatherSettings.vue'
import ProximitySettings from './ProximitySettings.vue'
import LlmSettingsTab from './settings/LlmSettingsTab.vue'
import AvatarSettingsTab from './settings/AvatarSettingsTab.vue'
import MusetalkWeightsPanel from './settings/MusetalkWeightsPanel.vue'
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
  initialTab: { type: String, default: 'avatar-stage' }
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

const LEGACY_TAB_MAP = {
  ai: ['ai-greeting', 'model'],
  rules: ['ai-greeting', 'rules'],
  greeting: ['ai-greeting', 'greeting'],
  avatar: ['avatar-stage', 'character'],
  weights: ['avatar-stage', 'weights'],
  background: ['avatar-stage', 'background'],
  stage: ['avatar-stage', 'board'],
  voice: ['voice', 'vad'],
  vad: ['voice', 'vad'],
  stt: ['voice', 'stt'],
  tts: ['voice', 'tts'],
  rag: ['knowledge', 'retrieval'],
  knowledge: ['knowledge', 'retrieval'],
  workbench: ['knowledge', 'workbench'],
  weather: ['knowledge', 'weather'],
  proximity: ['knowledge', 'proximity'],
  experience: ['experience', 'appearance']
}

const normalizeSettingsTarget = (tabId, subTabId = null) => {
  if (!tabId) return ['avatar-stage', subTabId || 'character']
  if (LEGACY_TAB_MAP[tabId]) {
    const [pillar, defaultSub] = LEGACY_TAB_MAP[tabId]
    return [pillar, subTabId || defaultSub]
  }
  return [tabId, subTabId]
}

const activeSubTabs = reactive({
  'avatar-stage': 'character',
  'ai-greeting': 'model',
  voice: 'vad',
  knowledge: 'retrieval',
  experience: 'appearance'
})

const [initialPillar, initialSub] = normalizeSettingsTarget(props.initialTab)
const activeSettingsTab = ref(initialPillar)
if (initialSub && initialPillar in activeSubTabs) {
  activeSubTabs[initialPillar] = initialSub
}

const knowledgeWorkbenchVisited = ref(false)
const knowledgeSettingsRef = ref(null)
const knowledgeWorkbenchRef = ref(null)
const settingsContentRef = ref(null)

const {
  runtime, pendingSettings, loadingSettings, settingsError,
  loadRuntimeSettings, loadOllamaModels, loadBackgrounds, loadArchivedCharacters,
  applyLlmModel, applyLlmBehavior, applyStageSettings, applyAvatar, applyMusetalkWeights,
  applyMouthQuality, applyVideoSettings, applyVadSettings, applySttSettings, applyTtsSettings,
  llmDirty, promptDirty, rulesDirty, stageDirty, avatarDirty, weightsDirty,
  qualityDirty, videoDirty, vadDirty, sttDirty, ttsDirty,
  vad, vadDraft, isStageConfiguring
} = useRuntimeSettings()

const settingsTabs = computed(() => [
  {
    id: 'avatar-stage',
    icon: 'bi bi-person-video3',
    label: '數位人與舞台',
    dirty: Boolean(avatarDirty.value || weightsDirty.value || videoDirty.value || qualityDirty.value || stageDirty.value),
    subTabs: [
      { id: 'character', label: '角色與引擎', icon: 'bi bi-cpu', dirty: Boolean(avatarDirty.value || videoDirty.value || qualityDirty.value) },
      { id: 'weights', label: 'MuseTalk 權重', icon: 'bi bi-cpu', dirty: Boolean(weightsDirty.value) },
      { id: 'background', label: '演播場景背景', icon: 'bi bi-image', dirty: false },
      { id: 'board', label: '看板與字幕排版', icon: 'bi bi-layout-wtf', dirty: Boolean(stageDirty.value) }
    ]
  },
  {
    id: 'ai-greeting',
    icon: 'bi bi-cpu-fill',
    label: 'AI 對話與迎賓',
    dirty: Boolean(llmDirty.value || promptDirty.value || rulesDirty.value || stageDirty.value),
    subTabs: [
      { id: 'model', label: '模型與後端', icon: 'bi bi-hdd-network', dirty: Boolean(llmDirty.value) },
      { id: 'rules', label: 'Prompt 與回覆規則', icon: 'bi bi-list-check', dirty: Boolean(promptDirty.value || rulesDirty.value) },
      { id: 'greeting', label: '舞台歡迎詞與推薦提問', icon: 'bi bi-chat-square-quote', dirty: Boolean(stageDirty.value) }
    ]
  },
  {
    id: 'voice',
    icon: 'bi bi-soundwave',
    label: '語音互動',
    dirty: Boolean(vadDirty.value || sttDirty.value || ttsDirty.value),
    subTabs: [
      { id: 'vad', label: '免按收音（VAD）', icon: 'bi bi-soundwave', dirty: Boolean(vadDirty.value) },
      { id: 'stt', label: '語音辨識（STT）', icon: 'bi bi-mic', dirty: Boolean(sttDirty.value) },
      { id: 'tts', label: '語音合成（TTS）', icon: 'bi bi-volume-up', dirty: Boolean(ttsDirty.value) }
    ]
  },
  {
    id: 'knowledge',
    icon: 'bi bi-database-fill-gear',
    label: '知識庫與擴充能力',
    dirty: false,
    subTabs: [
      { id: 'retrieval', label: '數位人知識範圍', icon: 'bi bi-journal-text', dirty: false },
      { id: 'workbench', label: '知識庫工作台', icon: 'bi bi-database-gear', dirty: false },
      { id: 'weather', label: '場域氣象查詢', icon: 'bi bi-cloud-sun', dirty: false },
      { id: 'proximity', label: '靠近偵測（YOLO）', icon: 'bi bi-person-bounding-box', dirty: false }
    ]
  },
  {
    id: 'experience',
    icon: 'bi bi-palette-fill',
    label: '系統偏好',
    dirty: false,
    subTabs: [
      { id: 'appearance', label: '外觀與介面語系', icon: 'bi bi-palette', dirty: false },
      { id: 'diagnostics', label: '診斷監控與錄製', icon: 'bi bi-speedometer', dirty: false }
    ]
  }
])

const currentPillar = computed(() => settingsTabs.value.find((tab) => tab.id === activeSettingsTab.value) || settingsTabs.value[0])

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

const selectSubTab = (pillarId, subTabId) => {
  if (!(pillarId in activeSubTabs)) return
  activeSubTabs[pillarId] = subTabId
  if (pillarId === 'knowledge' && subTabId === 'workbench') {
    knowledgeWorkbenchVisited.value = true
  }
  if (settingsContentRef.value) settingsContentRef.value.scrollTop = 0
}

const selectSettingsTab = (tabId, subTabId = null) => {
  const [pillar, resolvedSub] = normalizeSettingsTarget(tabId, subTabId)
  if (!settingsTabs.value.some((tab) => tab.id === pillar)) return
  activeSettingsTab.value = pillar
  if (resolvedSub && pillar in activeSubTabs) {
    activeSubTabs[pillar] = resolvedSub
  }
  if (pillar === 'knowledge' && activeSubTabs.knowledge === 'workbench') {
    knowledgeWorkbenchVisited.value = true
  }
  if (settingsContentRef.value) settingsContentRef.value.scrollTop = 0
}

const handleSubTabKeydown = (event, pillarId, currentIndex) => {
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
  const pillar = settingsTabs.value.find((tab) => tab.id === pillarId)
  if (!pillar) return
  event.preventDefault()
  const subs = pillar.subTabs
  const nextIndex = (currentIndex + (event.key === 'ArrowRight' ? 1 : -1) + subs.length) % subs.length
  const nextSub = subs[nextIndex]
  selectSubTab(pillarId, nextSub.id)
  document.getElementById(`subTab-${pillarId}-${nextSub.id}`)?.focus()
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
  avatarDirty.value || weightsDirty.value || qualityDirty.value || videoDirty.value ||
  vadDirty.value || sttDirty.value || ttsDirty.value
))

const persistLocalSettings = () => {
  localStorage.setItem(STORAGE_KEYS.settings, JSON.stringify(settings.value))
  emit('settings-changed', settings.value)
}

const resetSettings = () => {
  settings.value = { ...defaultSettings }
  localStorage.removeItem(STORAGE_KEYS.settings)
  emit('switch-theme', defaultSettings.theme)
  setLocale(defaultSettings.uiLanguage)
  emit('settings-changed', settings.value)
  emit('notification', t('notifications.settingsReset'), 'success')
}

const saveAndApplyFullSettings = async () => {
  try {
    const promises = []
    let videoSave = null
    let deferredCount = 0
    const trackDeferred = (promise) => promise.then((data) => {
      if (data?.pending) deferredCount += 1
      return data
    })
    if (promptDirty.value || rulesDirty.value) await applyLlmBehavior()
    const hadLlmDirty = llmDirty.value
    if (llmDirty.value) await applyLlmModel()
    if (hadLlmDirty && pendingSettings.items.includes('對話模型')) deferredCount += 1
    if (stageDirty.value) promises.push(applyStageSettings())
    if (qualityDirty.value) promises.push(applyMouthQuality())
    if (videoDirty.value) {
      videoSave = applyVideoSettings()
      promises.push(videoSave)
    }
    if (avatarDirty.value) {
      promises.push(trackDeferred(applyAvatar()).then((data) => {
        if (!data?.pending) emit('avatar-ready', data)
      }))
    }
    if (weightsDirty.value) promises.push(trackDeferred(applyMusetalkWeights()))
    if (vadDirty.value) promises.push(trackDeferred(applyVadSettings()))
    if (sttDirty.value) promises.push(trackDeferred(applySttSettings()))
    if (ttsDirty.value) promises.push(applyTtsSettings())

    persistLocalSettings()
    if (promises.length > 0 || deferredCount > 0) {
      await Promise.all(promises)
      if (deferredCount > 0) {
        emit('notification', '設定已儲存，待控制台與舞台皆斷線後套用', 'info')
      } else if (videoSave) {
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

watch([activeSettingsTab, () => activeSubTabs['avatar-stage']], ([tab, sub]) => {
  isStageConfiguring.value = (tab === 'avatar-stage' && sub === 'board')
}, { immediate: true })

watch(settings, () => {
  emit('settings-changed', settings.value)
}, { deep: true })

watch(() => props.currentTheme, (theme) => {
  if (theme) selectedThemeValue.value = normalizeThemeValue(theme)
})

const openSettings = (tab = 'avatar-stage') => {
  if (typeof tab === 'string') selectSettingsTab(tab)
  showSettings.value = true
}
const closeSettings = () => emit('close-settings')
const toggleSettings = () => { showSettings.value = !showSettings.value }

defineExpose({
  openSettings, closeSettings, toggleSettings,
  showSettings, isFullBleed, activeSettingsTab, activeSubTabs, selectSettingsTab, selectSubTab, syncTheme
})
</script>
