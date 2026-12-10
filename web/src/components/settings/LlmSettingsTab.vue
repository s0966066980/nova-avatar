<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-ai"
    role="tabpanel"
    aria-labelledby="railTab-ai"
  >
    <!-- 左欄：推論後端與即時參數 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-cpu-fill"></i> {{ t('settings.llm.title') }}</div>
          <div class="card-subtitle-desc">{{ t('settings.llm.providerDesc') }}</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingLlm"
          @click="handleApplyLlm"
        >
          <i class="bi bi-check2" :class="{ spin: applyingLlm }"></i> 套用模型
        </button>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="semantic-wait" class="field-main-label">語意等待上限</label>
          <span class="field-sub-hint">模型尚未形成完整句子時，最多等待多久才尋找下一個可朗讀子句。</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input id="semantic-wait" type="range" class="std-range" min="0.5" max="30" step="0.5" v-model.number="selectedSemanticWaitSeconds">
            <span class="std-val-pill">{{ selectedSemanticWaitSeconds }} 秒</span>
          </div>
        </div>
      </div>

      <div class="grid-options-row" style="grid-template-columns: repeat(3, 1fr);" role="listbox" :aria-label="t('settings.llm.provider')">
        <div
          class="option-card-btn"
          :class="{ selected: selectedProvider === 'ollama' }"
          role="option"
          :aria-selected="selectedProvider === 'ollama'"
          @click="selectProvider('ollama')"
        >
          <div class="opt-header-line">
            <span class="opt-title">Ollama</span>
            <span class="opt-badge" v-if="runtime.llm.provider === 'ollama'">使用中</span>
          </div>
          <span class="opt-detail">連接本機 Ollama 服務 ({{ ollama.base_url || 'http://127.0.0.1:11434' }})</span>
        </div>
        <div
          class="option-card-btn"
          :class="{ selected: selectedProvider === 'llamacpp' }"
          role="option"
          :aria-selected="selectedProvider === 'llamacpp'"
          @click="selectProvider('llamacpp')"
        >
          <div class="opt-header-line">
            <span class="opt-title">llama.cpp</span>
            <span class="opt-badge" v-if="runtime.llm.provider === 'llamacpp'">使用中</span>
            <span class="opt-badge" v-else style="background: rgba(100,116,139,0.2); color: var(--text-tertiary);">支援 GGUF</span>
          </div>
          <span class="opt-detail">使用 llama-server 獨立推論</span>
        </div>
        <div
          class="option-card-btn"
          :class="{ selected: selectedProvider === 'openai' }"
          role="option"
          :aria-selected="selectedProvider === 'openai'"
          @click="selectProvider('openai')"
        >
          <div class="opt-header-line">
            <span class="opt-title">雲端 API</span>
            <span class="opt-badge" v-if="runtime.llm.provider === 'openai'">使用中</span>
            <span class="opt-badge" v-else style="background: rgba(56,189,248,0.16); color: #38bdf8;">OpenAI 相容</span>
          </div>
          <span class="opt-detail">
            {{ activeCloudPreset ? activeCloudPreset.label : 'Gemini / Groq / 自訂端點' }}
          </span>
        </div>
      </div>

      <div v-if="selectedProvider === 'openai'" style="display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; padding: 12px; border-radius: 10px; background: rgba(15, 23, 42, 0.38); border: 1px solid rgba(148, 163, 184, 0.16);">
        <div class="setting-form-row" style="margin-bottom: 0;">
          <div class="field-label-group">
            <label for="llm-cloud-preset" class="field-main-label">雲端供應商預設</label>
            <span class="field-sub-hint">提供免費額度與常用 OpenAI 相容端點，統一由伺服器憑證管理。</span>
          </div>
          <div class="field-control-area" style="display: flex; gap: 8px; align-items: center;">
            <select
              id="llm-cloud-preset"
              class="std-select"
              :value="selectedCloudPreset"
              :disabled="applyingLlm || loadingSettings"
              @change="selectCloudPreset($event.target.value)"
            >
              <option
                v-for="preset in cloud.presets"
                :key="preset.id"
                :value="preset.id"
              >
                {{ preset.label }}{{ preset.key_configured ? '（金鑰已就緒）' : (preset.requires_api_key ? '（未設金鑰）' : '') }}
              </option>
            </select>
            <button
              type="button"
              class="btn-restore-gray"
              style="white-space: nowrap; padding: 6px 10px; font-size: 12px;"
              :disabled="loadingModels || applyingLlm"
              @click="handleRefreshLlmModels"
            >
              <i class="bi bi-arrow-clockwise" :class="{ spin: loadingModels }"></i> 重新整理
            </button>
          </div>
        </div>

        <div class="setting-form-row" style="margin-bottom: 0;">
          <div class="field-label-group">
            <label for="llm-cloud-base-url" class="field-main-label">端點 Base URL</label>
            <span class="field-sub-hint">
              {{ selectedCloudPreset === 'custom' ? '請填入完整含路徑的 OpenAI 相容 Base URL（如 http://host:port/v1）' : '已由預設供應商鎖定，如需連線代理或自建端點請選「自訂」。' }}
            </span>
          </div>
          <div class="field-control-area">
            <input
              id="llm-cloud-base-url"
              type="url"
              class="std-input"
              v-model.trim="selectedCloudBaseUrl"
              :readonly="selectedCloudPreset !== 'custom'"
              :disabled="applyingLlm"
              placeholder="https://api.example.com/v1"
              autocomplete="off"
            >
          </div>
        </div>

        <div class="setting-form-row" style="margin-bottom: 0;">
          <div class="field-label-group">
            <span class="field-main-label">伺服器端金鑰狀態</span>
            <span class="field-sub-hint">為防憑證外洩，控制台不提供 API Key 輸入或回顯；金鑰僅讀取自 OS 環境變數或伺服器 <code>config/llm.env</code>。</span>
          </div>
          <div class="field-control-area">
            <span
              class="std-val-pill"
              :style="cloud.key_configured ? 'color: #34d399; border-color: rgba(52, 211, 153, 0.35);' : 'color: #fbbf24; border-color: rgba(251, 191, 36, 0.35);'"
            >
              {{
                cloud.key_configured
                  ? `已就緒（${cloud.key_source || '伺服器憑證'}）`
                  : (activeCloudPreset?.requires_api_key === false
                    ? `選填（設定於 ${cloud.expected_env_var || 'NOVA_LLM_API_KEY'}）`
                    : `未設定（請設 ${cloud.expected_env_var || 'NOVA_LLM_API_KEY'}）`)
              }}
            </span>
          </div>
        </div>

        <div v-if="activeCloudPreset" style="font-size: 11.5px; line-height: 1.5; color: var(--text-secondary); padding: 8px 10px; border-radius: 8px; background: rgba(30, 41, 59, 0.55); border: 1px solid rgba(148, 163, 184, 0.14);">
          <div style="color: var(--text-tertiary);">
            隱私與商業邊界：對外商業交付預設基線仍為本機 <code>llama.cpp</code> + <code>Gemma-4-E2B</code>；使用外部雲端模型前請確認對應供應商的資料隱私與合規條款。
          </div>
        </div>
        <div v-if="modelsError" style="font-size: 11.5px; color: #fbbf24;">
          <i class="bi bi-info-circle"></i> {{ modelsError }}
        </div>
      </div>

      <!-- 模型選擇 -->
      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="llm-model" class="field-main-label">{{ t('settings.llm.model') }}</label>
          <span class="field-sub-hint">
            {{ selectedProvider === 'openai' ? '可從推薦／遠端清單挑選，或於下方直接輸入任意模型 ID（例如 :free 免費模型）' : '已偵測到的本機權重規格清單' }}
          </span>
        </div>
        <div class="field-control-area" style="display: flex; flex-direction: column; gap: 6px;">
          <select
            id="llm-model"
            class="std-select"
            v-if="currentProviderModels.length"
            v-model="selectedLlm"
            :disabled="applyingLlm || loadingModels"
          >
            <option
              v-for="model in currentProviderModels"
              :key="model.name"
              :value="model.name"
            >
              {{ formatOllamaOption(model) }}
            </option>
          </select>
          <input
            v-if="!currentProviderModels.length || selectedProvider === 'openai'"
            :id="currentProviderModels.length ? 'llm-cloud-model-custom' : 'llm-model'"
            type="text"
            class="chat-text-entry"
            v-model.trim="selectedLlm"
            :placeholder="selectedProvider === 'llamacpp' ? t('settings.llm.ggufPlaceholder') : (selectedProvider === 'openai' ? '手動輸入模型 ID（例如 gemini-2.5-flash 或 provider/model:free）' : t('settings.llm.manualPlaceholder'))"
            :disabled="applyingLlm"
            autocomplete="off"
          >
        </div>
      </div>

      <!-- 單輪回答字數上限 -->
      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="llm-response-max-chars" class="field-main-label">{{ t('settings.llm.responseLength') }}</label>
          <span id="llm-response-max-chars-hint" class="field-sub-hint">{{ t('settings.llm.responseLengthDesc') }} (20–2000 字)</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              id="llm-response-max-chars"
              type="number"
              class="std-range"
              min="20"
              max="2000"
              step="10"
              v-model.number="selectedResponseMaxChars"
              :disabled="applyingLlm || loadingSettings"
              aria-describedby="llm-response-max-chars-hint llm-response-max-chars-meta"
            >
            <span class="std-val-pill" id="llm-response-max-chars-meta">{{ selectedResponseMaxChars }} 字</span>
          </div>
        </div>
      </div>

      <!-- 看板項目數量上限 -->
      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="llm-board-max-items" class="field-main-label">{{ t('settings.llm.boardMaxItems') }}</label>
          <span id="llm-board-max-items-hint" class="field-sub-hint">系統固定規則：條列式回答的最大項數 (1–12 項)，JSON 不會送入語音</span>
        </div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input
              id="llm-board-max-items"
              type="number"
              class="std-range"
              min="1"
              max="12"
              step="1"
              v-model.number="selectedBoardMaxItems"
              aria-describedby="llm-board-max-items-hint"
            >
            <span class="std-val-pill">{{ selectedBoardMaxItems }} 項</span>
          </div>
        </div>
      </div>
    </section>

    <!-- 右欄：提示詞與規則全域編輯器 -->
    <section class="setting-card">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-list-check"></i> 系統角色 Prompt 與回覆規則</div>
          <div class="card-subtitle-desc">角色、口語與看板規則由所有對話模型共用，切換模型後保留。回覆格式由系統自動套用。</div>
        </div>
        <div style="display: flex; gap: 8px;">
          <button
            type="button"
            class="btn-restore-gray"
            style="padding: 4px 10px; font-size: 11.5px;"
            @click="restoreDefaultRules"
          >
            還原預設
          </button>
          <button
            type="button"
            class="btn-apply-primary"
            style="padding: 4px 12px; font-size: 11.5px;"
            :disabled="rulesSaving"
            @click="handleApplyPromptAndRules"
          >
            儲存 Prompt 與規則
          </button>
        </div>
      </div>

      <!-- 助手 Profile：角色設定由此處集中管理。 -->
      <div class="setting-form-row">
        <div class="field-label-group"><label for="assistant-name" class="field-main-label">助手名稱</label><span id="assistant-name-hint" class="field-sub-hint">明確自稱時使用的名稱。預設為空白，請填入此部署實際使用的角色名稱。</span></div>
        <div class="field-control-area"><input id="assistant-name" class="std-input" v-model.trim="selectedAssistantName" maxlength="200" placeholder="例如：服務助手" aria-describedby="assistant-name-hint"></div>
      </div>
      <div class="setting-form-row">
        <div class="field-label-group"><span class="field-main-label">強制語系正規化</span><span class="field-sub-hint">預設開啟。協定解析後統一轉換 Speech、看板、字幕與 History 的可見文字。</span></div>
        <div class="field-control-area"><label class="std-switch"><input type="checkbox" v-model="selectedEnforceOutputLocale"><span class="std-slider-track"></span></label></div>
      </div>
      <div class="setting-form-row align-start">
        <div class="field-label-group"><label for="assistant-forbidden-names" class="field-main-label">禁止自稱名稱</label><span id="assistant-forbidden-names-hint" class="field-sub-hint">預設為空白。每行一個舊稱呼；只防護「我是／我叫」等明確自稱，不會改寫專案名稱。</span></div>
        <div class="field-control-area"><textarea id="assistant-forbidden-names" class="std-textarea" rows="3" v-model="selectedForbiddenSelfNames" placeholder="每行一個舊稱呼" aria-describedby="assistant-forbidden-names-hint"></textarea></div>
      </div>
      <div class="setting-form-row align-start">
        <div class="field-label-group">
          <label for="llm-system-prompt" class="field-main-label">System Prompt</label>
          <span id="llm-system-prompt-hint" class="field-sub-hint">設定角色、能力範圍、語氣與回答原則。口語與看板的格式由系統管理，不需為不同模型重寫。</span>
        </div>
        <div class="field-control-area flex-col">
          <textarea
            id="llm-system-prompt"
            data-editor-key="prompt"
            class="std-textarea prompt-editor"
            rows="8"
            :style="{ height: `${editorHeights.prompt}px` }"
            @pointerup="rememberEditorHeight"
            maxlength="8000"
            v-model="selectedSystemPrompt"
            placeholder="描述助手身份、可協助的範圍、回答風格、語言與不確定時的處理方式。"
            aria-describedby="llm-system-prompt-hint llm-system-prompt-count"
          ></textarea>
          <div id="llm-system-prompt-count" class="field-meta" style="font-size: 11px; color: var(--text-tertiary); margin-top: 4px; text-align: right;">
            {{ selectedSystemPrompt.length }} / 8000
          </div>
        </div>
      </div>
      <div class="setting-form-row align-start">
        <div class="field-label-group">
          <label for="assistant-restriction-prompt" class="field-main-label">限制 Prompt（不得說什麼）</label>
          <span id="assistant-restriction-prompt-hint" class="field-sub-hint">明確列出禁止的主題、承諾、身份宣稱或敏感資訊。此規則每輪都會送給 LLM；預設為空白。</span>
        </div>
        <div class="field-control-area flex-col">
          <textarea id="assistant-restriction-prompt" class="std-textarea" rows="5" maxlength="8000" v-model="selectedRestrictionPrompt" placeholder="例如：不得宣稱具備未設定的功能；不得提供醫療、法律或投資結論；不知道時必須直接說明。" aria-describedby="assistant-restriction-prompt-hint"></textarea>
        </div>
      </div>

      <!-- 三區可編輯規則: activation, speech, board -->
      <div
        v-for="rule in ruleFields"
        :key="rule.key"
        class="setting-form-row align-start"
      >
        <div class="field-label-group">
          <label :for="`rule-${rule.key}`" class="field-main-label">{{ rule.label }}</label>
          <span class="field-sub-hint">{{ rule.description }} 可按「還原預設」回復系統提供的通用規則。</span>
        </div>
        <div class="field-control-area flex-col">
          <textarea
            :id="`rule-${rule.key}`"
            :data-editor-key="rule.key"
            class="std-textarea"
            rows="3"
            :style="{ height: `${editorHeights[rule.key]}px` }"
            @pointerup="rememberEditorHeight"
            v-model="rulesDraft[rule.key]"
          ></textarea>
        </div>
      </div>
    </section>

    <section class="setting-card" style="grid-column: 1 / -1;">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-chat-square-quote-fill" style="color: var(--brand-light);"></i> 舞台歡迎詞與訪客推薦提問</div>
          <div class="card-subtitle-desc">設定獨立舞台進場歡迎語、自動語音歡迎與訪客一鍵點選的推薦提問。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingStage"
          @click="handleApplyStageWelcome"
        >
          <i class="bi bi-check2" :class="{ spin: applyingStage }"></i> 套用歡迎詞與提問
        </button>
      </div>

      <div class="setting-form-row" style="align-items: flex-start;">
        <div class="field-label-group">
          <label for="stage-welcome-text" class="field-main-label">舞台歡迎詞</label>
          <span class="field-sub-hint">訪客點擊進場語言按鈕後顯示的開場歡迎文字（最多 500 字；留空則不顯示）。</span>
        </div>
        <div class="field-control-area flex-col" style="width: 100%;">
          <textarea
            id="stage-welcome-text"
            class="std-textarea"
            rows="3"
            maxlength="500"
            v-model="selectedWelcomeText"
            placeholder="例如：歡迎來到展示現場，您可以直接說話或點選下方問題開始體驗。"
          ></textarea>
          <span v-if="stageWelcomeError" class="field-sub-hint" role="alert" style="color: #e57070;">舞台歡迎詞最多 500 字。</span>
        </div>
      </div>

      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="stage-welcome-speak" class="field-main-label">進場自動語音歡迎</label>
          <span class="field-sub-hint">訪客點擊進場解鎖音訊後，同步以數位人語音播報一次歡迎詞。</span>
        </div>
        <div class="field-control-area">
          <label class="std-switch">
            <input
              id="stage-welcome-speak"
              type="checkbox"
              v-model="selectedWelcomeSpeak"
            >
            <span class="std-slider-track"></span>
          </label>
        </div>
      </div>

      <div class="setting-form-row" style="align-items: flex-start;">
        <div class="field-label-group">
          <span class="field-main-label">訪客推薦提問（0–4 題）</span>
          <span class="field-sub-hint">顯示於獨立舞台供訪客一鍵點選發問；未設定時舞台保持極簡不顯示。</span>
        </div>
        <div class="field-control-area flex-col" style="width: 100%; gap: 8px;">
          <div
            v-for="(_prompt, index) in selectedRecommendedPrompts"
            :key="`recommended-prompt-${index}`"
            style="display: flex; gap: 8px; align-items: center; width: 100%;"
          >
            <input
              :id="`stage-recommended-prompt-${index}`"
              type="text"
              class="std-input"
              maxlength="200"
              v-model="selectedRecommendedPrompts[index]"
              :placeholder="`推薦提問 ${index + 1}`"
              :aria-label="`訪客推薦提問 ${index + 1}`"
              style="flex: 1;"
            >
            <button
              type="button"
              class="btn-secondary"
              style="padding: 6px 10px; font-size: 12px;"
              @click="removeRecommendedPrompt(index)"
              :aria-label="`移除推薦提問 ${index + 1}`"
            >
              移除
            </button>
          </div>
          <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
            <button
              id="stage-add-recommended-prompt"
              type="button"
              class="btn-secondary"
              style="padding: 6px 12px; font-size: 12px;"
              :disabled="selectedRecommendedPrompts.length >= 4"
              @click="addRecommendedPrompt"
            >
              <i class="bi bi-plus-lg"></i> 新增推薦提問（{{ selectedRecommendedPrompts.length }}/4）
            </button>
            <span v-if="stageRecommendedPromptsError" class="field-sub-hint" role="alert" style="color: #e57070;">最多 4 題，每題最多 200 字。</span>
          </div>
        </div>
      </div>
    </section>

    <ProximitySettings :active="active" />
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { STORAGE_KEYS } from '../../storageKeys.js'
import ProximitySettings from '../ProximitySettings.vue'

