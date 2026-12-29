<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<template>
  <div
    v-show="active"
    class="settings-category-panel greeting-tab-root"
    id="catPanel-greeting"
    role="tabpanel"
    aria-labelledby="railTab-greeting"
  >
    <header class="greeting-page-head greeting-save-bar">
      <div class="greeting-title-block">
        <h2>迎賓與推薦提問</h2>
        <p>獨立切換固定預寫與 AI 自動生成 Prompt；預覽為單次隔離呼叫，套用後於下一場新舞台連線／完整重置生效。</p>
      </div>
      <div class="greeting-save-meta">
        <span class="greeting-chip" :class="stageGreetingInvalid ? 'is-danger' : (stageDirty ? 'is-warn' : 'is-ok')">
          <span class="greeting-dot"></span>
          {{ stageGreetingInvalid ? '欄位待修正' : (stageDirty ? '草稿未套用' : '已同步舞台') }}
        </span>
        <button
          type="button"
          class="btn-apply-primary greeting-btn"
          :disabled="applyingStage || stageGreetingInvalid"
          @click="handleApplyStageWelcome"
        >
          <i class="bi" :class="applyingStage ? 'bi-arrow-repeat spin' : 'bi-check2'" aria-hidden="true"></i>
          套用歡迎詞與提問
        </button>
      </div>
    </header>

    <div class="greeting-layout-a">
      <div class="greeting-stack-col">
        <div
          class="status-banner greeting-banner"
          :class="{ 'is-warn': stageDirty }"
          role="status"
          aria-live="polite"
        >
          <i class="bi" :class="stageDirty ? 'bi-exclamation-circle' : 'bi-info-circle'" aria-hidden="true"></i>
          <div v-if="stageDirty">
            <strong>有尚未套用的迎賓設定。</strong>
            編輯與「預覽草稿」不會影響現場舞台；點擊上方「套用歡迎詞與提問」後才同步。
          </div>
          <div v-else>
            <strong>歡迎詞</strong>僅讀主數位人角色設定（不讀對話記憶、知識庫或交接工具）；
            <strong>推薦提問</strong>可選搭本角色已綁定知識庫前段摘要；全程獨立單次呼叫，<strong>不寫入對話記憶</strong>。
          </div>
        </div>

        <!-- 卡片 1：舞台歡迎詞 -->
        <section class="setting-card greeting-card">
          <div class="card-title-row">
            <div>
              <div class="card-title-text">
                <i class="bi bi-chat-square-quote" aria-hidden="true"></i>
                舞台歡迎詞
              </div>
              <div class="card-subtitle-desc">訪客點擊進場並解鎖音訊後呈現；支援雙模式切換與字數閘門。</div>
            </div>
            <span class="greeting-chip" :class="selectedWelcomeMode === 'ai' ? 'is-busy' : 'is-ok'">
              <span class="greeting-dot"></span>
              {{ selectedWelcomeMode === 'ai' ? 'AI 自動生成' : '固定預寫' }}
            </span>
          </div>

          <div class="greeting-content-modes" role="radiogroup" aria-label="舞台歡迎詞模式">
            <label class="greeting-mode-choice">
              <input
                type="radio"
                name="stage-welcome-mode"
                value="scripts"
                v-model="selectedWelcomeMode"
              >
              <div>
                <strong>固定預寫文案</strong>
                <span>0 延遲直接顯示，適合品牌或法務審定句。</span>
              </div>
            </label>
            <label class="greeting-mode-choice">
              <input
                type="radio"
                name="stage-welcome-mode"
                value="ai"
                v-model="selectedWelcomeMode"
              >
              <div>
                <strong>AI 自動生成（Prompt）</strong>
                <span>套用後於每場新舞台連線／完整重置生成。</span>
              </div>
            </label>
          </div>

          <template v-if="selectedWelcomeMode === 'scripts'">
            <div class="greeting-field">
              <div class="greeting-field-label">
                <label for="stage-welcome-text">歡迎詞內容</label>
                <span class="greeting-mono greeting-counter">{{ welcomeFixedLength }} / 500 字</span>
              </div>
              <textarea
                id="stage-welcome-text"
                class="greeting-textarea"
                rows="3"
                maxlength="500"
                v-model="selectedWelcomeText"
                placeholder="例如：歡迎來到展示現場，您可以直接說話或點選下方問題開始體驗。"
              ></textarea>
              <span class="greeting-hint">留空則進場不顯示歡迎氣泡。</span>
              <span v-if="stageWelcomeError" class="greeting-error" role="alert">舞台歡迎詞最多 500 字。</span>
            </div>
          </template>

          <template v-else>
            <div class="greeting-field">
              <div class="greeting-field-label">
                <label for="stage-welcome-prompt">AI 歡迎詞 Prompt</label>
                <span class="greeting-mono greeting-counter">{{ selectedWelcomePrompt.trim().length }} / 12000 字</span>
              </div>
              <textarea
                id="stage-welcome-prompt"
                class="greeting-textarea"
                rows="3"
                v-model="selectedWelcomePrompt"
                placeholder="例如：用親切自然的語氣歡迎現場訪客，簡單自我介紹並邀請他們開口或點選問題互動。"
              ></textarea>
              <span class="greeting-hint">沿用主數位人角色設定，<b>不讀</b>訪客對話記憶、知識庫或交接工具；15 秒總預算最多嘗試 2 次。</span>
              <span v-if="stageWelcomePromptError" class="greeting-error" role="alert">
                {{ selectedWelcomePrompt.trim().length > 12000 ? '歡迎詞 Prompt 最多 12,000 字。' : 'AI 自動生成時，Prompt 不可為空白。' }}
              </span>
            </div>

            <div class="greeting-range-3">
              <div class="greeting-field">
                <label for="stage-welcome-min-chars" class="greeting-field-label">最少字數</label>
                <input
                  id="stage-welcome-min-chars"
                  type="number"
                  class="greeting-mono"
                  min="1"
                  max="500"
                  v-model.number="selectedWelcomeMinChars"
                >
              </div>
              <div class="greeting-field">
                <label for="stage-welcome-max-chars" class="greeting-field-label">最多字數</label>
                <input
                  id="stage-welcome-max-chars"
                  type="number"
                  class="greeting-mono"
                  min="1"
                  max="500"
                  v-model.number="selectedWelcomeMaxChars"
                >
              </div>
              <div class="greeting-field">
                <label for="stage-welcome-preview-locale" class="greeting-field-label">預覽語系</label>
                <select
                  id="stage-welcome-preview-locale"
                  v-model="welcomePreviewLocale"
                  @change="welcomeLocaleTouched = true"
                >
                  <option v-for="loc in LOCALE_OPTIONS" :key="loc.code" :value="loc.code">
                    {{ loc.label }}
                  </option>
                </select>
              </div>
            </div>
            <span v-if="stageWelcomeRangeError" class="greeting-error" role="alert">
              字數範圍須為 1–500 的整數，且最少字數不可大於最多字數。
            </span>

            <div class="greeting-actions">
              <button
                type="button"
                class="btn-apply-primary greeting-btn"
                :disabled="previewingWelcome || stageWelcomePromptError || stageWelcomeRangeError"
                @click="handlePreviewWelcome"
              >
                <i class="bi" :class="previewingWelcome ? 'bi-arrow-repeat spin' : 'bi-stars'" aria-hidden="true"></i>
                {{ previewingWelcome ? '產生預覽中…' : '預覽草稿' }}
              </button>
              <button
                type="button"
                class="btn-secondary greeting-btn"
                :disabled="!welcomePreview?.text"
                @click="handlePromoteWelcome"
              >
                轉為固定文案編輯
              </button>
              <span class="greeting-hint">預覽不會影響現場舞台。</span>
            </div>

            <div class="greeting-preview-box" aria-live="polite">
              <div class="greeting-preview-head">
                <span class="greeting-preview-title">
                  <i class="bi bi-stars" aria-hidden="true"></i>
                  預覽結果
                </span>
                <span class="greeting-chip" :class="welcomePreviewChipTone">
                  <span class="greeting-dot"></span>
                  {{ welcomePreviewChipLabel }}
                </span>
              </div>

              <div v-if="welcomePreviewError" class="greeting-error" role="alert">
                {{ welcomePreviewError }}
              </div>
              <template v-else-if="welcomePreview?.text">
                <div class="greeting-preview-text">{{ welcomePreview.text }}</div>
                <div class="greeting-meter-track">
                  <div
                    class="greeting-meter-fill"
                    :class="welcomeMeterTone"
                    :style="{ width: `${welcomeMeterPercent}%` }"
                  ></div>
                </div>
                <div class="greeting-hint">{{ welcomePreviewNote }}</div>
              </template>
              <div v-else class="greeting-hint">
                {{ previewingWelcome ? '正在呼叫目前 LLM（單次隔離請求，15 秒預算）…' : '點擊「預覽草稿」試跑。' }}
              </div>
            </div>
          </template>

          <div class="greeting-toggle-row">
            <div>
              <strong class="greeting-toggle-title">進場自動語音歡迎</strong>
              <div class="greeting-hint">訪客點擊解鎖音訊後，同步以數位人語音播報一次歡迎詞。</div>
            </div>
            <label class="std-switch">
              <input
                id="stage-welcome-speak"
                type="checkbox"
                v-model="selectedWelcomeSpeak"
                aria-label="進場自動語音歡迎"
              >
              <span class="std-slider-track"></span>
            </label>
          </div>
        </section>

        <!-- 卡片 2：訪客推薦提問（0–4 題） -->
        <section class="setting-card greeting-card">
          <div class="card-title-row">
            <div>
              <div class="card-title-text">
                <i class="bi bi-list-ul" aria-hidden="true"></i>
                訪客推薦提問（0–4 題）
              </div>
              <div class="card-subtitle-desc">顯示於獨立舞台供訪客一鍵點選發問，與語音共用同一輪次。</div>
            </div>
            <span class="greeting-chip" :class="selectedRecommendedPromptsMode === 'ai' ? 'is-busy' : 'is-ok'">
              <span class="greeting-dot"></span>
              {{ selectedRecommendedPromptsMode === 'ai' ? 'AI 自動生成' : '固定預寫' }}
            </span>
          </div>

          <div class="greeting-content-modes" role="radiogroup" aria-label="訪客推薦提問模式">
            <label class="greeting-mode-choice">
              <input
                type="radio"
                name="stage-prompts-mode"
                value="scripts"
                v-model="selectedRecommendedPromptsMode"
              >
              <div>
                <strong>固定預寫提問</strong>
                <span>手動維護 0–4 題，未設定時舞台不顯示。</span>
              </div>
            </label>
            <label class="greeting-mode-choice">
              <input
                type="radio"
                name="stage-prompts-mode"
                value="ai"
                v-model="selectedRecommendedPromptsMode"
              >
              <div>
                <strong>AI 自動生成（Prompt）</strong>
                <span>可選參考本角色綁定知識庫標題與前段摘要。</span>
              </div>
            </label>
          </div>

          <template v-if="selectedRecommendedPromptsMode === 'scripts'">
            <div class="greeting-prompt-list">
              <div
                v-for="(_prompt, index) in selectedRecommendedPrompts"
                :key="`recommended-prompt-${index}`"
                class="greeting-prompt-row"
              >
                <span class="greeting-prompt-idx greeting-mono">{{ index + 1 }}</span>
                <input
                  :id="`stage-recommended-prompt-${index}`"
                  type="text"
                  maxlength="200"
                  v-model="selectedRecommendedPrompts[index]"
                  :placeholder="`推薦提問 ${index + 1}`"
                  :aria-label="`訪客推薦提問 ${index + 1}`"
                >
                <button
                  type="button"
                  class="btn-secondary greeting-btn-sm"
                  @click="removeRecommendedPrompt(index)"
                  :aria-label="`移除推薦提問 ${index + 1}`"
                >
                  移除
                </button>
              </div>
              <div class="greeting-actions">
                <button
                  id="stage-add-recommended-prompt"
                  type="button"
                  class="btn-secondary greeting-btn-sm"
                  :disabled="selectedRecommendedPrompts.length >= 4"
                  @click="addRecommendedPrompt"
                >
                  <i class="bi bi-plus-lg" aria-hidden="true"></i>
                  新增推薦提問（{{ selectedRecommendedPrompts.length }}/4）
                </button>
                <span v-if="stageRecommendedPromptsError" class="greeting-error" role="alert">最多 4 題，每題最多 200 字。</span>
              </div>
            </div>
          </template>

          <template v-else>
            <div class="greeting-field">
              <div class="greeting-field-label">
                <label for="stage-recommended-prompts-prompt">AI 推薦提問 Prompt</label>
                <span class="greeting-mono greeting-counter">{{ selectedRecommendedPromptsPrompt.trim().length }} / 12000 字</span>
              </div>
              <textarea
                id="stage-recommended-prompts-prompt"
                class="greeting-textarea"
                rows="3"
                v-model="selectedRecommendedPromptsPrompt"
                placeholder="例如：針對第一次進場的訪客，產生簡短好懂、可以直接點選發問的問題。"
              ></textarea>
              <span v-if="stageRecommendedPromptsPromptError" class="greeting-error" role="alert">
                {{ selectedRecommendedPromptsPrompt.trim().length > 12000 ? '推薦提問 Prompt 最多 12,000 字。' : 'AI 自動生成時，Prompt 不可為空白。' }}
              </span>
            </div>

            <div class="greeting-range-3">
              <div class="greeting-field">
                <label for="stage-recommended-prompts-count" class="greeting-field-label">生成題數 (1–4)</label>
                <select
                  id="stage-recommended-prompts-count"
                  class="greeting-mono"
                  v-model.number="selectedRecommendedPromptsCount"
                >
                  <option v-for="n in [1, 2, 3, 4]" :key="n" :value="n">{{ n }} 題</option>
                </select>
              </div>
              <div class="greeting-field">
                <label for="stage-recommended-prompts-max-chars" class="greeting-field-label">每題字數上限</label>
                <input
                  id="stage-recommended-prompts-max-chars"
                  type="number"
                  class="greeting-mono"
                  min="6"
                  max="200"
                  v-model.number="selectedRecommendedPromptsMaxChars"
                >
              </div>
              <div class="greeting-field">
                <label for="stage-recommended-prompts-preview-locale" class="greeting-field-label">預覽語系</label>
                <select
                  id="stage-recommended-prompts-preview-locale"
                  v-model="promptsPreviewLocale"
                  @change="promptsLocaleTouched = true"
                >
                  <option v-for="loc in LOCALE_OPTIONS" :key="loc.code" :value="loc.code">
                    {{ loc.label }}
                  </option>
                </select>
              </div>
            </div>
            <span v-if="stageRecommendedPromptsConfigError" class="greeting-error" role="alert">
              生成題數須為 1–4 的整數，每題字數上限須為 6–200 的整數。
            </span>

            <label class="greeting-check-card">
              <input
                id="stage-recommended-prompts-use-kb"
                type="checkbox"
                v-model="selectedRecommendedPromptsUseKb"
              >
              <div>
                <strong>參考本角色已綁定知識庫標題與前段摘要（上限 1,500 字元）</strong>
                <span>僅讀取本機檔案摘要，不啟動向量嵌入服務，也不影響對話記憶。</span>
                <div v-if="recommendedPromptsPreview?.kb_names?.length" class="greeting-kb-pills">
                  <span
                    v-for="name in recommendedPromptsPreview.kb_names"
                    :key="name"
                    class="greeting-kb-pill"
                  >
                    <i class="bi bi-book" aria-hidden="true"></i>
                    {{ name }}
                  </span>
                </div>
              </div>
            </label>

            <div class="greeting-actions">
              <button
                type="button"
                class="btn-apply-primary greeting-btn"
                :disabled="previewingRecommendedPrompts || stageRecommendedPromptsPromptError || stageRecommendedPromptsConfigError"
                @click="handlePreviewRecommendedPrompts"
              >
                <i class="bi" :class="previewingRecommendedPrompts ? 'bi-arrow-repeat spin' : 'bi-stars'" aria-hidden="true"></i>
                {{ previewingRecommendedPrompts ? '產生預覽中…' : '預覽草稿' }}
              </button>
              <button
                type="button"
                class="btn-secondary greeting-btn"
                :disabled="!recommendedPromptsPreview?.items?.length"
                @click="handlePromoteRecommendedPrompts"
              >
                轉為固定提問編輯
              </button>
            </div>

            <div class="greeting-preview-box" aria-live="polite">
              <div class="greeting-preview-head">
                <span class="greeting-preview-title">
                  <i class="bi bi-stars" aria-hidden="true"></i>
                  預覽結果
                </span>
                <span class="greeting-chip" :class="promptsPreviewChipTone">
                  <span class="greeting-dot"></span>
                  {{ promptsPreviewChipLabel }}
                </span>
              </div>

              <div v-if="recommendedPromptsPreviewError" class="greeting-error" role="alert">
                {{ recommendedPromptsPreviewError }}
              </div>
              <template v-else-if="recommendedPromptsPreview?.items?.length">
                <div
                  v-for="(item, idx) in recommendedPromptsPreview.items"
                  :key="`preview-prompt-${idx}`"
                  class="greeting-preview-item"
                >
                  <span><b class="greeting-mono greeting-q-idx">Q{{ idx + 1 }}</b>{{ item }}</span>
                  <span class="greeting-mono greeting-item-len">{{ graphemeLength(item) }} 字</span>
                </div>
                <div class="greeting-hint">{{ promptsPreviewNote }}</div>
              </template>
              <div v-else class="greeting-hint">
                {{ previewingRecommendedPrompts ? '正在呼叫目前 LLM（單次隔離請求，15 秒預算）…' : '點擊「預覽草稿」試跑。' }}
              </div>
            </div>
          </template>
        </section>
      </div>

      <!-- 右側固定 9:16 即時舞台預覽 -->
      <aside class="greeting-preview-sticky" aria-label="即時 9:16 舞台預覽">
        <div class="setting-card greeting-stage-card">
          <div class="greeting-stage-head">
            <strong>即時 9:16 舞台預覽</strong>
            <span class="greeting-chip is-ok">
              <span class="greeting-dot"></span>
              {{ stagePreviewBadge }}
            </span>
          </div>
          <div class="greeting-stage-viewport">
            <div class="greeting-stage-frame">
              <div class="greeting-stage-top">
                <span class="greeting-stage-live-pill"><i></i> Nova 舞台</span>
                <span class="greeting-mono">9:16</span>
              </div>
              <svg class="greeting-stage-avatar-sil" viewBox="0 0 120 185" fill="none" aria-hidden="true">
                <circle cx="60" cy="48" r="26" fill="#8ab4ff" />
                <path d="M20 175c0-42 18-76 40-76s40 34 40 76" fill="#8ab4ff" />
              </svg>
              <div class="greeting-stage-overlay-bottom">
                <div v-if="previewStageWelcomeText" class="greeting-stage-welcome-bubble">
                  <div class="greeting-stage-welcome-meta">
                    <span>{{ selectedWelcomeMode === 'ai' ? 'AI 歡迎詞' : '固定歡迎詞' }}</span>
                    <span>{{ selectedWelcomeSpeak ? '自動播報' : '僅文字' }}</span>
                  </div>
                  <div>{{ previewStageWelcomeText }}</div>
                </div>
                <div v-else class="greeting-stage-welcome-bubble greeting-stage-empty-hint">
                  <div class="greeting-stage-welcome-meta">
                    <span>{{ selectedWelcomeMode === 'ai' ? 'AI 歡迎詞' : '固定歡迎詞' }}</span>
                    <span>{{ selectedWelcomeSpeak ? '自動播報' : '僅文字' }}</span>
                  </div>
                  <div>{{ selectedWelcomeMode === 'ai' ? '尚未預覽草稿；套用後於新連線自動生成。' : '留空則進場不顯示歡迎氣泡。' }}</div>
                </div>
                <div
                  v-for="(q, idx) in previewStagePrompts"
                  :key="`stage-pill-${idx}`"
                  class="greeting-stage-prompt-pill"
                >
                  {{ q }}
                </div>
              </div>
            </div>
          </div>
          <div class="greeting-hint">
            目前模式：歡迎詞 <b>{{ selectedWelcomeMode === 'ai' ? 'AI' : '固定' }}</b> ／ 推薦提問 <b>{{ selectedRecommendedPromptsMode === 'ai' ? 'AI' : '固定' }}</b>
          </div>
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

