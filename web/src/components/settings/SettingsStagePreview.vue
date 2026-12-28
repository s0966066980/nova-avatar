<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <section class="stage-live-preview-card stage-layout-preview">
    <span class="preview-title">
      <i class="bi bi-eye-fill" aria-hidden="true"></i> {{ t('9:16 舞台即時對照全景 (所見即所得)') }}
    </span>
    <div class="stage-preview-viewport">
      <div
        ref="stagePreviewRef" data-composer-canvas
        class="interactive-large-stage stage-direct-editor standalone-stage-preview"
        :data-board-style="selectedBoardStyle"
        @pointermove="moveStageDirectEdit"
        @pointerup="finishStageDirectEdit"
        @pointercancel="finishStageDirectEdit"
      >
        <img
          v-if="stageScenePreviewUrl"
          class="stage-preview-avatar"
          :src="stageScenePreviewUrl"
          :alt="t('{0} 數位人舞台預覽', stagePreviewAvatarName)"
        >
        <div v-else class="mini-avatar-shape"></div>
        <div class="stage-preview-mode"><span class="stage-preview-mode-dot"></span><span>{{ t('點擊開始收音') }}</span></div>
        <!-- 即時同步的浮動看板 -->
        <div
          class="mini-board-rect stage-preview-float-board"
          id="miniBoardRect"
          :class="`board-style-${selectedBoardStyle}`"
          :style="stagePreviewBoardStyle"
          role="button"
          tabindex="0"
          :aria-label="t('拖曳調整看板位置')"
          @pointerdown.stop.prevent="startStageDirectEdit('board', $event)"
        >
          <div class="stage-preview-board-header">
            <span>{{ t('回答看板') }}</span>
            <span class="stage-preview-count-pill">{{ t('預覽') }}</span>
          </div>
          <div class="stage-preview-board-content">
            <span class="stage-preview-kicker">ON SCREEN</span>
            <strong>{{ t('第一次展示，準備這四件事') }}</strong>
            <span class="stage-preview-source">{{ t('控制台預覽 · 對位置與大小') }}</span>
            <span class="stage-preview-item"><b>01</b> {{ t('選擇看板位置，避免遮擋人物與字幕。') }}</span>
            <span class="stage-preview-item"><b>02</b> {{ t('拖曳整張看板即可移動。') }}</span>
          </div>
        </div>
        <button
          type="button"
          class="stage-preview-board-open"
          :style="stagePreviewBoardOpenPresentation.style"
          :data-edge="stagePreviewBoardOpenPresentation.edge"
          :aria-label="t('拖曳調整展開看板按鈕位置')"
          @pointerdown.stop.prevent="startStageDirectEdit('board-open', $event)"
        ><span class="stage-board-open-icon" aria-hidden="true">{{ stagePreviewBoardOpenPresentation.icon }}</span> {{ t('展開看板') }}</button>
        <ConversationComposer v-if="composerDraft.composer_enabled" stage preview locale="zh-TW" :settings="composerDraft" :enabled="true"
          style="z-index:6;cursor:grab;touch-action:none" @pointerdown.stop.prevent="startStageDirectEdit('composer', $event)" />
        <div class="stage-preview-mic-wrap" :style="stagePreviewMicStyle">
          <button
            type="button"
            class="stage-preview-mic"
            :aria-label="t('拖曳調整麥克風位置')"
            @pointerdown.stop.prevent="startStageDirectEdit('mic', $event)"
          >
            <span class="stage-preview-ring"></span><span class="stage-preview-ring second"></span>
            <i class="bi bi-mic-fill"></i>
          </button>
          <span class="stage-preview-mic-hint">{{ t('直接說話') }}</span>
        </div>
        <div
          class="stage-preview-captions"
          :style="stagePreviewCaptionStyle"
          role="button"
          tabindex="0"
          :aria-label="t('拖曳調整即時字幕帶展示區域')"
          @pointerdown.stop.prevent="startStageDirectEdit('caption', $event)"
        >
          <span class="stage-preview-said">{{ t('準備好後，直接開始對話') }}</span>
          <div class="stage-preview-reply">{{ t('「即時字幕帶展示區域」') }}</div>
        </div>
      </div>
    </div>
    <span class="card-footnote">
      {{ t('可直接拖曳看板、麥克風或展開看板按鈕；放開後會套用並保存到數位人舞台。亦可用左側滑桿微調。') }}
    </span>
  </section>
