<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div class="settings-page-layout" id="settings-page-layout">

    <!-- 左側類別導覽軌 (Fixed Left Rail) -->
    <aside class="settings-sidebar-rail">
      <div class="rail-header">
        <div class="rail-title">
          <i class="bi bi-sliders2" aria-hidden="true"></i>
          <span>{{ t('settings.systemSettings') }}</span>
        </div>
        <div class="rail-desc">管理數位人的回答、知識與舞台體驗</div>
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
          :aria-controls="tab.id === 'stage' ? 'settings-panel-stage' : `catPanel-${tab.id}`"
          :tabindex="activeSettingsTab === tab.id ? 0 : -1"
          @click="selectSettingsTab(tab.id)"
          @keydown="handleTabKeydown($event, index)"
        >
          <div class="rail-item-left">
            <i :class="tab.icon"></i>
            <span>{{ tab.label }}</span>
          </div>
        </button>
      </nav>
      <SettingsSystemStatus
        :connection-status="connectionStatus"
        :session-id="sessionId"
        :llm-partial-gpu="llmPartialGpu"
        :loading="loadingSettings"
        :error="settingsError"
        :knowledge="knowledgeStatus"
      />
    </aside>

    <!-- ★ 右側主設定空間：100% 滿板自適應，無任何 1100px 截斷！ -->
    <main class="settings-main-container">
      <div class="settings-content-scroll" ref="settingsContentRef">

        <div v-if="loadingSettings" class="runtime-state-banner status-banner" role="status">
          <i class="bi bi-arrow-repeat spin" aria-hidden="true"></i>
          <span>正在載入目前 Prompt、數位人與執行設定…</span>
        </div>
        <div v-else-if="settingsError" class="runtime-state-banner status-banner is-danger" role="alert">
          <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
          <span>無法讀取目前設定：{{ settingsError }}</span>
          <button type="button" class="btn-retry" @click="loadRuntimePanel">重新載入</button>
        </div>

        <p v-if="runtime.pending_settings?.items?.length" role="status" class="settings-error-banner status-banner is-warn">
          <i class="bi bi-clock-history" aria-hidden="true"></i>
          <span>待套用：{{ runtime.pending_settings.items.join('、') }}。設定已儲存，控制台與舞台皆斷線後才更新。
          {{ runtime.pending_settings.error }}</span>
        </p>

        <div v-show="activeSettingsTab === 'conversation'" class="settings-category-panel unified-role-panel"
          id="catPanel-conversation" role="tabpanel" aria-labelledby="railTab-conversation">
          <ConversationPanel :session-id="sessionId" @session-summary="emit('conversation-summary', $event)" />
        </div>

        <div v-show="activeSettingsTab === 'roles'" class="settings-category-panel unified-role-panel role-workspace"
          id="catPanel-roles" role="tabpanel" aria-labelledby="railTab-roles">
          <header class="role-page-head">
            <div class="role-page-title">
              <h2>數位人、AI 與知識設定</h2>
              <p>先建立數位人設定檔，再組成當次角色組合；每位成員（含主數位人）的交接設定與工具各自儲存，角色轉場另外統一設定。</p>
            </div>
            <div class="role-segs" role="tablist" aria-label="設定範圍">
              <button
                v-for="(segment, index) in roleSegments"
                :key="segment.id"
                :id="`roleSegTab-${segment.id}`"
                type="button"
                role="tab"
                :aria-selected="roleSegment === segment.id"
                :aria-controls="segment.panel"
                :tabindex="roleSegment === segment.id ? 0 : -1"
                @click="selectRoleSegment(segment.id)"
                @keydown="handleSegmentKeydown($event, index)"
              >
                <i :class="segment.icon" aria-hidden="true"></i>{{ segment.label }}
                <span v-if="segment.id === 'compose' && compositionDirtyCount" class="role-seg-count" :aria-label="`${compositionDirtyCount} 處未儲存`">{{ compositionDirtyCount }}</span>
              </button>
            </div>
          </header>
          <div v-show="roleSegment === 'profiles'" class="role-seg-panel" id="roleSeg-profiles" role="tabpanel" aria-labelledby="roleSegTab-profiles">
            <AvatarProfiles ref="profilesRef" :initial-section="roleInitialSection" @open-knowledge-workbench="selectSettingsTab('knowledge')" @open-google-quota="openGoogleQuotaSettings" />
          </div>
          <div v-show="roleSegment === 'compose'" class="role-seg-panel" id="roleSeg-compose" role="tabpanel" aria-labelledby="roleSegTab-compose">
            <RoleComposition v-if="composeVisited" ref="compositionRef" @edit-profile="editRoleProfile" @notification="(message, type) => emit('notification', message, type)" />
          </div>
          <div v-show="roleSegment === 'interaction'" class="settings-category-panel role-seg-panel" id="catPanel-interaction" role="tabpanel" aria-labelledby="roleSegTab-interaction">
            <SettingsVisitorCard @apply="handleApplyVisitorSettings" />
            <SettingsVadCard @apply="handleApplyVad" />
            <SettingsSttCard @apply="applySttChange" />

            <SettingsVoiceAndQuota @notification="(message, type) => emit('notification', message, type)" />

          </div>
        </div>

        <div v-show="activeSettingsTab === 'knowledge'" class="settings-category-panel unified-role-panel" id="catPanel-knowledge" role="tabpanel" aria-labelledby="railTab-knowledge">
          <KnowledgeWorkbench v-if="knowledgeVisited" :active="activeSettingsTab === 'knowledge'" @status-updated="updateKnowledgeStatus" @notification="(message, type) => emit('notification', message, type)" />
        </div>

        <div v-show="activeSettingsTab === 'greeting'" class="settings-category-panel unified-role-panel" id="catPanel-greeting" role="tabpanel" aria-labelledby="railTab-greeting">
          <IdleGreetingSettings v-if="greetingVisited" ref="greetingRef" :active="activeSettingsTab === 'greeting'" />
        </div>

        <!-- 聲線訓練：Edge 測試用老師或自己的錄音，訓練可選用的聲線模型 -->
        <div v-show="activeSettingsTab === 'voiceTraining'" class="settings-category-panel unified-role-panel" id="catPanel-voiceTraining" role="tabpanel" aria-labelledby="railTab-voiceTraining">
          <VoiceTrainingWorkbench v-if="trainingVisited" :active="activeSettingsTab === 'voiceTraining'" @open-profiles="openProfilesForVoice" />
        </div>

        <!-- ── 分類 2：數位人與畫質 (滿板寬敞角色展示) ── -->
        <div
          v-show="activeSettingsTab === 'avatar'"
          class="settings-category-panel"
          id="catPanel-avatar"
          role="tabpanel"
          aria-labelledby="railTab-avatar"
        >
          <SettingsAvatarTab
            :request-delete-avatar="requestDeleteAvatar"
            :handle-restore-avatar="handleRestoreAvatar"
            :request-permanently-delete-avatar="requestPermanentlyDeleteAvatar"
            @apply-quality="handleApplyMouthQuality"
            @apply-avatar="applyAvatarChange"
            @notification="(message, type) => emit('notification', message, type)"
          />
        </div>

        <!-- ── 分類 3：舞台與看板排版（背景與看板樣式｜元素位置｜9:16 預覽） ── -->
        <div
          v-show="activeSettingsTab === 'stage'"
          class="settings-category-panel"
          id="settings-panel-stage"
          role="tabpanel"
          aria-labelledby="railTab-stage"
        >
          <SettingsStageTab
            :request-delete-background="requestDeleteBackground"
            :handle-restore-background="handleRestoreBackground"
            @apply="handleApplyStage"
            @notification="(message, type) => emit('notification', message, type)"
          />

          <!-- 9:16 舞台即時對照（所見即所得），尺寸隨格子高度縮放 -->
          <SettingsStagePreview
            :apply-stage-settings="applyStageSettings"
            @notification="(message, type) => emit('notification', message, type)"
          />
        </div>

        <!-- ── 分類 5：系統偏好與自訂 ── -->
        <div
          v-show="activeSettingsTab === 'experience'"
          class="settings-category-panel"
          id="catPanel-experience"
          role="tabpanel"
          aria-labelledby="railTab-experience"
        >
          <SettingsExperienceTab
            ref="experienceRef"
            :theme-preference="themePreference"
            @settings-changed="emit('settings-changed', $event)"
            @notification="(message, type) => emit('notification', message, type)"
          />
        </div>

      </div>

      <SettingsFooter
        :active-page="activePage"
        :active-settings-tab="activeSettingsTab"
        :has-unsaved-changes="hasUnsavedChanges"
        :saving="savingSettings"
        :invalid="pageInvalid"
        @reset="confirmKind = 'reset'"
        @save="saveActiveSettings"
      />
    </main>

    <!-- 確認對話方塊 -->
    <SettingsConfirmDialog
      :open="!!confirmKind"
      :title="confirmDialogTitle"
      :message="confirmDialogMessage"
      :danger="confirmDialogDanger"
      @confirm="confirmAction"
      @cancel="cancelConfirm"
    />

  </div>