defineProps({
  active: { type: Boolean, default: false }
})

const emit = defineEmits(['notification'])

const LOCALE_OPTIONS = [
  { code: 'zh-TW', label: '繁體中文 (zh-TW)' },
  { code: 'en-US', label: 'English (en-US)' },
  { code: 'ja-JP', label: '日本語 (ja-JP)' },
  { code: 'ko-KR', label: '한국어 (ko-KR)' }
]

const {
  applyingStage,
  defaultLocale,
  stageDirty,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedWelcomeMode,
  selectedWelcomePrompt,
  selectedWelcomeMinChars,
  selectedWelcomeMaxChars,
  selectedRecommendedPrompts,
  selectedRecommendedPromptsMode,
  selectedRecommendedPromptsPrompt,
  selectedRecommendedPromptsCount,
  selectedRecommendedPromptsMaxChars,
  selectedRecommendedPromptsUseKb,
  stageWelcomeError,
  stageWelcomeRangeError,
  stageWelcomePromptError,
  stageRecommendedPromptsError,
  stageRecommendedPromptsConfigError,
  stageRecommendedPromptsPromptError,
  stageGreetingInvalid,
  previewingWelcome,
  welcomePreviewError,
  welcomePreview,
  previewingRecommendedPrompts,
  recommendedPromptsPreviewError,
  recommendedPromptsPreview,
  previewStageWelcome,
  previewRecommendedPrompts,
  promoteWelcomePreviewToFixed,
  promoteRecommendedPromptsPreviewToFixed,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  applyStageSettings
} = useRuntimeSettings()