</template>

<script setup>
// The 9:16 live stage preview of the stage tab. The board, microphone, caption and
// composer can be dragged on it; the new position goes into the shared runtime
// settings and is saved when the pointer is released. Saving stays with the panel
// (`applyStageSettings`), which keeps its own handle on the runtime settings.
import { t } from '../../composables/useI18n.js'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ConversationComposer from '../ConversationComposer.vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { composerGeometry } from '../../conversationAttachments.js'
import { avatarScenePreviewUrl } from '../../stage/scenePreview.js'
import {
  boardReopenPresentation,
  captionStyle,
  micStyle,
  placeStageBoard,
  previewScale,
  STAGE_CAPTION_RATIO
} from '../../stage/stageBoardLayout.js'

const props = defineProps({
  applyStageSettings: { type: Function, required: true }
})

const emit = defineEmits(['notification'])

const {
  runtime,
  selectedAvatarId,
  composerDraft,
  selectedCaptionX,
  selectedCaptionY,
  selectedCaptionWidth,
  selectedBoardStyle,
  selectedBoardWidth,
  selectedBoardHeight,
  selectedBoardTransparency,
  selectedBoardX,
  selectedBoardY,
  selectedBoardPreset,
  selectedBoardOpenX,
  selectedBoardOpenY,
  selectedMicX,
  selectedMicY,
  selectedMicPreset
} = useRuntimeSettings()

const stagePreviewRef = ref(null)
const stagePreviewSize = ref({ width: 405, height: 720 })
let stagePreviewObserver = null
const stageDirectEditTarget = ref('')
const stagePreviewAvatar = computed(() => {
  const avatarId = selectedAvatarId.value || runtime.avatar.avatar_id
  return runtime.characters.find((character) => character.id === avatarId) || null
})

const stageScenePreviewUrl = computed(() => avatarScenePreviewUrl(
  stagePreviewAvatar.value,
  runtime.stage?.background_id
))

const stagePreviewAvatarName = computed(() => (
  stagePreviewAvatar.value?.label || stagePreviewAvatar.value?.name || stagePreviewAvatar.value?.id || t('目前數位人')
))

const stagePreviewBoardStyle = computed(() => {
  const stageWidth = stagePreviewSize.value.width
  const stageHeight = stagePreviewSize.value.height
  const scale = previewScale(stageWidth, stageHeight)
  const box = placeStageBoard({
    stageW: stageWidth,
    stageH: stageHeight,
    targetW: Number(selectedBoardWidth.value),
    targetH: Number(selectedBoardHeight.value),
    x: Number(selectedBoardX.value),
    y: Number(selectedBoardY.value),
    scale,
    captionRatio: STAGE_CAPTION_RATIO
  })
  return {
    top: `${box.top}px`,
    left: `${box.left}px`,
    width: `${box.width}px`,
    height: `${box.height}px`,
    opacity: Math.max(0.2, 1 - Number(selectedBoardTransparency.value) / 100)
  }
})

const stagePreviewMicStyle = computed(() => micStyle(selectedMicX.value, selectedMicY.value))
const stagePreviewBoardOpenPresentation = computed(() => boardReopenPresentation(
  selectedBoardOpenX.value,
  selectedBoardOpenY.value
))
const stagePreviewCaptionStyle = computed(() => captionStyle(
  selectedCaptionX.value,
  selectedCaptionY.value,
  selectedCaptionWidth.value
))