</template>

<script setup>
import ConversationPanel from './ConversationPanel.vue'
import { computed, defineAsyncComponent, ref, watch, onMounted } from 'vue'
import { useI18n } from '../composables/useI18n'
import { useRuntimeSettings } from '../composables/useRuntimeSettings'
import SettingsConfirmDialog from './settings/SettingsConfirmDialog.vue'
import { useAssetTrash } from '../composables/useAssetTrash.js'
import { useSettingsNavigation } from '../composables/useSettingsNavigation.js'
import AvatarProfiles from './AvatarProfiles.vue'
import RoleComposition from './RoleComposition.vue'
import IdleGreetingSettings from './IdleGreetingSettings.vue'
import SettingsStagePreview from './settings/SettingsStagePreview.vue'
import SettingsVoiceAndQuota from './settings/SettingsVoiceAndQuota.vue'
import SettingsVisitorCard from './settings/SettingsVisitorCard.vue'
import SettingsVadCard from './settings/SettingsVadCard.vue'
import SettingsSttCard from './settings/SettingsSttCard.vue'
import SettingsAvatarTab from './settings/SettingsAvatarTab.vue'
import SettingsStageTab from './settings/SettingsStageTab.vue'
import SettingsExperienceTab from './settings/SettingsExperienceTab.vue'
import SettingsFooter from './settings/SettingsFooter.vue'
import SettingsSystemStatus from './settings/SettingsSystemStatus.vue'
import { useKnowledgeStatus } from '../composables/useKnowledgeStatus.js'