const initialLocale = () => {
  const candidate = String(defaultLocale?.value || 'zh-TW')
  return LOCALE_OPTIONS.some((item) => item.code === candidate) ? candidate : 'zh-TW'
}

const welcomePreviewLocale = ref(initialLocale())
const promptsPreviewLocale = ref(initialLocale())
const welcomeLocaleTouched = ref(false)
const promptsLocaleTouched = ref(false)

if (defaultLocale) {
  watch(defaultLocale, (next) => {
    const valid = LOCALE_OPTIONS.some((item) => item.code === next) ? next : 'zh-TW'
    if (!welcomeLocaleTouched.value) welcomePreviewLocale.value = valid
    if (!promptsLocaleTouched.value) promptsPreviewLocale.value = valid
  })
}

function graphemeLength(str) {
  const cleaned = String(str || '').replace(/\s+/g, '')
  if (typeof Intl !== 'undefined' && Intl.Segmenter) {
    return [...new Intl.Segmenter('zh-Hant', { granularity: 'grapheme' }).segment(cleaned)].length
  }
  return Array.from(cleaned).length
}

const welcomeFixedLength = computed(() => graphemeLength(selectedWelcomeText.value))

const welcomePreviewLength = computed(() => {
  if (!welcomePreview.value) return 0
  return welcomePreview.value.length || graphemeLength(welcomePreview.value.text)
})

