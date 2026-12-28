<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div
    id="kw-panel-models"
    class="kw-tabpanel"
    role="tabpanel"
    aria-labelledby="kw-tab-models"
  >
    <div class="kw-card kw-models-card">
      <!-- Embedding server status card -->
      <section class="kw-owned-card" :aria-label="t('嵌入服務執行狀態')">
        <div class="kw-card-head">
          <div>
            <h3>
              <i class="bi bi-cpu-fill" aria-hidden="true"></i>
              {{ embeddingServerTitle }}
            </h3>
            <p class="kw-subtitle">{{ t('管理本機 CPU 向量嵌入服務與 GGUF 權重檔（儲存於') }} <code>models/knowledge/</code>{{ t('）。') }}</p>
          </div>
          <div class="kw-btn-row">
            <span class="status-chip" :class="modelsCatalog.ready ? 'is-ok' : 'is-warn'">
              <span class="status-dot" aria-hidden="true"></span>
              {{ modelsCatalog.ready ? t('嵌入服務運作中') : t('嵌入服務未就緒') }}
            </span>
            <button
              type="button"
              class="kw-btn small"
              :disabled="loadingModels"
              :aria-busy="loadingModels"
              @click="loadModels"
            >
              <i class="bi bi-arrow-clockwise" :class="{ 'kw-spin': loadingModels }" aria-hidden="true"></i>
              {{ t('重新掃描權重') }}
            </button>
          </div>
        </div>

        <dl class="kw-kv-grid">
          <div>
            <dt>{{ t('管理模式') }}</dt>
            <dd>{{ embeddingManagementMode }}</dd>
          </div>
          <div>
            <dt>{{ t('端點網址') }}</dt>
            <dd class="mono">{{ modelsCatalog.embedding_url || status.embedding_url || '—' }}</dd>
          </div>
          <div>
            <dt>{{ t('行程 PID') }}</dt>
            <dd class="mono">{{ modelsCatalog.embedding_pid ?? status.embedding_pid ?? t('未啟動') }}</dd>
          </div>
          <div>
            <dt>{{ t('目前模型與維度') }}</dt>
            <dd class="mono">
              {{ modelsCatalog.active_model_id || status.embedding_model || t('未啟用') }}
              <template v-if="status.embedding_dim"> {{ t('· {0} 維', status.embedding_dim) }}</template>
              <template v-if="status.embedding_pooling"> · {{ status.embedding_pooling }}</template>
            </dd>
          </div>
        </dl>

        <div class="status-banner" role="status">
          <i class="bi bi-info-circle-fill" aria-hidden="true"></i>
          <span>{{ t('切換或重建索引期間不中斷舞台對話，將自動降級一般回答。') }}</span>
        </div>

        <div v-if="needsReindexDatasets.length" class="status-banner is-warn kw-reindex-all-banner" role="status">
          <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>
          <div class="kw-reindex-all-copy">
            <strong>{{ t('有 {0} 個知識庫需重建索引', needsReindexDatasets.length) }}</strong>
            <p>{{ needsReindexDatasets.map(d => d.name).join(t('、')) }}</p>
          </div>
          <button
            type="button"
            class="kw-btn primary"
            :disabled="!status.ready || reindexingAll"
            :aria-busy="reindexingAll"
            @click="reindexAllDatasets"
          >
            <i class="bi bi-arrow-repeat" :class="{ 'kw-spin': reindexingAll }" aria-hidden="true"></i>
            {{ reindexingAll ? t('批次重建索引中…') : t('一鍵重建所有待更新知識庫') }}
          </button>
        </div>
      </section>

      <!-- Curated and local custom model catalog -->
      <section class="kw-section" :aria-label="t('嵌入模型與 GGUF 權重清單')">
        <div class="kw-section-head">
          <h4><i class="bi bi-box-seam" aria-hidden="true"></i> {{ t('可用嵌入模型與本機 GGUF 權重') }}</h4>
          <span class="kw-hint">{{ t('僅從白名單官方 Hugging Face 儲存庫下載，或自動掃描') }} <code>models/knowledge/*.gguf</code></span>
        </div>

        <p v-if="loadingModels && !modelsCatalog.models.length" class="kw-hint" role="status">{{ t('正在載入嵌入模型目錄…') }}</p>
        <div v-else-if="!modelsCatalog.models.length" class="kw-empty">
          <i class="bi bi-box" aria-hidden="true"></i>
          <strong>{{ t('尚無可用嵌入模型') }}</strong>
          <p>{{ t('請確認系統嵌入模型目錄設定，或將 `.gguf` 權重放入') }} <code>models/knowledge/</code> {{ t('後重新掃描。') }}</p>
        </div>

        <div v-else class="kw-models-grid">
          <KnowledgeModelCard
            v-for="model in modelsCatalog.models"
            :key="model.id"
            :model="model"
          />
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { computed, inject } from 'vue'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'
import KnowledgeModelCard from './KnowledgeModelCard.vue'

const { data, models } = inject(KNOWLEDGE_WORKBENCH)
const { status, needsReindexDatasets, reindexingAll, reindexAllDatasets } = data
const { modelsCatalog, loadingModels, loadModels } = models

const embeddingServerTitle = computed(() => {
  if (modelsCatalog.value.embedding_owned) return t('Owned llama-server 執行中')
  if (modelsCatalog.value.ready) return t('外部嵌入服務已連線')
  return t('本機嵌入服務未啟動')
})

const embeddingManagementMode = computed(() => {
  if (modelsCatalog.value.embedding_owned) return t('Owned 受控行程')
  if (modelsCatalog.value.ready) return t('外部嵌入服務')
  return t('本機受控（未啟動）')
})
</script>