defineProps({
  active: { type: Boolean, default: false }
})

const emit = defineEmits(['notification'])

const { t } = useI18n()
const {
  runtime,
  ollama,
  cloud,
  selectedProvider,
  selectedCloudPreset,
  selectedCloudBaseUrl,
  activeCloudPreset,
  selectCloudPreset,
  currentProviderModels,
  loadingSettings,
  loadingModels,
  applyingLlm,
  applyingStage,
  modelsError,
  selectedLlm,
  selectedSystemPrompt,
  selectedRestrictionPrompt,
  selectedAssistantName,
  selectedEnforceOutputLocale,
  selectedForbiddenSelfNames,
  selectedResponseMaxChars,
  selectedBoardMaxItems,
  selectedSemanticWaitSeconds,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedRecommendedPrompts,
  stageWelcomeError,
  stageRecommendedPromptsError,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  applyStageSettings,
  rulesDraft,
  rulesSaving,
  restoreDefaultRules,
  applyLlmBehavior,
  loadOllamaModels,
  applyLlmModel,
  selectProvider
} = useRuntimeSettings()

const EDITOR_HEIGHT_STORAGE_KEY = STORAGE_KEYS.editorHeights
const DEFAULT_EDITOR_HEIGHTS = Object.freeze({
  prompt: 200,
  activation: 96,
  speech: 96,
  board: 96
})