const welcomeMeterPercent = computed(() => {
  const max = Math.max(1, Number(selectedWelcomeMaxChars.value) || 60)
  return Math.min(100, Math.round((welcomePreviewLength.value / max) * 100))
})

const welcomeMeterTone = computed(() => {
  const len = welcomePreviewLength.value
  const min = Number(selectedWelcomeMinChars.value) || 1
  const max = Number(selectedWelcomeMaxChars.value) || 60
  if (len > max) return 'danger'
  if (len < min) return 'warn'
  return 'ok'
})

const welcomePreviewChipTone = computed(() => {
  if (previewingWelcome.value) return 'is-busy'
  if (welcomePreviewError.value) return 'is-danger'
  if (!welcomePreview.value?.text) return ''
  if (welcomeMeterTone.value === 'danger') return 'is-danger'
  if (welcomeMeterTone.value === 'warn' || welcomePreview.value.attempts > 1) return 'is-warn'
  return 'is-ok'
})

const welcomePreviewChipLabel = computed(() => {
  if (previewingWelcome.value) return '生成中'
  if (welcomePreviewError.value) return '已略過'
  if (!welcomePreview.value?.text) return '待試跑'
  return `${welcomePreviewLength.value} 字（${selectedWelcomeMinChars.value}–${selectedWelcomeMaxChars.value}）`
})