const measureStagePreview = () => {
  const stageNode = stagePreviewRef.value
  if (!stageNode?.clientWidth || !stageNode?.clientHeight) return
  stagePreviewSize.value = { width: stageNode.clientWidth, height: stageNode.clientHeight }
}

const observeStagePreview = () => {
  stagePreviewObserver?.disconnect()
  if (!window.ResizeObserver) return
  stagePreviewObserver = new ResizeObserver(measureStagePreview)
  if (stagePreviewRef.value) stagePreviewObserver.observe(stagePreviewRef.value)
  measureStagePreview()
}

const clampPercent = (value) => Math.max(0, Math.min(100, Math.round(value)))

const startStageDirectEdit = (target, event) => {
  stageDirectEditTarget.value = target
  event.currentTarget.setPointerCapture?.(event.pointerId)
}

const moveStageDirectEdit = (event) => {
  const target = stageDirectEditTarget.value
  const rect = stagePreviewRef.value?.getBoundingClientRect()
  if (!target || !rect?.width || !rect?.height) return

  if (target === 'composer') {
    const box = composerGeometry(composerDraft, stagePreviewSize.value.width, stagePreviewSize.value.height)
    composerDraft.composer_x = clampPercent(((event.clientX - rect.left) / rect.width * stagePreviewSize.value.width - box.width / 2 - box.pad) / Math.max(1, stagePreviewSize.value.width - box.width - box.pad * 2) * 100)
    composerDraft.composer_y = clampPercent(((event.clientY - rect.top) / rect.height * stagePreviewSize.value.height - box.height / 2 - box.pad) / Math.max(1, stagePreviewSize.value.height - box.height - box.pad * 2) * 100)
    return
  }
  const x = ((event.clientX - rect.left) / rect.width) * 100
  const y = ((event.clientY - rect.top) / rect.height) * 100
  if (target === 'mic') {
    selectedMicX.value = clampPercent(x)
    selectedMicY.value = clampPercent(y)
    selectedMicPreset.value = 'custom'
    return
  }
  if (target === 'board-open') {
    selectedBoardOpenX.value = clampPercent(x)
    selectedBoardOpenY.value = clampPercent(y)
    return
  }
  if (target === 'caption') {
    selectedCaptionX.value = clampPercent(x)
    selectedCaptionY.value = clampPercent(y)
    return
  }

  const stageWidth = rect.width
  const stageHeight = rect.height
  const scale = previewScale(stageWidth, stageHeight)
  const box = placeStageBoard({
    stageW: stageWidth,
    stageH: stageHeight,
    targetW: Number(selectedBoardWidth.value),
    targetH: Number(selectedBoardHeight.value),
    x: Number(selectedBoardX.value),
    y: Number(selectedBoardY.value),
    scale,
    captionRatio: STAGE_CAPTION_RATIO
  })
  const stageX = ((event.clientX - rect.left) / rect.width) * stageWidth
  const stageY = ((event.clientY - rect.top) / rect.height) * stageHeight
  const maxX = Math.max(1, stageWidth - box.inset * 2 - box.width)
  const maxY = Math.max(1, stageHeight - box.captionH - box.inset - box.height)
  selectedBoardX.value = clampPercent(((stageX - box.inset - box.width / 2) / maxX) * 100)
  selectedBoardY.value = clampPercent(((stageY - box.inset - box.height / 2) / maxY) * 100)
  selectedBoardPreset.value = 'custom'
}

const finishStageDirectEdit = async () => {
  if (!stageDirectEditTarget.value) return
  stageDirectEditTarget.value = ''
  try {
    await props.applyStageSettings()
    emit('notification', t('舞台位置已套用。'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

onMounted(() => {
  observeStagePreview()
})

onUnmounted(() => {
  stagePreviewObserver?.disconnect()
})
</script>

<style scoped>
.preview-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--text-primary);
  display: flex;
  align-items: center;
  gap: 6px;
  text-align: center;
}
.preview-title i { color: var(--brand); }
</style>