const KnowledgeWorkbench = defineAsyncComponent(() => import('./KnowledgeWorkbench.vue'))
const VoiceTrainingWorkbench = defineAsyncComponent(() => import('./voice-training/VoiceTrainingWorkbench.vue'))

const { t } = useI18n()
const props = defineProps({
  sessionId: { type: Number, default: 0 },
  isConnected: {
    type: Boolean,
    default: false
  },
  themePreference: {
    type: String,
    default: 'system'
  },
  connectionStatus: {
    type: String,
    default: 'disconnected'
  },
  llmPartialGpu: {
    type: Boolean,
    default: false
  },
  initialTab: {
    type: String,
    default: 'roles'
  }
})

const emit = defineEmits([
  'settings-changed',
  'notification',
  'request-disconnect',
  'avatar-ready',
  'close-settings',
  'conversation-summary'
])

const showSettings = ref(true)
const isFullBleed = ref(true)
const compositionRef = ref(null)
const compositionDirtyCount = computed(() => compositionRef.value?.dirtyCount || 0)
const profilesRef = ref(null)
const greetingRef = ref(null)
const experienceRef = ref(null)
const { knowledgeStatus, updateKnowledgeStatus, loadKnowledgeStatus } = useKnowledgeStatus()
const settingsContentRef = ref(null)
const {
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
} = useSettingsNavigation({ initialTab: props.initialTab, t, settingsContentRef })

// The panel keeps the only handle on the apply actions; the cards and tabs emit `apply`.
const {
  runtime,
  loadingSettings,
  settingsError,
  loadBackgrounds,
  deleteBackground,
  restoreBackground,
  deleteCharacter,
  loadArchivedCharacters,
  restoreCharacter,
  permanentlyDeleteCharacter,
  applyMouthQuality,
  qualityDirty,
  visitorResetError,
  visitorDirty,
  stageCaptionLengthError,
  boardSizeError,
  stageDirty,
  avatarDirty,
  isStageConfiguring,
  loadRuntimeSettings,
  loadOllamaModels,
  applyStageSettings,
  applyAvatar,
  applyVisitorSettings,
  vad,
  vadDraft,
  vadDirty,
  applyVadSettings,
  sttDirty,
  applySttSettings
} = useRuntimeSettings()