const welcomePreviewNote = computed(() => {
  const pv = welcomePreview.value
  if (!pv?.text) return ''
  const len = welcomePreviewLength.value
  const min = Number(selectedWelcomeMinChars.value) || 1
  const max = Number(selectedWelcomeMaxChars.value) || 60
  if (len < min || len > max) {
    return `字數 ${len} 超出目前設定範圍 ${min}–${max}（請調整範圍或重新預覽）`
  }
  return pv.attempts > 1
    ? `第 1 次不合格，已自動帶糾正指令重試合格（共 ${pv.attempts} 次嘗試）`
    : '一次通過 · 格式與字數合格'
})

const promptsPreviewChipTone = computed(() => {
  if (previewingRecommendedPrompts.value) return 'is-busy'
  if (recommendedPromptsPreviewError.value) return 'is-danger'
  if (!recommendedPromptsPreview.value?.items?.length) return ''
  return recommendedPromptsPreview.value.attempts > 1 ? 'is-warn' : 'is-ok'
})

const promptsPreviewChipLabel = computed(() => {
  if (previewingRecommendedPrompts.value) return '生成中'
  if (recommendedPromptsPreviewError.value) return '已略過'
  if (!recommendedPromptsPreview.value?.items?.length) return '待試跑'
  const count = recommendedPromptsPreview.value.items.length
  const status = recommendedPromptsPreview.value.attempts > 1 ? '重試合格' : '一次通過'
  return `${count} 題 · ${status}`
})

