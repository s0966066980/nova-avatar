<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <article
    class="kw-model-card"
    :class="{ 'is-active': model.active }"
  >
    <div class="kw-model-head">
      <div class="kw-model-title">
        <strong>{{ model.name }}</strong>
        <code class="mono kw-model-file">{{ model.filename }}</code>
      </div>
      <div class="kw-model-badges">
        <span class="kw-source-badge" :class="model.source === 'curated' ? 'is-curated' : 'is-local'">
          {{ model.source === 'curated' ? t('官方精選') : t('本機自訂') }}
        </span>
        <span v-if="model.active" class="status-chip is-ok">
          <span class="status-dot" aria-hidden="true"></span>
          {{ t('使用中') }}
        </span>
      </div>
    </div>

    <dl class="kw-model-specs">
      <div><dt>{{ t('語系') }}</dt><dd>{{ model.languages || '—' }}</dd></div>
      <div><dt>{{ t('向量維度') }}</dt><dd class="num">{{ model.dim }}</dd></div>
      <div><dt>{{ t('池化') }}</dt><dd class="mono">{{ model.pooling }}</dd></div>
      <div><dt>{{ t('大小') }}</dt><dd class="num">{{ model.size_label || formatBytes(model.total_bytes) }}</dd></div>
      <div><dt>{{ t('授權') }}</dt><dd>{{ model.license || t('自行確認') }}</dd></div>
    </dl>

    <!-- Download progress bar -->
    <div v-if="model.download_status === 'downloading'" class="kw-download-box" role="status">
      <div class="kw-download-row">
        <span>{{ t('下載權重中…') }}</span>
        <span class="num">{{ t('{0}%（{1} / {2}）', downloadPercent(model), formatBytes(model.downloaded_bytes), formatBytes(model.total_bytes)) }}</span>
      </div>
      <div
        class="kw-progress"
        role="progressbar"
        :aria-valuenow="downloadPercent(model)"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-label="t('下載 {0}', model.name)"
      >
        <div class="kw-progress-fill" :style="{ width: `${downloadPercent(model)}%` }"></div>
      </div>
    </div>

    <p v-if="model.download_status === 'failed' && model.error" class="kw-field-error" role="alert">
      <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
      {{ t(model.error) }}
    </p>

    <!-- Configurable dim and pooling for local custom models before activation -->
    <div v-if="model.source === 'local' && !model.active" class="kw-local-config">
      <div class="kw-field">
        <label :for="`kw-local-dim-${model.id}`" class="kw-field-label">{{ t('向量維度 (64–8192)') }}</label>
        <input
          :id="`kw-local-dim-${model.id}`"
          v-model.number="localOverrides[model.id].dim"
          type="number"
          min="64"
          max="8192"
          class="kw-input"
        >
      </div>
      <div class="kw-field">
        <label :for="`kw-local-pooling-${model.id}`" class="kw-field-label">{{ t('池化模式') }}</label>
        <select
          :id="`kw-local-pooling-${model.id}`"
          v-model="localOverrides[model.id].pooling"
          class="kw-select"
        >
          <option value="cls">cls</option>
          <option value="mean">mean</option>
          <option value="last">last</option>
        </select>
      </div>
    </div>

    <div class="kw-model-actions">
      <button
        v-if="!model.downloaded && model.source === 'curated'"
        type="button"
        class="kw-btn primary small"
        :aria-label="t('下載權重 {0}', model.name)"
        :disabled="model.download_status === 'downloading' || downloadingModelId === model.id"
        :aria-busy="model.download_status === 'downloading' || downloadingModelId === model.id"
        @click="downloadModel(model)"
      >
        <i class="bi bi-cloud-download" aria-hidden="true"></i>
        {{ model.download_status === 'downloading' ? t('下載中…') : t('下載權重') }}
      </button>
      <button
        v-if="model.downloaded && !model.active"
        type="button"
        class="kw-btn primary small"
        :aria-label="t('啟用模型 {0}', model.name)"
        :disabled="Boolean(activatingModelId) || model.download_status === 'downloading'"
        :aria-busy="activatingModelId === model.id"
        @click="activateModel(model)"
      >
        <i class="bi bi-lightning-charge-fill" aria-hidden="true"></i>
        {{ activatingModelId === model.id ? t('切換啟用中…') : t('啟用此模型') }}
      </button>
      <button
        v-if="model.downloaded"
        type="button"
        class="kw-btn danger small"
        :aria-label="t('刪除權重 {0}', model.name)"
        :disabled="model.active || deletingModelId === model.id || model.download_status === 'downloading'"
        :aria-busy="deletingModelId === model.id"
        :title="model.active ? t('目前使用中的嵌入模型不可刪除') : t('刪除 {0}', model.filename)"
        @click="deleteModelWeight(model)"
      >
        <i class="bi bi-trash3" aria-hidden="true"></i>
        {{ deletingModelId === model.id ? t('刪除中…') : t('刪除權重') }}
      </button>
    </div>
  </article>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { inject } from 'vue'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'
import { downloadPercent, formatBytes } from '../../knowledge/format.js'

defineProps({
  model: { type: Object, required: true }
})

const { models } = inject(KNOWLEDGE_WORKBENCH)
const {
  localOverrides, downloadingModelId, activatingModelId, deletingModelId,
  downloadModel, activateModel, deleteModelWeight
} = models
</script>