const notifyError = (error) => emit('notification', error.message, 'error')

// 角色組合 asks to edit a profile, e.g. its voice: open it in the first segment.
const editRoleProfile = (profileId, section) => {
  selectRoleSegment('profiles')
  profilesRef.value?.openProfile(profileId, section)
}

const handleApplyMouthQuality = async () => {
  try {
    await applyMouthQuality()
    emit('notification', t('notifications.qualityApplied'), 'success')
  } catch (error) { notifyError(error) }
}

const handleApplyStage = async () => {
  try {
    await applyStageSettings()
    emit('notification', t('notifications.stageSettingsUpdated'), 'success')
  } catch (error) { notifyError(error) }
}

const applyAvatarChange = async () => {
  try {
    const data = await applyAvatar()
    if (data.pending) {
      emit('notification', '設定已儲存，待控制台與舞台皆斷線後套用。', 'success')
      return
    }
    emit('avatar-ready')
    emit('notification', t('notifications.avatarSwitched'), 'success')
  } catch (error) { notifyError(error) }
}

const handleApplyVisitorSettings = async () => {
  try {
    await applyVisitorSettings()
    emit('notification', '訪客清場時間已套用', 'success')
  } catch (error) { notifyError(error) }
}

const handleApplyVad = async () => {
  try {
    vadDraft.type = 'silero'
    const data = await applyVadSettings()
    if (data.pending) {
      emit('notification', '收音設定已儲存，待兩端斷線後套用。', 'success')
      return
    }
    if (data.warmup_error) {
      emit('notification', data.warmup_error, 'warning')
      return
    }
    emit('notification', `${t('notifications.vadSwitched')}: Silero VAD`, 'success')
  } catch (error) { notifyError(error) }
}

const applySttChange = async () => {
  try {
    const data = await applySttSettings()
    if (data.pending) {
      emit('notification', '設定已儲存，待控制台與舞台皆斷線後套用。', 'success')
      return
    }
    emit('notification', t('settings.speech.sttApplied'), 'success')
  } catch (error) { notifyError(error) }
}

const savingSettings = ref(false)
const pageInvalid = computed(() => (activePage.value === 'interaction' && visitorResetError.value) || (activePage.value === 'stage' && (stageCaptionLengthError.value || boardSizeError.value)))
const hasUnsavedChanges = computed(() => {
  const states = {
    roles: profilesRef.value?.dirty || profilesRef.value?.pendingApply,
    greeting: greetingRef.value?.dirty,
    stage: stageDirty.value,
    interaction: visitorDirty.value || vadDirty.value || sttDirty.value,
    avatar: avatarDirty.value || qualityDirty.value
  }
  return Boolean(states[activePage.value])
})

const saveActiveSettings = async () => {
  if (savingSettings.value) return
  savingSettings.value = true
  try {
    const tab = activePage.value
    if (tab === 'stage' && stageDirty.value) await applyStageSettings()
    if (tab === 'interaction') {
      if (visitorDirty.value) await applyVisitorSettings()
      if (vadDirty.value) await applyVadSettings()
      if (sttDirty.value) await applySttSettings()
    }
    if (tab === 'avatar') {
      if (qualityDirty.value) await applyMouthQuality()
      if (avatarDirty.value) await applyAvatarChange()
    }
    if (tab === 'experience') experienceRef.value?.persistLocalSettings()
    emit('notification', '本頁設定已儲存並套用', 'success')
  } catch (error) { notifyError(error) }
  finally { savingSettings.value = false }
}

const {
  confirmKind,
  confirmDialogTitle,
  confirmDialogMessage,
  confirmDialogDanger,
  cancelConfirm,
  confirmAction,
  requestDeleteBackground,
  handleRestoreBackground,
  requestDeleteAvatar,
  handleRestoreAvatar,
  requestPermanentlyDeleteAvatar
} = useAssetTrash({
  t,
  notify: (message, type) => emit('notification', message, type),
  deleteBackground,
  restoreBackground,
  deleteCharacter,
  restoreCharacter,
  permanentlyDeleteCharacter,
  confirmOther: (kind) => {
    if (kind === 'reset') experienceRef.value?.resetSettings()
    else if (kind === 'avatar') applyAvatarChange()
  }
})