const promptsPreviewNote = computed(() => {
  const pv = recommendedPromptsPreview.value
  if (!pv?.items?.length) return ''
  if (pv.attempts > 1) {
    return `第 1 次格式不合格，已自動重試合格（共 ${pv.attempts} 次嘗試）`
  }
  return pv.used_kb
    ? '已參考綁定知識庫標題與前段摘要（上限 1,500 字元）'
    : '純依角色設定與 Prompt 生成（未讀知識庫）'
})

const previewStageWelcomeText = computed(() => {
  if (selectedWelcomeMode.value === 'ai') {
    return String(welcomePreview.value?.text || '').trim()
  }
  return selectedWelcomeText.value.trim()
})

const previewStagePrompts = computed(() => {
  if (selectedRecommendedPromptsMode.value === 'ai') {
    return (recommendedPromptsPreview.value?.items || []).slice(0, 4)
  }
  return selectedRecommendedPrompts.value
    .map((item) => String(item || '').trim())
    .filter(Boolean)
    .slice(0, 4)
})

const stagePreviewBadge = computed(() => {
  const hasDraftPreview = Boolean(
    (selectedWelcomeMode.value === 'ai' && welcomePreview.value?.text) ||
    (selectedRecommendedPromptsMode.value === 'ai' && recommendedPromptsPreview.value?.items?.length)
  )
  return stageDirty.value || hasDraftPreview ? '預覽中' : '模擬中'
})

const handlePreviewWelcome = async () => {
  try {
    const res = await previewStageWelcome(welcomePreviewLocale.value)
    emit('notification', {
      type: 'success',
      title: '歡迎詞草稿已產生',
      message: res.attempts > 1 ? '已自動重試合格，未影響現場舞台。' : '未影響現場舞台。'
    })
  } catch (error) {
    emit('notification', {
      type: 'error',
      title: '歡迎詞預覽失敗',
      message: error.message
    })
  }
}

const handlePreviewRecommendedPrompts = async () => {
  try {
    const res = await previewRecommendedPrompts(promptsPreviewLocale.value)
    emit('notification', {
      type: 'success',
      title: '推薦提問草稿已產生',
      message: res.attempts > 1 ? '已自動重試合格，未影響現場舞台。' : '未影響現場舞台。'
    })
  } catch (error) {
    emit('notification', {
      type: 'error',
      title: '推薦提問預覽失敗',
      message: error.message
    })
  }
}

const handlePromoteWelcome = () => {
  if (promoteWelcomePreviewToFixed()) {
    emit('notification', {
      type: 'info',
      title: '已帶入固定預寫文案',
      message: '可直接微調文字，套用後生效。'
    })
  }
}