const loadEditorHeights = () => {
  try {
    const raw = localStorage.getItem(EDITOR_HEIGHT_STORAGE_KEY)
    if (!raw) return { ...DEFAULT_EDITOR_HEIGHTS }
    const parsed = JSON.parse(raw)
    const next = { ...DEFAULT_EDITOR_HEIGHTS }
    for (const key of Object.keys(DEFAULT_EDITOR_HEIGHTS)) {
      const value = Number(parsed?.[key])
      if (Number.isFinite(value) && value >= 80 && value <= 720) next[key] = Math.round(value)
    }
    return next
  } catch {
    return { ...DEFAULT_EDITOR_HEIGHTS }
  }
}

const editorHeights = ref(loadEditorHeights())
const rememberEditorHeight = (event) => {
  const key = event?.target?.dataset?.editorKey
  if (!key || !(key in editorHeights.value)) return
  const height = Math.round(event.target.getBoundingClientRect().height)
  if (height < 80 || height > 720 || editorHeights.value[key] === height) return
  editorHeights.value[key] = height
  try {
    localStorage.setItem(EDITOR_HEIGHT_STORAGE_KEY, JSON.stringify(editorHeights.value))
  } catch {}
}

const ruleFields = [
  { key: 'activation', label: '啟動語氣規則', description: '決定模型在什麼情境下以語音或看板回應。' },
  { key: 'speech', label: '口語規則 (Speech)', description: '口語播報文本與口語風格要求。' },
  { key: 'board', label: '看板規則 (Board)', description: '觸發結構化摘要看板時的項目書寫方式。' }
]

