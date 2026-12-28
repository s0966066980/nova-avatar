<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div class="kw-root">
    <KnowledgeHero
      v-model:active-tab="activeTab"
      :engine-label="engineLabel"
      @refresh="refreshAll"
    />

    <!-- Focusable top error summary -->
    <div
      v-if="errorSummary"
      ref="errorSummaryRef"
      class="kw-error-summary status-banner is-danger"
      role="alert"
      tabindex="-1"
      aria-labelledby="kw-error-title"
    >
      <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
      <div class="kw-error-body">
        <strong id="kw-error-title">{{ errorSummary.title }}</strong>
        <p>{{ errorSummary.message }}</p>
        <a
          v-if="errorSummary.fieldId"
          :href="`#${errorSummary.fieldId}`"
          class="kw-error-link"
          @click.prevent="focusField(errorSummary.fieldId)"
        >
          {{ t('前往修正欄位') }}
        </a>
      </div>
      <div class="kw-error-actions">
        <button v-if="errorSummary.canRetry" type="button" class="kw-btn small" @click="refreshAll">
          {{ t('重新載入') }}
        </button>
        <button type="button" class="kw-btn small" @click="clearErrorSummary">
          {{ t('關閉提示') }}
        </button>
      </div>
    </div>

    <!-- Tab 1: Datasets and documents (two-column master-detail layout) -->
    <div
      v-show="activeTab === 'datasets'"
      id="kw-panel-datasets"
      class="kw-tabpanel"
      role="tabpanel"
      aria-labelledby="kw-tab-datasets"
    >
      <div class="kw-master-detail">
        <!-- Left column: dataset list and actions -->
        <KnowledgeDatasetList @select="selectDataset" />

        <!-- Right column: document manager, editor, chunk preview, and retrieval test -->
        <section class="kw-card kw-detail-card" :aria-label="t('知識庫文件與試測')">
          <div v-if="!selectedDataset" class="kw-empty kw-empty-large">
            <i class="bi bi-journal-richtext" aria-hidden="true"></i>
            <strong>{{ t('請先選擇或建立知識庫') }}</strong>
            <p>{{ t('從左側選擇一個知識庫即可上傳文件、新增 Markdown 筆記、預覽唯讀片段與測試檢索效果。') }}</p>
          </div>

          <KnowledgeDocumentPanel v-else :key="`${selectedDataset.id}:${panelEpoch}`" :dataset="selectedDataset" />
        </section>
      </div>
    </div>

    <!-- Tab 2: Embedding models and weights -->
    <KnowledgeModelsTab v-show="activeTab === 'models'" />
  </div>
</template>

<script setup>
import { t } from '../composables/useI18n.js'
import { computed, onMounted, onUnmounted, provide, ref, watch } from 'vue'
import KnowledgeDatasetList from './knowledge/KnowledgeDatasetList.vue'
import KnowledgeDocumentPanel from './knowledge/KnowledgeDocumentPanel.vue'
import KnowledgeHero from './knowledge/KnowledgeHero.vue'
import KnowledgeModelsTab from './knowledge/KnowledgeModelsTab.vue'
import { KNOWLEDGE_WORKBENCH, createKnowledgeWorkbench } from '../knowledge/workbench.js'

const props = defineProps({
  active: { type: Boolean, default: true }
})
const emit = defineEmits(['status-updated', 'notification'])

const activeTab = ref('datasets')

const workbench = createKnowledgeWorkbench(emit)
provide(KNOWLEDGE_WORKBENCH, workbench)
const {
  errorSummary, errorSummaryRef, clearErrorSummary, clearNotice, focusField
} = workbench.feedback
const { status, selectedDatasetId, selectedDataset, loadStatus, loadDatasets, loadDocuments } = workbench.data
const { loadModels, ensureModelPolling, stopModelPolling } = workbench.models

// Display-only fallback; the hero renders it.
const engineLabel = computed(() => status.value.engine || 'Haystack + Qdrant')

async function refreshAll() {
  clearErrorSummary()
  clearNotice()
  await loadStatus()
  await Promise.all([loadDatasets(), loadModels()])
}

// The document panel is keyed by dataset id plus an epoch bumped on every
// selection (including re-clicking the selected dataset), so its local state (editor,
// replace, chunk preview, retrieval test) resets with the selection.
const panelEpoch = ref(0)
function selectDataset(datasetId) {
  panelEpoch.value++
  selectedDatasetId.value = datasetId
  loadDocuments(datasetId)
}

watch(() => props.active, isActive => {
  if (isActive) ensureModelPolling()
  else stopModelPolling()
})

onMounted(() => {
  refreshAll()
})

onUnmounted(() => {
  workbench.feedback.markUnmounted()
  stopModelPolling()
})
</script>

<style src="./knowledge/workbench.css"></style>