const handlePromoteRecommendedPrompts = () => {
  if (promoteRecommendedPromptsPreviewToFixed()) {
    emit('notification', {
      type: 'info',
      title: '已帶入固定預寫提問',
      message: '可直接微調題目，套用後生效。'
    })
  }
}

const handleApplyStageWelcome = async () => {
  try {
    await applyStageSettings()
    emit('notification', {
      type: 'success',
      title: '舞台歡迎詞與提問已套用',
      message: 'AI 模式於下一場新舞台連線／完整重置生效。'
    })
  } catch (error) {
    emit('notification', {
      type: 'error',
      title: '無法儲存歡迎詞與提問',
      message: error.message
    })
  }
}
</script>

<style scoped>
.greeting-tab-root {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.greeting-page-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 16px;
  flex-wrap: wrap;
}

.greeting-title-block h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.3;
  letter-spacing: -0.02em;
  color: var(--text);
}

.greeting-title-block p {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text-2);
  max-width: 68ch;
}

.greeting-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 16px;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: var(--bg-raised);
  font-size: 13px;
  color: var(--text-2);
  line-height: 1.5;
}

.greeting-banner i {
  flex: none;
  margin-top: 2px;
  color: var(--brand-ink);
}

.greeting-banner.is-warn {
  background: var(--warn-surface);
  border-color: var(--warn-border);
  color: var(--text);
}

.greeting-banner.is-warn i {
  color: var(--warn);
}

.greeting-layout-a {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 316px;
  gap: 12px;
  align-items: start;
}

.greeting-stack-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.greeting-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.greeting-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 11px 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg-raised);
  color: var(--text-2);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.greeting-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--idle);
}

.greeting-chip.is-ok {
  color: var(--ok);
  border-color: var(--ok-border);
  background: var(--ok-surface);
}

.greeting-chip.is-ok .greeting-dot {
  background: var(--ok);
}

.greeting-chip.is-warn {
  color: var(--warn);
  border-color: var(--warn-border);
  background: var(--warn-surface);
}

.greeting-chip.is-warn .greeting-dot {
  background: var(--warn-bar);
}

.greeting-chip.is-danger {
  color: var(--danger);
  border-color: var(--danger-border);
  background: var(--danger-surface);
}

.greeting-chip.is-danger .greeting-dot {
  background: var(--danger);
}

.greeting-chip.is-busy {
  color: var(--brand-ink);
  border-color: var(--brand);
  background: var(--brand-surface);
}

.greeting-chip.is-busy .greeting-dot {
  background: var(--brand);
}

.greeting-content-modes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.greeting-mode-choice {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 13px 15px;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: var(--bg-raised);
  cursor: pointer;
  transition: border-color var(--anim-fast), background-color var(--anim-fast), box-shadow var(--anim-fast);
}

.greeting-mode-choice:hover {
  background: var(--bg-hover);
}

.greeting-mode-choice:has(:checked) {
  border-color: var(--brand);
  box-shadow: 0 0 0 1px var(--brand);
  background: var(--bg-raised);
}

.greeting-mode-choice strong {
  display: block;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text);
}

.greeting-mode-choice span {
  display: block;
  font-size: 12px;
  color: var(--text-3);
  margin-top: 2px;
}

.greeting-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.greeting-field-label {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text-2);
}

.greeting-counter {
  font-size: 12px;
  color: var(--text-3);
}

.greeting-hint {
  font-size: 12px;
  color: var(--text-3);
  line-height: 1.5;
}

.greeting-error {
  font-size: 12px;
  font-weight: 600;
  color: var(--danger);
}

.greeting-textarea {
  width: 100%;
  min-height: 82px;
  resize: vertical;
  line-height: 1.55;
  color: var(--text);
}

.greeting-range-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.greeting-range-3 input,
.greeting-range-3 select {
  width: 100%;
  color: var(--text);
}

.greeting-mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.greeting-check-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: var(--bg-raised);
  cursor: pointer;
}

.greeting-check-card strong {
  display: block;
  font-size: 13.5px;
  font-weight: 600;
  color: var(--text);
}

.greeting-check-card span {
  display: block;
  font-size: 12px;
  color: var(--text-3);
  margin-top: 2px;
}

.greeting-kb-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}

.greeting-kb-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 10px;
  border-radius: 99px;
  font-size: 12px;
  font-weight: 500;
  background: var(--brand-surface);
  color: var(--brand-ink);
  border: 1px solid var(--border);
}

.greeting-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.greeting-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
}

.greeting-btn-sm {
  min-height: 32px;
  padding: 3px 12px;
  font-size: 13px;
}

.greeting-prompt-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.greeting-prompt-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.greeting-prompt-row input {
  flex: 1;
  min-width: 0;
  color: var(--text);
}

.greeting-prompt-idx {
  width: 26px;
  height: 26px;
  flex: none;
  border-radius: 99px;
  background: var(--bg-sunken);
  display: grid;
  place-items: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-2);
}

