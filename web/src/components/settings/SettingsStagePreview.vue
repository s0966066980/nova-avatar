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
    <div class="mode-pills-wrap" role="group" :aria-label="t('預覽時機')">
      <button v-for="item in moments" :key="item.id" type="button" class="mode-pill-btn" :class="{ active: moment === item.id }"
        :aria-pressed="moment === item.id" @click="moment = item.id">{{ t(item.label) }}</button>
    </div>
    <div class="stage-preview-viewport">
      <div
        ref="stagePreviewRef" data-composer-canvas
        class="interactive-large-stage stage-direct-editor standalone-stage-preview"
        :data-board-style="selectedBoardStyle"
        :data-view="moment === 'speaking' ? 'speaking' : 'idle'"
        :data-composer="moment === 'typing' ? 'open' : null"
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
        <!-- 即時同步的浮動看板 -->
        <div class="stage-board-layer">
          <div
            v-show="moment === 'speaking'"
            ref="boardRef"
            class="float-board"
            id="miniBoardRect"
            :style="stagePreviewBoardStyle"
            role="button"
            tabindex="0"
            :aria-label="t('拖曳調整看板位置')"
            @pointerdown.stop.prevent="startStageDirectEdit('board', $event)"
          >
            <ol class="board-list">
              <li v-for="(item, index) in STAGE_BOARD_PREVIEW_ITEMS" :key="item.title" class="board-item">
                <span class="item-number">{{ index + 1 }}</span>
                <div><p class="item-title">{{ stageText(item.title, locale) }}</p><p class="item-body">{{ stageText(item.body, locale) }}</p></div>
              </li>
            </ol>
            <span class="board-close"><i class="bi bi-x-lg" aria-hidden="true"></i></span>
          </div>
        </div>
        <button
          v-show="moment !== 'speaking'"
          type="button"
          class="stage-preview-board-open"
          :style="stagePreviewBoardOpenPresentation.style"
          :data-edge="stagePreviewBoardOpenPresentation.edge"
          :aria-label="t('拖曳調整展開看板按鈕位置')"
          @pointerdown.stop.prevent="startStageDirectEdit('board-open', $event)"
        ><i class="bi bi-card-list" aria-hidden="true"></i></button>
        <ConversationComposer v-if="moment === 'typing'" stage preview locale="zh-TW" :settings="composerDraft" :enabled="true"
          style="z-index:6;cursor:grab;touch-action:none" @pointerdown.stop.prevent="startStageDirectEdit('composer', $event)" />
        <div class="stage-controls" inert>
          <div class="stage-controls-grid">
            <div class="follow-ups"><span class="follow-up">{{ t('回答後 AI 提供的延伸詢問') }}</span></div>
            <div class="ask-pictures">
              <span v-for="(item, index) in pictures" :key="index" class="ask-picture" :style="{ '--ask-color': item.color }"><i :class="`bi bi-${item.icon}`" aria-hidden="true"></i></span>
            </div>
            <span class="stage-mic">
              <i class="bi bi-mic-fill mic-ready" aria-hidden="true"></i><i class="bi bi-stop-fill mic-stop" aria-hidden="true"></i>
            </span>
            <span class="stage-caption reply">{{ t('回答時，這裡顯示兩行字幕') }}</span>
          </div>
        </div>
      </div>
    </div>
    <span class="card-footnote">
      {{ t('可直接拖曳看板、看板圖示或輸入框；放開後會套用並保存到數位人舞台。亦可用左側滑桿微調。') }}
    </span>
  </section>
</template>

<script setup>
// The 9:16 live stage preview of the stage tab. The board and composer can be dragged on it; the new position goes into the shared runtime
// settings and is saved when the pointer is released. Saving stays with the panel
// (`applyStageSettings`), which keeps its own handle on the runtime settings.
import { t, useI18n } from '../../composables/useI18n.js'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import ConversationComposer from '../ConversationComposer.vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { composerGeometry } from '../../conversationAttachments.js'
import { stageText } from '../../stage/stageLocale.js'
import { avatarScenePreviewUrl } from '../../stage/scenePreview.js'
import {
  boardReopenPresentation,
  boardTop,
  placeStageBoard,
  previewScale,
  STAGE_BOARD_PREVIEW_ITEMS,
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
  askDraft,
  selectedBoardStyle,
  selectedBoardWidth,
  selectedBoardHeight,
  selectedBoardTransparency,
  selectedBoardX,
  selectedBoardY,
  selectedBoardPreset,
  selectedBoardOpenX,
  selectedBoardOpenY
} = useRuntimeSettings()

const { locale } = useI18n()
const stagePreviewRef = ref(null)
const pictures = computed(() => askDraft.sets[askDraft.active]?.items || [])
// The board, the pictures and the text box are never on the stage together: show the one being edited.
const moment = ref('idle')
const moments = computed(() => [
  { id: 'idle', label: '等待提問' }, { id: 'speaking', label: '回答中' },
  ...(composerDraft.composer_enabled ? [{ id: 'typing', label: '文字輸入' }] : [])
])
watch([selectedBoardStyle, selectedBoardWidth, selectedBoardHeight, selectedBoardTransparency, selectedBoardX, selectedBoardY], () => { moment.value = 'speaking' })
watch(() => JSON.stringify([askDraft, selectedBoardOpenX.value, selectedBoardOpenY.value]), () => { moment.value = 'idle' })
watch(() => JSON.stringify(composerDraft), () => { moment.value = composerDraft.composer_enabled ? 'typing' : 'idle' })
const stagePreviewSize = ref({ width: 405, height: 720 })
const boardRef = ref(null)
const boardHeight = ref(0)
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
    top: `${boardTop(box, boardHeight.value, Number(selectedBoardY.value))}px`,
    left: `${box.left}px`,
    width: `${box.width}px`,
    maxHeight: `${box.height}px`,
    '--board-alpha': 1 - Number(selectedBoardTransparency.value) / 100
  }
})

const stagePreviewBoardOpenPresentation = computed(() => boardReopenPresentation(
  selectedBoardOpenX.value,
  selectedBoardOpenY.value
))
const measureStagePreview = () => {
  const stageNode = stagePreviewRef.value
  if (!stageNode?.clientWidth || !stageNode?.clientHeight) return
  stagePreviewSize.value = { width: stageNode.clientWidth, height: stageNode.clientHeight }
}

const observeStagePreview = () => {
  stagePreviewObserver?.disconnect()
  if (!window.ResizeObserver) return
  stagePreviewObserver = new ResizeObserver(() => {
    measureStagePreview()
    boardHeight.value = boardRef.value?.offsetHeight || boardHeight.value
  })
  if (boardRef.value) stagePreviewObserver.observe(boardRef.value)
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
  if (target === 'board-open') {
    selectedBoardOpenX.value = clampPercent(x)
    selectedBoardOpenY.value = clampPercent(y)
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
  const height = Math.min(boardHeight.value, box.height)
  const maxX = Math.max(1, stageWidth - box.side * 2 - box.width)
  const maxY = Math.max(1, stageHeight - box.captionH - box.ceiling - height)
  selectedBoardX.value = clampPercent(((stageX - box.side - box.width / 2) / maxX) * 100)
  selectedBoardY.value = clampPercent(((stageY - box.ceiling - height / 2) / maxY) * 100)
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
.mode-pills-wrap { align-self: center; }
</style>