const formatOllamaOption = (model) => {
  if (model.recommended) return `${model.name} [推薦]`
  return model.size_label ? `${model.name} (${model.size_label})` : model.name
}

const handleRefreshLlmModels = async () => {
  try {
    await loadOllamaModels({
      preset: selectedCloudPreset.value,
      baseUrl: selectedCloudBaseUrl.value,
      preserveSelection: true
    })
    emit('notification', { type: 'info', title: '模型清單', message: '已更新雲端端點與可用模型清單' })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法更新模型清單', message: error.message })
  }
}

const handleApplyLlm = async () => {
  try {
    await applyLlmModel()
    emit('notification', { type: 'success', title: 'AI 模型已套用', message: `目前使用：${runtime.llm.model}` })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法套用 LLM', message: error.message })
  }
}

const handleApplyPromptAndRules = async () => {
  try {
    await applyLlmBehavior()
    emit('notification', { type: 'success', title: '角色與規則已套用', message: '下一輪對話立即生效' })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法儲存角色與規則', message: error.message })
  }
}

const handleApplyStageWelcome = async () => {
  try {
    await applyStageSettings()
    emit('notification', { type: 'success', title: '舞台歡迎詞與提問已套用', message: '已同步至數位人舞台' })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法儲存歡迎詞與提問', message: error.message })
  }
}
</script>