const loadRuntimePanel = async () => {
  loadKnowledgeStatus()
  const [runtimeResult] = await Promise.allSettled([
    loadRuntimeSettings(),
    loadOllamaModels()
  ])
  if (runtimeResult.status === 'fulfilled') {
    await loadBackgrounds().catch((error) => console.error('Failed to load backgrounds:', error))
    await loadArchivedCharacters().catch((error) => console.error('Failed to load archived avatars:', error))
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

onMounted(loadRuntimePanel)

watch(activeSettingsTab, (tab) => {
  isStageConfiguring.value = (tab === 'stage')
}, { immediate: true })

const openSettings = (tab = 'roles') => {
  if (typeof tab === 'string') selectSettingsTab(tab)
  showSettings.value = true
}

const closeSettings = () => {
  emit('close-settings')
}

const toggleSettings = () => {
  showSettings.value = !showSettings.value
}

defineExpose({
  openSettings,
  closeSettings,
  toggleSettings,
  showSettings,
  isFullBleed,
  activeSettingsTab,
  selectSettingsTab
})
</script>

<style scoped>
.unified-role-panel { display: block; }

/* 16:9 一屏版面：整頁元件填滿分頁高度，由元件內的區塊各自捲動 */
@media (min-width: 1280px) and (min-height: 640px) {
  .unified-role-panel { display: flex; flex-direction: column; }
  .unified-role-panel > .conversation-panel { flex: 0 1 auto; min-height: 0; overflow-y: auto; }
  .unified-role-panel > .role-settings,
  .unified-role-panel > .kw-root,
  .unified-role-panel > .idle-greeting-settings,
  .unified-role-panel > .vt-root { flex: 1 1 0; min-height: 0; }
  .role-workspace > .role-page-head { flex: none; }
  .role-workspace > .role-seg-panel:not(.settings-category-panel) { flex: 1 1 0; min-height: 0; display: flex; flex-direction: column; }
  .role-seg-panel > .role-settings,
  .role-seg-panel > .role-compose { flex: 1 1 0; min-height: 0; }
}

/* 數位人、AI 與知識設定：標題與三個分頁（設定檔｜角色組合與交接｜訪客互動與語音辨識） */
.role-page-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 12px; min-width: 0; }
.role-page-title { min-width: 0; }
.role-page-title h2 { font-size: 22px; font-weight: 700; line-height: 1.25; margin: 0; }
.role-page-title p { font-size: 12px; color: var(--text-3); margin: 2px 0 0; }
.role-segs { display: inline-flex; flex-wrap: wrap; padding: 3px; border-radius: var(--radius-md); background: var(--bg-sunken); border: 1px solid var(--border); flex: none; max-width: 100%; }
.role-segs button { border: 0; background: none; min-height: 34px; padding: 0 16px; border-radius: 7px; cursor: pointer; color: var(--text-2); font-size: 13px; font-weight: 600; white-space: nowrap; display: inline-flex; align-items: center; gap: 8px; transition: background var(--anim-fast), color var(--anim-fast); }
.role-segs button:hover { color: var(--text); }
.role-segs button[aria-selected="true"] { background: var(--bg-surface); color: var(--text); box-shadow: var(--shadow-1); }
.role-segs button:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.role-seg-count { font-size: 11px; padding: 0 6px; border-radius: 999px; background: var(--warn-surface); color: var(--warn); border: 1px solid var(--warn-border); }
.role-seg-panel { min-width: 0; }
@media (max-width: 1366px) { .role-page-title p { display: none; } }
@media (max-height: 820px) { .role-page-head { margin-bottom: 8px; } .role-page-title h2 { font-size: 18px; } }

.runtime-state-banner,
.settings-error-banner {
  flex: none;
  margin-bottom: 16px;
}
.runtime-state-banner { align-items: center; }

.btn-retry {
  margin-left: auto;
  flex-shrink: 0;
  padding: 6px 12px;
  color: var(--text-primary);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  font-weight: 600;
}
</style>
