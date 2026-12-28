<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <section class="kw-section kw-test-section" :aria-label="t('即時檢索試測')">
    <h4><i class="bi bi-search" aria-hidden="true"></i> {{ t('即時檢索試測') }}</h4>
    <p class="kw-hint">{{ t('針對「{0}」執行向量檢索，確認文件切分與相似度排序是否符合預期。', dataset.name) }}</p>
    <div class="kw-field">
      <label for="kw-test-question" class="kw-field-label">{{ t('測試問題') }}</label>
      <textarea
        id="kw-test-question"
        v-model="testQuestion"
        class="kw-textarea"
        rows="2"
        maxlength="2000"
        :placeholder="t('輸入訪客可能會問的問題，例如：請問開放時間與票價？')"
      ></textarea>
    </div>
    <div class="kw-btn-row">
      <button
        type="button"
        class="kw-btn primary"
        :disabled="testingRetrieval || !status.ready || !testQuestion.trim() || dataset.needs_reindex"
        :aria-busy="testingRetrieval"
        @click="runRetrievalTest"
      >
        <i class="bi bi-play-fill" aria-hidden="true"></i>
        {{ testingRetrieval ? t('檢索中…') : t('執行檢索試測') }}
      </button>
      <span v-if="dataset.needs_reindex" class="kw-hint">{{ t('請先重建此知識庫索引後再執行試測。') }}</span>
    </div>
    <div v-if="testResult" class="kw-test-results" role="status">
      <p class="kw-result-summary">
        {{ testResult.sources.length ? t('找到 {0} 段檢索參考', testResult.sources.length) : t('此知識庫內沒有找到相關片段') }}
      </p>
      <ol v-if="testResult.sources.length" class="kw-hit-list">
        <li v-for="(hit, idx) in testResult.sources" :key="idx" class="kw-hit-card">
          <div class="kw-hit-head">
            <strong>{{ hit.document_name || t('未命名文件') }}</strong>
            <span v-if="formatScore(hit.score)" class="kw-score-pill">{{ formatScore(hit.score) }}</span>
          </div>
          <p>{{ hit.content }}</p>
        </li>
      </ol>
    </div>
  </section>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { inject, ref } from 'vue'
import { knowledgeApi } from '../../knowledge/api.js'
import { formatScore } from '../../knowledge/format.js'
import { KNOWLEDGE_WORKBENCH } from '../../knowledge/workbench.js'

const props = defineProps({
  dataset: { type: Object, required: true }
})

const { feedback, data } = inject(KNOWLEDGE_WORKBENCH)
const { setErrorSummary, clearErrorSummary } = feedback
const { status } = data

// Local state; the parent keys this component by dataset id so it resets
// whenever the selection changes.
const testQuestion = ref('')
const testingRetrieval = ref(false)
const testResult = ref(null)

async function runRetrievalTest() {
  const question = testQuestion.value.trim()
  if (!question) return
  testingRetrieval.value = true
  testResult.value = null
  clearErrorSummary()
  try {
    const result = await knowledgeApi.testRetrieval(question, [props.dataset.id])
    testResult.value = result
  } catch (error) {
    setErrorSummary(t('檢索試測失敗'), error.message)
  } finally {
    testingRetrieval.value = false
  }
}
</script>
