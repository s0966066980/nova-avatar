<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <header class="kw-hero">
    <div class="kw-hero-top">
      <div class="kw-hero-title">
        <div class="kw-title-line">
          <h2><i class="bi bi-database-fill-gear" aria-hidden="true"></i> {{ t('知識庫工作台') }}</h2>
          <span class="kw-engine-badge">
            <i class="bi bi-hdd-stack" aria-hidden="true"></i>
            {{ t('{0} 本機儲存', engineLabel) }}
          </span>
          <span class="status-chip" :class="healthChipClass" role="status">
            <span class="status-dot" aria-hidden="true"></span>
            {{ healthChipLabel }}
          </span>
        </div>
        <div class="kw-hero-meta">
          <span>
            <i class="bi bi-cpu" aria-hidden="true"></i>
            {{ t('嵌入模型：') }}<strong class="mono">{{ status.embedding_model || t('尚未設定') }}</strong>
            <template v-if="status.embedding_dim">{{ t('（{0} 維', status.embedding_dim) }}<template v-if="status.embedding_pooling"> · {{ status.embedding_pooling }}</template>{{ t('）') }}</template>
          </span>
          <span v-if="status.storage_path" class="kw-storage-path">
            <i class="bi bi-folder2-open" aria-hidden="true"></i>
            {{ t('儲存路徑：') }}<code class="mono">{{ status.storage_path }}</code>
          </span>
        </div>
      </div>

      <div class="kw-hero-right">
        <dl class="kw-kpis" :aria-label="t('知識庫統計')">
          <div>
            <dt>{{ t('知識庫') }}</dt>
            <dd class="num">{{ kpiDatasetCount }}</dd>
          </div>
          <div>
            <dt>{{ t('文件') }}</dt>
            <dd class="num">{{ kpiDocumentCount }}</dd>
          </div>
          <div>
            <dt>{{ t('片段') }}</dt>
            <dd class="num">{{ kpiChunkCount }}</dd>
          </div>
        </dl>
        <button
          type="button"
          class="kw-btn"
          :disabled="loadingStatus"
          :aria-busy="loadingStatus"
          @click="emit('refresh')"
        >
          <i class="bi bi-arrow-clockwise" :class="{ 'kw-spin': loadingStatus }" aria-hidden="true"></i>
          {{ loadingStatus ? t('檢查中…') : t('重新檢查') }}
        </button>
      </div>
    </div>

    <div class="kw-subnav-row">
      <div class="kw-subtabs" role="tablist" :aria-label="t('知識庫工作台分區')">
        <button
          v-for="(tab, index) in subTabs"
          :key="tab.id"
          :id="`kw-tab-${tab.id}`"
          type="button"
          role="tab"
          :aria-selected="activeTab === tab.id"
          :aria-controls="`kw-panel-${tab.id}`"
          :tabindex="activeTab === tab.id ? 0 : -1"
          @click="emit('update:activeTab', tab.id)"
          @keydown="handleSubTabKeydown($event, index)"
        >
          <i :class="tab.icon" aria-hidden="true"></i>
          {{ t(tab.label) }}
          <span v-if="tab.id === 'models' && needsReindexDatasets.length" class="kw-tab-badge">
            {{ t('{0} 待重建', needsReindexDatasets.length) }}
          </span>
        </button>
      </div>
      <p v-if="notice" class="kw-notice" role="status">
        <i class="bi bi-check-circle-fill" aria-hidden="true"></i>
        <span>{{ notice }}</span>
      </p>
    </div>
  </header>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { computed, inject, nextTick } from 'vue'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'

defineProps({
  activeTab: { type: String, required: true },
  engineLabel: { type: String, default: '' }
})
const emit = defineEmits(['update:activeTab', 'refresh'])

const { feedback, data } = inject(KNOWLEDGE_WORKBENCH)
const { notice } = feedback
const { status, loadingStatus, datasets, needsReindexDatasets } = data

const subTabs = [
  { id: 'datasets', icon: 'bi bi-journal-text', label: '知識庫與文本' },
  { id: 'models', icon: 'bi bi-cpu', label: '嵌入模型與權重' }
]

const kpiDatasetCount = computed(() => status.value.dataset_count || datasets.value.length)
const kpiDocumentCount = computed(() => status.value.document_count ?? 0)
const kpiChunkCount = computed(() => status.value.chunk_count ?? 0)

const healthChipClass = computed(() => {
  if (loadingStatus.value) return 'is-busy'
  if (status.value.ready) return 'is-ok'
  if (status.value.configured === false) return ''
  return 'is-warn'
})
const healthChipLabel = computed(() => {
  if (loadingStatus.value) return t('狀態檢查中…')
  if (status.value.ready) return t('引擎就緒')
  if (status.value.configured === false) return t('尚未啟用')
  return t('嵌入服務未就緒')
})

function handleSubTabKeydown(event, index) {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
  if (!step) return
  event.preventDefault()
  const next = subTabs[(index + step + subTabs.length) % subTabs.length].id
  emit('update:activeTab', next)
  nextTick(() => globalThis.document?.getElementById?.(`kw-tab-${next}`)?.focus?.())
}
</script>