.greeting-preview-box {
  padding: 14px 16px;
  border-radius: 18px;
  background: var(--bg-sunken);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.greeting-preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.greeting-preview-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-2);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.greeting-preview-text {
  font-size: 14px;
  line-height: 1.65;
  color: var(--text);
  white-space: pre-wrap;
}

.greeting-preview-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 13px;
  border-radius: 14px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
  font-size: 13px;
  color: var(--text);
}

.greeting-q-idx {
  color: var(--brand-ink);
  margin-right: 8px;
}

.greeting-item-len {
  font-size: 11.5px;
  color: var(--text-3);
  white-space: nowrap;
}

.greeting-meter-track {
  height: 6px;
  border-radius: 99px;
  background: var(--bg-hover);
  overflow: hidden;
}

.greeting-meter-fill {
  height: 100%;
  background: var(--ok);
  transition: width var(--anim-fast);
}

.greeting-meter-fill.warn {
  background: var(--warn-bar);
}

.greeting-meter-fill.danger {
  background: var(--danger);
}

.greeting-toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 18px;
  background: var(--bg-raised);
  border: 1px solid var(--border);
}

.greeting-toggle-title {
  font-size: 13.5px;
  color: var(--text);
}

.greeting-preview-sticky {
  position: sticky;
  top: 4px;
}

.greeting-stage-card {
  padding: 14px;
  gap: 10px;
}

.greeting-stage-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13.5px;
  color: var(--text);
}

.greeting-stage-viewport {
  width: 100%;
  display: grid;
  place-items: center;
  overflow: hidden;
}

.greeting-stage-frame {
  aspect-ratio: 9 / 16;
  max-height: 510px;
  width: 100%;
  border-radius: 18px;
  background:
    radial-gradient(circle at 50% 28%, rgb(138 180 255 / 0.28), transparent 55%),
    linear-gradient(180deg, #101422 0%, #08090c 76%);
  border: 1px solid rgb(255 255 255 / 0.12);
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 12px;
  color: #f1f3f8;
}

.greeting-stage-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 11px;
  color: #bac0ce;
}

.greeting-stage-live-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border-radius: 99px;
  background: rgb(16 18 26 / 0.72);
  border: 1px solid rgb(255 255 255 / 0.14);
}

.greeting-stage-live-pill i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #7fdc9a;
  display: block;
}

.greeting-stage-avatar-sil {
  position: absolute;
  left: 50%;
  top: 42%;
  transform: translate(-50%, -50%);
  width: 124px;
  height: 188px;
  opacity: 0.45;
  pointer-events: none;
}

.greeting-stage-overlay-bottom {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-height: 78%;
  overflow-y: auto;
}

.greeting-stage-welcome-bubble {
  padding: 8px 10px;
  border-radius: 12px;
  background: rgb(16 18 26 / 0.82);
  border: 1px solid rgb(138 180 255 / 0.42);
  font-size: 11px;
  line-height: 1.45;
  word-break: break-word;
}

.greeting-stage-empty-hint {
  opacity: 0.72;
}

.greeting-stage-welcome-meta {
  display: flex;
  justify-content: space-between;
  font-size: 10.5px;
  color: #a9c8ff;
  margin-bottom: 4px;
}

.greeting-stage-prompt-pill {
  padding: 5px 10px;
  border-radius: 99px;
  font-size: 11px;
  color: #f1f3f8;
  background: rgb(255 255 255 / 0.11);
  border: 1px solid rgb(255 255 255 / 0.16);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.greeting-save-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  flex-wrap: wrap;
  min-height: 46px;
  padding: 8px 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--bg-surface);
  box-shadow: var(--shadow-1);
}

.greeting-save-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

@media (min-width: 1280px) and (min-height: 640px) {
  .greeting-tab-root {
    flex: 1 1 0;
    min-height: 0;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .greeting-layout-a {
    flex: 1 1 0;
    min-height: 0;
    align-items: stretch;
    grid-template-rows: minmax(0, 1fr);
  }

  .greeting-stack-col {
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    padding-right: 4px;
  }

  .greeting-preview-sticky {
    position: sticky;
    top: 0;
    min-height: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
  }

  .greeting-stage-card {
    flex: 1 1 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .greeting-stage-viewport {
    flex: 1 1 0;
    min-height: 0;
    container-type: size;
  }

  .greeting-stage-frame {
    height: min(100cqh, calc(100cqw * 16 / 9));
    width: auto;
    max-width: 100%;
    max-height: 100%;
  }
}

@media (max-width: 1080px) {
  .greeting-layout-a {
    grid-template-columns: 1fr;
  }

  .greeting-preview-sticky {
    position: static;
  }

  .greeting-stage-frame {
    max-width: 320px;
  }
}

@media (max-width: 780px) {
  .greeting-content-modes,
  .greeting-range-3 {
    grid-template-columns: 1fr;
  }
}
</style>
