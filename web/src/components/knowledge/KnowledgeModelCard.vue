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
          {{ model.source === 'curated' ? '官方精選' : '本機自訂' }}
        </span>
        <span v-if="model.active" class="status-chip is-ok">
          <span class="status-dot" aria-hidden="true"></span>
          使用中
        </span>
      </div>
    </div>

    <dl class="kw-model-specs">
      <div><dt>語系</dt><dd>{{ model.languages || '—' }}</dd></div>
      <div><dt>向量維度</dt><dd class="num">{{ model.dim }}</dd></div>
      <div><dt>池化</dt><dd class="mono">{{ model.pooling }}</dd></div>
      <div><dt>大小</dt><dd class="num">{{ model.size_label || formatBytes(model.total_bytes) }}</dd></div>
      <div><dt>授權</dt><dd>{{ model.license || '自行確認' }}</dd></div>
    </dl>

    <!-- Download progress bar -->
    <div v-if="model.download_status === 'downloading'" class="kw-download-box" role="status">
      <div class="kw-download-row">
        <span>下載權重中…</span>
        <span class="num">{{ downloadPercent(model) }}%（{{ formatBytes(model.downloaded_bytes) }} / {{ formatBytes(model.total_bytes) }}）</span>
      </div>
      <div
        class="kw-progress"
        role="progressbar"
        :aria-valuenow="downloadPercent(model)"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-label="`下載 ${model.name}`"
      >
        <div class="kw-progress-fill" :style="{ width: `${downloadPercent(model)}%` }"></div>
      </div>
    </div>

    <p v-if="model.download_status === 'failed' && model.error" class="kw-field-error" role="alert">
      <i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>
      {{ model.error }}
    </p>

    <!-- Configurable dim and pooling for local custom models before activation -->
    <div v-if="model.source === 'local' && !model.active" class="kw-local-config">
      <div class="kw-field">
        <label :for="`kw-local-dim-${model.id}`" class="kw-field-label">向量維度 (64–8192)</label>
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
        <label :for="`kw-local-pooling-${model.id}`" class="kw-field-label">池化模式</label>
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
        :aria-label="`下載權重 ${model.name}`"
        :disabled="model.download_status === 'downloading' || downloadingModelId === model.id"
        :aria-busy="model.download_status === 'downloading' || downloadingModelId === model.id"
        @click="downloadModel(model)"
      >
        <i class="bi bi-cloud-download" aria-hidden="true"></i>
        {{ model.download_status === 'downloading' ? '下載中…' : '下載權重' }}
      </button>
      <button
        v-if="model.downloaded && !model.active"
        type="button"
        class="kw-btn primary small"
        :aria-label="`啟用模型 ${model.name}`"
        :disabled="Boolean(activatingModelId) || model.download_status === 'downloading'"
        :aria-busy="activatingModelId === model.id"
        @click="activateModel(model)"
      >
        <i class="bi bi-lightning-charge-fill" aria-hidden="true"></i>
        {{ activatingModelId === model.id ? '切換啟用中…' : '啟用此模型' }}
      </button>
      <button
        v-if="model.downloaded"
        type="button"
        class="kw-btn danger small"
        :aria-label="`刪除權重 ${model.name}`"
        :disabled="model.active || deletingModelId === model.id || model.download_status === 'downloading'"
        :aria-busy="deletingModelId === model.id"
        :title="model.active ? '目前使用中的嵌入模型不可刪除' : `刪除 ${model.filename}`"
        @click="deleteModelWeight(model)"
      >
        <i class="bi bi-trash3" aria-hidden="true"></i>
        {{ deletingModelId === model.id ? '刪除中…' : '刪除權重' }}
      </button>
    </div>
  </article>
</template>

<script setup>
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
