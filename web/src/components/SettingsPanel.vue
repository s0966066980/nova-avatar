<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div class="settings-page-layout" id="settings-page-layout">

    <!-- 左側類別導覽軌 (Fixed Left Rail) -->
    <aside class="settings-sidebar-rail">
      <div class="rail-header">
        <div class="rail-title">
          <i class="bi bi-sliders2" style="color: var(--brand-light);"></i>
          <span>{{ t('settings.systemSettings') }}</span>
        </div>
        <div class="rail-desc">滿板雙欄視覺架構 · 所有選項一目了然</div>
      </div>
      <nav class="rail-nav-list" role="tablist" :aria-label="t('settings.tabs.label')">
        <button
          v-for="(tab, index) in settingsTabs"
          :key="tab.id"
          :id="`railTab-${tab.id}`"
          type="button"
          class="rail-nav-item"
          role="tab"
          :class="{ active: activeSettingsTab === tab.id }"
          :aria-selected="activeSettingsTab === tab.id"
          :aria-controls="`catPanel-${tab.id}`"
          :tabindex="activeSettingsTab === tab.id ? 0 : -1"
          @click="selectSettingsTab(tab.id)"
          @keydown="handleTabKeydown($event, index)"
        >
          <div class="rail-item-left">
            <i :class="tab.icon"></i>
            <span>{{ tab.label }}</span>
          </div>
          <span class="rail-item-badge" v-if="tab.badge">{{ tab.badge }}</span>
        </button>
      </nav>
    </aside>

    <!-- ★ 右側主設定空間：100% 滿板自適應，無任何 1100px 截斷！ -->
    <main class="settings-main-container">
      <div class="settings-content-scroll" ref="settingsContentRef">

        <div v-if="loadingSettings" class="runtime-state-banner" role="status">
          <i class="bi bi-arrow-repeat spin" aria-hidden="true"></i>
          <span>正在載入目前 Prompt、數位人與執行設定…</span>
        </div>
        <div v-else-if="settingsError" class="runtime-state-banner error" role="alert">
          <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
          <span>無法讀取目前設定：{{ settingsError }}</span>
          <button type="button" class="btn-retry" @click="loadRuntimePanel">重新載入</button>
        </div>

        <!-- ── 分類 1：AI 模型與對話規則 (滿板雙欄 Bento 佈局) ── -->
        <div
          v-show="activeSettingsTab === 'ai'"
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

            <!-- 回覆模式 (串流 vs 舊模式) -->
            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="llm-reply-mode" class="field-main-label">{{ t('settings.llm.replyMode') }}</label>
                <span id="llm-reply-mode-hint" class="field-sub-hint">邊生成邊合成音視訊，降低首字延遲 (約 550ms)</span>
              </div>
              <div class="field-control-area">
                <select
                  id="llm-reply-mode"
                  class="std-select"
                  v-model="selectedReplyMode"
                  :disabled="applyingLlm || loadingSettings"
                  aria-describedby="llm-reply-mode-hint"
                >
                  <option value="legacy">{{ t('settings.llm.legacyMode') }}</option>
                  <option value="streaming">{{ t('settings.llm.streamingMode') }}</option>
                </select>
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
        </div>

        <!-- ── 分類 2：數位人與畫質 (滿板寬敞角色展示) ── -->
        <div
          v-show="activeSettingsTab === 'avatar'"
          class="settings-category-panel"
          id="catPanel-avatar"
          role="tabpanel"
          aria-labelledby="railTab-avatar"
        >
          <PrerecordedAvatarPanel :avatar-id="selectedAvatarId" :engine="selectedEngine" :is-current="selectedAvatarId === runtime.avatar.avatar_id" @applied="loadRuntimeSettings" @loaded="onPresentationLoaded" />
          <!-- 左欄：演算法引擎與貼回畫質參數 -->
          <section v-if="selectedPresentation !== 'prerecorded'" class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-layers-fill"></i> MuseTalk 即時嘴型與畫質設定</div>
                <div class="card-subtitle-desc">選擇驅動人臉口型的神經網路架構與高清貼回參數。</div>
              </div>
              <button
                type="button"
                class="btn-apply-primary"
                style="padding: 6px 14px; font-size: 12px;"
                :disabled="applyingQuality"
                @click="handleApplyMouthQuality"
              >
                <i class="bi bi-check2" :class="{ spin: applyingQuality }"></i> 套用畫質
              </button>
            </div>

            <div class="grid-options-row">
              <div
                class="option-card-btn"
                :class="{ selected: selectedEngine === 'musetalk' }"
                @click="selectEngine('musetalk')"
              >
                <div class="opt-header-line">
                  <span class="opt-title">MuseTalk (Supported / Commercial)</span>
                  <span class="opt-badge">推薦高畫質</span>
                </div>
                <span class="opt-detail">潛空間擴散模型，口型細緻自然，邊緣連續無抖動。</span>
              </div>
              <div
                class="option-card-btn"
                :class="{ selected: selectedEngine === 'wav2lip' }"
                @click="selectEngine('wav2lip')"
              >
                <div class="opt-header-line">
                  <span class="opt-title">Wav2Lip (Research / Non-commercial)</span>
                  <span class="opt-badge" style="background: rgba(14,165,233,0.15); color: #38bdf8;">極速輕量</span>
                </div>
                <span class="opt-detail">傳統 GAN 架構，顯存消耗低，適合輕量邊緣設備。</span>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="avatar-output-height" class="field-main-label">{{ t('settings.videoOutput.title') }}</label>
                <span id="avatar-output-hint" class="field-sub-hint">{{ t('settings.videoOutput.hint') }}</span>
              </div>
              <div class="field-control-area" style="display: flex; flex-direction: column; align-items: stretch; gap: 8px;">
                <select
                  id="avatar-output-height"
                  class="std-select"
                  v-model.number="selectedOutputHeight"
                  :disabled="applyingVideo"
                  aria-describedby="avatar-output-hint avatar-output-dimensions avatar-output-error"
                  :aria-invalid="Boolean(videoError)"
                >
                  <option v-for="height in outputHeightOptions" :key="height" :value="height">
                    {{ height === 0 ? t('settings.videoOutput.original') : `${height} px` }}
                  </option>
                </select>
                <span id="avatar-output-dimensions" class="field-sub-hint" aria-live="polite">
                  {{ outputDimensions ? `${t('settings.videoOutput.dimensions')} ${outputDimensions}` : t('settings.videoOutput.keepRatio') }}
                </span>
                <button
                  type="button"
                  class="btn-apply-primary"
                  style="min-height: 44px;"
                  :disabled="applyingVideo || !videoDirty"
                  @click="handleApplyVideoSettings"
                >
                  {{ t('settings.videoOutput.apply') }}
                </button>
                <span id="avatar-output-error" v-show="videoError" role="alert" style="color: var(--danger);">{{ videoError }}</span>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="paste-interpolation" class="field-main-label">{{ t('settings.quality.pasteInterpolation') }}</label>
                <span class="field-sub-hint">Lanczos 提供最佳邊緣文字級銳利度</span>
              </div>
              <div class="field-control-area">
                <select
                  id="paste-interpolation"
                  class="std-select"
                  v-model="qualityDraft.paste_interpolation"
                >
                  <option value="lanczos">Lanczos (最佳高清晰度 · 推薦)</option>
                  <option value="bicubic">Bicubic (雙立方平滑)</option>
                  <option value="bilinear">Bilinear (傳統雙線性)</option>
                </select>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="mouth-sharpen" class="field-main-label">{{ t('settings.quality.mouthSharpen') }}</label>
                <span class="field-sub-hint">消除唇邊貼回模糊，建議 0.5–0.8</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    id="mouth-sharpen"
                    type="range"
                    class="std-range"
                    min="0"
                    max="2"
                    step="0.1"
                    v-model.number="qualityDraft.mouth_sharpen"
                  >
                  <span class="std-val-pill">{{ qualityDraft.mouth_sharpen }}</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="bbox-shift" class="field-main-label">{{ t('settings.quality.bboxShift') }}</label>
                <span class="field-sub-hint">調整唇部框選區域上下偏移</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    id="bbox-shift"
                    type="range"
                    class="std-range"
                    min="-30"
                    max="30"
                    step="1"
                    v-model.number="qualityDraft.bbox_shift"
                  >
                  <span class="std-val-pill">{{ qualityDraft.bbox_shift }}px</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="extra-margin" class="field-main-label">{{ t('settings.quality.extraMargin') }}</label>
                <span class="field-sub-hint">外擴邊距控制</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    id="extra-margin"
                    type="range"
                    class="std-range"
                    min="0"
                    max="50"
                    step="1"
                    v-model.number="qualityDraft.extra_margin"
                  >
                  <span class="std-val-pill">{{ qualityDraft.extra_margin }}px</span>
                </div>
              </div>
            </div>

            <div style="font-size: 11.5px; color: var(--text-tertiary); margin-top: 10px; line-height: 1.5;">
              {{ t('settings.quality.rebuildHint') }}
            </div>
          </section>

          <!-- 右欄：滿板大縮圖角色相簿與匯入 -->
          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-person-bounding-box"></i> 現有數位人角色庫</div>
                <div class="card-subtitle-desc">全景滿板展示，解析度與規格一清二楚。</div>
              </div>
              <button
                type="button"
                class="btn-apply-primary"
                style="padding: 6px 14px; font-size: 12px;"
                :disabled="applyingAvatar"
                @click="handleApplyAvatar"
              >
                <i class="bi bi-check2" :class="{ spin: applyingAvatar }"></i> 切換角色
              </button>
            </div>

            <div v-if="filteredCharacters.length" class="avatar-cards-grid">
              <div
                v-for="char in filteredCharacters"
                :key="char.id"
                class="avatar-item-card"
                :class="{ selected: selectedAvatarId === char.id }"
                @click="selectCharacter(char.id)"
              >
                <div class="avatar-preview-face">
                  <img v-if="char.preview_url || char.thumbnail" :src="char.preview_url || char.thumbnail" :alt="char.label || char.name || char.id" style="width: 100%; height: 100%; object-fit: cover; border-radius: var(--radius-sm);">
                  <i v-else class="bi bi-person-fill"></i>
                  <span class="avatar-badge-active" v-if="runtime.avatar.avatar_id === char.id">使用中</span>
                </div>
                <div class="avatar-meta-row">
                  <div class="avatar-name-txt">{{ char.label || char.name || char.id }}</div>
                  <div class="avatar-specs-txt">{{ char.resolution || '1080x1920' }} · {{ char.fps || 25 }}fps · {{ selectedEngine }}</div>
                </div>
                <div style="padding: 0 10px 10px; display: flex; justify-content: space-between; align-items: center; gap: 8px;">
                  <small>{{ char.green_screen ? '綠幕角色 · 可換背景' : '既有角色' }}</small>
                  <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px;"
                    :disabled="runtime.avatar.avatar_id === char.id || importing"
                    :aria-label="`刪除 ${char.label || char.id}`"
                    @click.stop="requestDeleteAvatar(char)">刪除</button>
                </div>
              </div>
            </div>
            <div v-else-if="!filteredCharacters.length && !loadingSettings" class="empty-state-card">
              <i class="bi bi-person-video3" aria-hidden="true"></i>
              <strong>目前沒有可顯示的數位人角色</strong>
              <span v-if="settingsError">請先重新連線後端並重新載入設定。</span>
              <span v-else>{{ t('settings.avatar.emptyCharacters') }}</span>
            </div>

            <details v-if="archivedCharacters.items.length" style="margin-top: 14px;">
              <summary style="cursor: pointer; font-size: 12px;">本機回收區（{{ archivedCharacters.items.length }}）</summary>
              <div v-for="item in archivedCharacters.items" :key="item.archive_name"
                style="display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 0;">
                <span style="font-size: 12px;">{{ item.avatar_id }}</span>
                <div style="display: flex; align-items: center; gap: 6px;">
                  <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px;"
                    @click="handleRestoreAvatar(item.archive_name)">復原</button>
                  <button type="button" class="btn-danger" style="padding: 3px 8px; font-size: 11px;"
                    :aria-label="`永久刪除 ${item.avatar_id}`"
                    @click="requestPermanentlyDeleteAvatar(item)">刪除</button>
                </div>
              </div>
            </details>

            <div style="border-top: 1px solid var(--border-subtle); padding-top: 14px; margin-top: 12px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-cloud-arrow-up-fill" style="color: var(--brand-light);"></i> 匯入自訂短影片以產生新角色
              </span>
              <div
                style="border: 1.5px dashed var(--border-default); border-radius: var(--radius-md); padding: 18px; text-align: center; color: var(--text-tertiary); background: var(--bg-input); cursor: pointer;"
                @dragover.prevent="onImportDragOver"
                @drop.prevent="onImportDrop"
                @click="importFileInput?.click()"
              >
                <input
                  ref="importFileInput"
                  type="file"
                  accept="video/mp4,video/quicktime,video/webm"
                  style="display: none;"
                  @change="onImportFileChange"
                >
                <i class="bi bi-film" style="font-size: 26px; color: var(--brand-light); display: block; margin-bottom: 6px;"></i>
                <span v-if="importFile">{{ importFile.name }} (點擊替換)</span>
                <span v-else>拖曳 MP4 / MOV 正面影片至此，或點擊選取檔案</span>
              </div>
              <label v-if="selectedEngine === 'musetalk'" style="display: flex; gap: 8px; align-items: center; margin-top: 10px; font-size: 12px;">
                <input type="checkbox" v-model="importGreenScreen"> 上傳影片為綠幕素材（建立後可使用舞台背景）
              </label>
              <div v-if="importFile" style="margin-top: 10px; display: flex; gap: 8px; align-items: center;">
                <input
                  type="text"
                  class="chat-text-entry"
                  v-model="importAvatarId"
                  :placeholder="importNamePlaceholder"
                  :disabled="importing"
                  style="flex: 1;"
                >
                <button
                  type="button"
                  class="btn-apply-primary"
                  :disabled="!canStartImport"
                  @click="handleImportCharacter"
                >
                  {{ importing ? '建立中…' : '開始建立' }}
                </button>
              </div>
              <div
                v-if="importing && importJob"
                class="stt-prewarm-progress"
                role="status"
                aria-live="polite"
                style="margin-top: 10px;"
              >
                <div
                  class="progress-track"
                  role="progressbar"
                  aria-label="角色建立進度"
                  :aria-valuenow="importJob.progress ?? 0"
                  aria-valuemin="0"
                  aria-valuemax="100"
                >
                  <div
                    class="progress-fill"
                    :style="{ width: `${Math.max(4, Math.min(100, Number(importJob.progress) || 0))}%`, height: '100%', background: 'linear-gradient(90deg, var(--brand), var(--brand-light))', borderRadius: '2px', transition: 'width 0.25s ease' }"
                  ></div>
                </div>
                <p style="font-size: 12px; color: var(--text-tertiary); margin-top: 6px; margin-bottom: 0;">
                  {{ importJob.progress ?? 0 }}% · {{ importJob.message || '正在處理角色素材' }}
                </p>
              </div>
              <div
                v-if="importError"
                class="runtime-state-banner error"
                role="alert"
                style="margin-top: 10px; margin-bottom: 0; min-height: 0; padding: 8px 12px; font-size: 12px;"
              >
                <i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
                <span>{{ importError }}</span>
              </div>
            </div>
          </section>
        </div>

        <!-- ── 分類 3：舞台與看板排版 (滿板大尺寸 9:16 對照視窗) ── -->
        <div
          v-show="activeSettingsTab === 'stage'"
          class="settings-category-panel"
          id="settings-panel-stage"
          role="tabpanel"
          aria-labelledby="railTab-stage"
        >
          <section class="setting-card" style="grid-column: 1 / -1;">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-image"></i> 演播場景背景</div>
                <div class="card-subtitle-desc">共用同一場景；圖片、循環影片及 GIF 均可作為背景。講話中也可切換。</div>
              </div>
              <button type="button" class="btn-secondary" :disabled="backgrounds.busy || !backgrounds.background_id"
                @click="handleSelectBackground('')">顯示原始綠幕</button>
            </div>
            <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 14px;">
              <input ref="backgroundFileInput" type="file" accept="image/jpeg,image/png,image/webp,image/gif,video/mp4,video/quicktime,video/webm" aria-label="選擇舞台背景">
              <button type="button" class="btn-apply-primary" :disabled="backgrounds.busy" @click="handleUploadBackground">上傳背景</button>
              <small v-if="backgrounds.error" role="alert" style="color: #e57070;">{{ backgrounds.error }}</small>
            </div>
            <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 12px;">
              <div v-for="item in backgrounds.items" :key="item.id" style="min-width: 0;">
                <button type="button" class="option-card-btn"
                  :class="{ selected: backgrounds.background_id === item.id }"
                  :disabled="backgrounds.busy" @click="handleSelectBackground(item.id)"
                  style="padding: 6px; text-align: left; overflow: hidden; width: 100%;">
                  <img v-if="item.preview_url" :src="item.preview_url" :alt="item.label"
                    style="width: 100%; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 4px;">
                  <span class="opt-title" style="display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">{{ item.label }}</span>
                  <small>{{ item.kind === 'video' ? '循環影片' : item.kind === 'gif' ? 'GIF' : '圖片' }}</small>
                </button>
                <button type="button" class="btn-secondary"
                  style="width: 100%; margin-top: 5px; padding: 4px 8px; font-size: 11px;"
                  :disabled="backgrounds.busy || backgrounds.background_id === item.id"
                  :title="backgrounds.background_id === item.id ? '請先切換背景再刪除' : `刪除 ${item.label}`"
                  @click="requestDeleteBackground(item)">刪除背景</button>
              </div>
            </div>
            <p v-if="!backgrounds.items.length && !backgrounds.loading" style="font-size: 12px; color: var(--text-tertiary);">尚無背景，請先上傳。</p>
            <details v-if="backgrounds.archivedItems.length" style="margin-top: 14px;">
              <summary style="cursor: pointer; font-size: 12px;">背景回收區（{{ backgrounds.archivedItems.length }}）</summary>
              <div v-for="item in backgrounds.archivedItems" :key="item.archive_name"
                style="display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 0;">
                <span style="font-size: 12px;">{{ item.label }}</span>
                <button type="button" class="btn-secondary" style="padding: 3px 8px; font-size: 11px;"
                  :disabled="backgrounds.busy" @click="handleRestoreBackground(item.archive_name)">復原</button>
              </div>
            </details>
          </section>
          <!-- 左欄：看板排版參數與九宮格 -->
          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-layout-wtf"></i> 看板視覺風格樣式</div>
                <div class="card-subtitle-desc">設定浮動看板的材質外觀、尺寸與九宮格定位。</div>
              </div>
              <button
                type="button"
                class="btn-apply-primary"
                style="padding: 6px 14px; font-size: 12px;"
                :disabled="applyingStage"
                @click="handleApplyStage"
              >
                <i class="bi bi-check2" :class="{ spin: applyingStage }"></i> 套用舞台設定
              </button>
            </div>

            <!-- 看板風格卡片: glass / slate / cue -->
            <div class="grid-options-row" style="grid-template-columns: repeat(3, 1fr);">
              <div
                v-for="style in stageBoardStyles"
                :key="style.id"
                :id="`stage-board-style-${style.id}`"
                class="option-card-btn"
                :class="{ selected: selectedBoardStyle === style.id }"
                @click="selectedBoardStyle = style.id"
              >
                <span class="opt-title">{{ style.icon }} {{ style.label }}</span>
                <span class="opt-detail">{{ style.desc }}</span>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label class="field-main-label">看板寬度 (Width px)</label>
                <span class="field-sub-hint">舞台畫布內的橫向尺寸 (200–720px)</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    type="range"
                    class="std-range"
                    min="200"
                    max="720"
                    step="10"
                    v-model.number="selectedBoardWidth"
                  >
                  <span class="std-val-pill">{{ selectedBoardWidth }}px</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label class="field-main-label">看板高度 (Height px)</label>
                <span class="field-sub-hint">條列項目展開的縱向高度 (180–720px)</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    type="range"
                    class="std-range"
                    min="180"
                    max="720"
                    step="10"
                    v-model.number="selectedBoardHeight"
                  >
                  <span class="std-val-pill">{{ selectedBoardHeight }}px</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label class="field-main-label">背景半透明度 (%)</label>
                <span class="field-sub-hint">透出人物背景同時維持字型對比</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    type="range"
                    class="std-range"
                    min="0"
                    max="90"
                    step="5"
                    v-model.number="selectedBoardTransparency"
                  >
                  <span class="std-val-pill">{{ selectedBoardTransparency }}%</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="stage-caption-max-chars" class="field-main-label">舞台字幕上限</label>
                <span class="field-sub-hint">保留最新字幕片段的最大字元數 (20–2000)</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    id="stage-caption-max-chars"
                    type="number"
                    class="std-range"
                    min="20"
                    max="2000"
                    step="10"
                    v-model.number="selectedStageCaptionMaxChars"
                  >
                  <span class="std-val-pill">{{ selectedStageCaptionMaxChars }} 字</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="stage-idle-reset-seconds" class="field-main-label">舞台回答清除時間</label>
                <span id="stage-idle-reset-hint" class="field-sub-hint">閒置後只清字幕與看板，保留對話記憶及附件；閒置 120 秒才完整清空。處理及回答期間暫停計時。</span>
              </div>
              <div class="field-control-area flex-col">
                <input
                  id="stage-idle-reset-seconds"
                  type="number"
                  class="std-input"
                  min="3"
                  max="300"
                  step="1"
                  v-model.number="selectedStageIdleResetSeconds"
                  :aria-invalid="stageIdleResetError"
                  aria-describedby="stage-idle-reset-hint stage-idle-reset-error"
                >
                <span id="stage-idle-reset-error" v-if="stageIdleResetError" class="field-sub-hint" role="alert">請輸入 3–300 秒的整數。</span>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="stage-board-preview" class="field-main-label">常態預覽看板</label>
                <span class="field-sub-hint">在舞台與控制台中預設顯示示範看板</span>
              </div>
              <div class="field-control-area">
                <label class="std-switch">
                  <input
                    id="stage-board-preview"
                    type="checkbox"
                    v-model="selectedBoardPreview"
                  >
                  <span class="std-slider-track"></span>
                </label>
              </div>
            </div>

            <div class="stage-composer-controls" style="border-top:1px solid var(--border-subtle);padding-top:14px">
              <label class="field-main-label"><input type="checkbox" v-model="composerDraft.composer_enabled"> 開啟舞台文字與附件輸入</label>
              <p class="field-sub-hint">套用所有舞台；各場對話與附件互相獨立。高度隨舞台等比縮放，內容較多時在框內捲動；預覽與舞台都會避開回覆文字區。</p>
              <div class="stage-position-sliders">
                <template v-for="field in composerFields" :key="field.key">
                  <label :for="field.key">{{ field.label }} {{ composerDraft[field.key] }}{{ field.unit }}</label>
                  <input :id="field.key" type="range" class="std-range" :min="field.min" :max="field.max" step="1" v-model.number="composerDraft[field.key]">
                </template>
              </div>
              <label for="composer-placeholder-zh" class="field-main-label">中文輸入提示</label>
              <input id="composer-placeholder-zh" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_zh">
              <label for="composer-placeholder-en" class="field-main-label">英文輸入提示</label>
              <input id="composer-placeholder-en" class="std-input" maxlength="200" v-model="composerDraft.composer_placeholder_en">
            </div>
            <div class="stage-caption-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-badge-cc-fill" style="color: var(--brand-light);"></i> 即時字幕帶展示區域
              </span>
              <div class="stage-position-sliders">
                <label for="stage-caption-x">水平位置 {{ selectedCaptionX }}%</label>
                <input id="stage-caption-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionX">
                <label for="stage-caption-y">垂直位置 {{ selectedCaptionY }}%</label>
                <input id="stage-caption-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedCaptionY">
                <label for="stage-caption-width">展示寬度 {{ selectedCaptionWidth }}%</label>
                <input id="stage-caption-width" type="range" class="std-range" min="40" max="100" step="1" v-model.number="selectedCaptionWidth">
              </div>
              <span class="field-sub-hint">可在右側舞台直接拖曳字幕帶；滑桿可精準調整位置與寬度。</span>
            </div>

            <!-- 九宮格定位器 -->
            <div style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-grid-3x3" style="color: var(--brand-light);"></i> 舞台位置九宮格快速對齊
              </span>
              <div class="position-alignment-box">
                <div class="grid-9-matrix" id="gridMatrix9">
                  <button
                    v-for="preset in boardPresets"
                    :key="preset.id"
                    type="button"
                    class="matrix-btn"
                    :class="{ active: selectedBoardPreset === preset.id }"
                    @click="selectBoardPreset(preset.id)"
                    :title="t(preset.labelKey)"
                  ></button>
                </div>
                <div style="font-size: 12px; color: var(--text-tertiary); line-height: 1.5;">
                  點選九宮格定位，即時觀察右側 9:16 大尺寸舞台縮圖連動。<br>
                  預設為「右上」，避免遮擋人物臉頰與底部字幕帶。
                </div>
              </div>
            </div>

            <div class="stage-mic-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-mic-fill" style="color: var(--brand-light);"></i> 麥克風位置
              </span>
              <div class="position-alignment-box">
                <div class="grid-9-matrix" id="stageMicGridMatrix">
                  <button
                    v-for="preset in boardPresets"
                    :key="`mic-${preset.id}`"
                    type="button"
                    class="matrix-btn"
                    :class="{ active: selectedMicPreset === preset.id }"
                    :aria-label="`麥克風：${t(preset.labelKey)}`"
                    @click="selectMicPreset(preset.id)"
                  ></button>
                </div>
                <div style="font-size: 12px; color: var(--text-tertiary); line-height: 1.5;">
                  麥克風按鈕的位置會與右側舞台預覽同步，避免遮擋人物或看板。
                </div>
              </div>
              <div class="stage-position-sliders">
                <label for="stage-mic-x">水平位置 {{ selectedMicX }}%</label>
                <input id="stage-mic-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicX" @input="markMicPositionCustom">
                <label for="stage-mic-y">垂直位置 {{ selectedMicY }}%</label>
                <input id="stage-mic-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedMicY" @input="markMicPositionCustom">
              </div>
            </div>

            <div class="stage-open-board-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-layout-sidebar-inset-reverse" style="color: var(--brand-light);"></i> 展開看板按鈕位置
              </span>
              <div class="stage-position-sliders">
                <label for="stage-board-open-x">水平位置 {{ selectedBoardOpenX }}%</label>
                <input id="stage-board-open-x" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenX">
                <label for="stage-board-open-y">垂直位置 {{ selectedBoardOpenY }}%</label>
                <input id="stage-board-open-y" type="range" class="std-range" min="0" max="100" step="1" v-model.number="selectedBoardOpenY">
              </div>
            </div>

            <div class="stage-welcome-controls" style="border-top: 1px solid var(--border-subtle); padding-top: 14px;">
              <span style="font-size: 13px; font-weight: 600; display: block; margin-bottom: 8px;">
                <i class="bi bi-chat-square-quote-fill" style="color: var(--brand-light);"></i> 舞台歡迎詞與訪客推薦提問
              </span>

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
            </div>
          </section>

          <!-- 右欄：大尺寸 9:16 舞台即時對照全景視窗 (滿板震撼) -->
          <section class="stage-live-preview-card stage-layout-preview">
            <span style="font-size: 14px; font-weight: 700; color: var(--text-primary); display: flex; align-items: center; gap: 6px;">
              <i class="bi bi-eye-fill" style="color: var(--brand-light);"></i> 9:16 舞台即時對照全景 (所見即所得)
            </span>
            <div
              ref="stagePreviewRef"
              class="interactive-large-stage stage-direct-editor standalone-stage-preview" data-composer-canvas
              :data-board-style="selectedBoardStyle"
              @pointermove="moveStageDirectEdit"
              @pointerup="finishStageDirectEdit"
              @pointercancel="finishStageDirectEdit"
            >
              <img
                v-if="stageScenePreviewUrl"
                class="stage-preview-avatar"
                :src="stageScenePreviewUrl"
                :alt="`${stagePreviewAvatarName} 數位人舞台預覽`"
              >
              <div v-else class="mini-avatar-shape"></div>
              <div class="stage-preview-mode"><span class="stage-preview-mode-dot"></span><span>點擊開始收音</span></div>
              <!-- 即時同步的浮動看板 -->
              <div
                class="mini-board-rect stage-preview-float-board"
                id="miniBoardRect"
                :class="`board-style-${selectedBoardStyle}`"
                :style="stagePreviewBoardStyle"
                role="button"
                tabindex="0"
                aria-label="拖曳調整看板位置"
                @pointerdown.stop.prevent="startStageDirectEdit('board', $event)"
              >
                <div class="stage-preview-board-header">
                  <span>回答看板</span>
                  <span class="stage-preview-count-pill">預覽</span>
                </div>
                <div class="stage-preview-board-content">
                  <span class="stage-preview-kicker">ON SCREEN</span>
                  <strong>第一次展示，準備這四件事</strong>
                  <span class="stage-preview-source">控制台預覽 · 對位置與大小</span>
                  <span class="stage-preview-item"><b>01</b> 選擇看板位置，避免遮擋人物與字幕。</span>
                  <span class="stage-preview-item"><b>02</b> 拖曳整張看板即可移動。</span>
                </div>
              </div>
              <button
                type="button"
                class="stage-preview-board-open"
                :style="stagePreviewBoardOpenPresentation.style"
                :data-edge="stagePreviewBoardOpenPresentation.edge"
                aria-label="拖曳調整展開看板按鈕位置"
                @pointerdown.stop.prevent="startStageDirectEdit('board-open', $event)"
              ><span class="stage-board-open-icon" aria-hidden="true">{{ stagePreviewBoardOpenPresentation.icon }}</span> 展開看板</button>
              <ConversationComposer v-if="composerDraft.composer_enabled" class="stage-preview-composer"
                stage preview :settings="composerDraft" :enabled="composerDraft.composer_enabled"
                @layout="stagePreviewComposerBox = $event"
                @pointerdown.stop.prevent="startStageDirectEdit('composer', $event)"
                tabindex="0" role="img" aria-label="輸入框位置預覽，可使用左側滑桿調整" />
              <div class="stage-preview-mic-wrap" :style="stagePreviewMicStyle">
                <button
                  type="button"
                  class="stage-preview-mic"
                  aria-label="拖曳調整麥克風位置"
                  @pointerdown.stop.prevent="startStageDirectEdit('mic', $event)"
                >
                  <span class="stage-preview-ring"></span><span class="stage-preview-ring second"></span>
                  <i class="bi bi-mic-fill"></i>
                </button>
                <span class="stage-preview-mic-hint">直接說話</span>
              </div>
              <div
                class="stage-preview-captions" ref="stagePreviewCaptionRef"
                :style="stagePreviewCaptionStyle"
                role="button"
                tabindex="0"
                aria-label="拖曳調整即時字幕帶展示區域"
                @pointerdown.stop.prevent="startStageDirectEdit('caption', $event)"
              >
                <span class="stage-preview-said">準備好後，直接開始對話</span>
                <div class="stage-preview-reply">「即時字幕帶展示區域」</div>
              </div>
            </div>
            <span style="font-size: 11.5px; color: var(--text-tertiary);">
              可直接拖曳輸入框、看板、麥克風或展開看板按鈕；放開後會套用並保存到數位人舞台。亦可用左側滑桿微調。
            </span>
          </section>
        </div>

        <!-- ── 分類 4：語音活動與辨識 ── -->
        <div
          v-show="activeSettingsTab === 'voice'"
          class="settings-category-panel"
          id="catPanel-voice"
          role="tabpanel"
          aria-labelledby="railTab-voice"
        >
          <!-- 左欄：Silero VAD 免持收音 -->
          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-soundwave"></i> Silero VAD 語音端點偵測</div>
                <div class="card-subtitle-desc">全雙工免持對話核心，自動判斷發話開始與停頓結束。</div>
              </div>
              <button
                type="button"
                class="btn-apply-primary"
                style="padding: 6px 14px; font-size: 12px;"
                :disabled="applyingVad"
                @click="handleApplyVad"
              >
                <i class="bi bi-check2" :class="{ spin: applyingVad }"></i> 套用 VAD
              </button>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">啟用免持全雙工收音</span>
                <span class="field-sub-hint">開口即錄，停頓超過閥值自動送出</span>
              </div>
              <div class="field-control-area">
                <label class="std-switch">
                  <input type="checkbox" v-model="vadDraft.enabled">
                  <span class="std-slider-track"></span>
                </label>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">發話判定門檻 (Threshold)</span>
                <span class="field-sub-hint">閥值愈高抗噪愈佳，建議 0.45–0.55</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    type="range"
                    class="std-range"
                    min="0.1"
                    max="0.9"
                    step="0.05"
                    v-model.number="vadDraft.threshold"
                  >
                  <span class="std-val-pill">{{ vadDraft.threshold }}</span>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">最小靜音判定時間 (ms)</span>
                <span class="field-sub-hint">停頓超過此毫秒數即視為發話完畢</span>
              </div>
              <div class="field-control-area">
                <div class="std-slider-combo">
                  <input
                    type="range"
                    class="std-range"
                    min="200"
                    max="1500"
                    step="50"
                    v-model.number="vadDraft.min_silence_duration_ms"
                  >
                  <span class="std-val-pill">{{ vadDraft.min_silence_duration_ms }}ms</span>
                </div>
              </div>
            </div>
          </section>

          <!-- 右欄：STT 與 TTS 雙引擎設定 -->
          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-translate"></i> STT 語音辨識與 TTS 語音合成</div>
                <div class="card-subtitle-desc">配置音訊轉換模型與數位人播音音色。</div>
              </div>
              <div style="display: flex; gap: 8px;">
                <button
                  type="button"
                  class="btn-apply-primary"
                  style="padding: 6px 14px; font-size: 12px;"
                  :disabled="applyingStt"
                  @click="handleApplySpeech('stt')"
                >
                  <i class="bi bi-check2" :class="{ spin: applyingStt }"></i> 套用 STT
                </button>
                <button
                  type="button"
                  class="btn-apply-primary"
                  style="padding: 6px 14px; font-size: 12px;"
                  :disabled="applyingTts"
                  @click="handleApplySpeech('tts')"
                >
                  <i class="bi bi-check2" :class="{ spin: applyingTts }"></i> 套用 TTS
                </button>
              </div>
            </div>

            <!-- STT 引擎 -->
            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">STT 語音辨識引擎</span>
              </div>
              <div class="field-control-area">
                <select id="stt-engine" class="std-select" v-model="sttDraft.type">
                  <option
                    v-for="engine in sttEngineOptions"
                    :key="engine.id"
                    :value="engine.id"
                    :disabled="engine.available === false && engine.id !== sttDraft.type"
                  >
                    {{ engine.label || engine.id }}{{ engine.available === false ? '（未安裝）' : '' }}
                  </option>
                </select>
              </div>
            </div>

            <div class="setting-form-row" v-if="sttModelOptions.length || useCustomSttPath">
              <div class="field-label-group">
                <label for="stt-model-size" class="field-main-label">辨識模型</label>
              </div>
              <div class="field-control-area">
                <SpeechPathField
                  :picker-state="pathPickerState"
                  button-label="選擇資料夾"
                  @pick="chooseSpeechPath('stt', 'directory')"
                >
                  <input
                    v-if="useCustomSttPath"
                    id="stt-model-size"
                    class="chat-text-entry"
                    type="text"
                    v-model.trim="sttDraft.model_size"
                    placeholder="輸入伺服器上的模型資料夾路徑"
                  >
                  <select v-else id="stt-model-size" class="std-select" v-model="sttDraft.model_size">
                    <option v-for="model in sttModelOptions" :key="model" :value="model">{{ model }}</option>
                  </select>
                  <template #actions>
                    <button
                      type="button"
                      id="stt-custom-path-toggle"
                      class="btn btn-outline-secondary"
                      @click="toggleCustomSttPath"
                    >
                      {{ useCustomSttPath ? '預設清單' : '自訂路徑' }}
                    </button>
                  </template>
                </SpeechPathField>
              </div>
            </div>

            <!-- STT 辨識語言 -->
            <div class="setting-form-row">
              <div class="field-label-group">
                <label for="stt-language" class="field-main-label">語音辨識語言（中／英設定）</label>
                <span class="field-sub-hint">設定 STT 對中文與英文語音輸入的辨識模式</span>
              </div>
              <div class="field-control-area">
                <select id="stt-language" class="std-select" v-model="sttDraft.language">
                  <option value="auto">自動偵測 (中 / 英)</option>
                  <option value="zh">繁體中文 (zh)</option>
                  <option value="en">English (en)</option>
                </select>
              </div>
            </div>

            <!-- FunASR 繁簡字元集 -->
            <div class="setting-form-row" v-if="sttDraft.type === 'funasr'">
              <div class="field-label-group">
                <span class="field-main-label">輸出文字字元集</span>
              </div>
              <div class="field-control-area">
                <select class="std-select" v-model="sttDraft.output_script">
                  <option value="traditional-tw">繁體中文 (台灣正體)</option>
                  <option value="simplified">簡體中文</option>
                </select>
              </div>
            </div>

            <!-- STT 預熱進度條 -->
            <div
              v-if="applyingStt"
              class="stt-prewarm-progress"
              role="status"
              aria-live="polite"
              style="margin-bottom: 12px;"
            >
              <div
                class="progress-track"
                role="progressbar"
                :aria-label="t('settings.speech.prewarmProgressLabel')"
                :aria-valuetext="t('settings.speech.prewarming')"
              >
                <div class="progress-fill progress-fill-indeterminate"></div>
              </div>
              <p style="font-size: 12px; color: var(--text-tertiary); margin-top: 4px;">
                {{ speech.stt.local_model_ready && sttDraft.type === 'funasr'
                  ? t('settings.speech.localPrewarmProgressHint')
                  : t('settings.speech.prewarmProgressHint') }}
              </p>
            </div>

            <!-- TTS 引擎 -->
            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">TTS 語音合成引擎</span>
              </div>
              <div class="field-control-area">
                <select class="std-select" v-model="ttsDraft.type">
                  <option value="edgetts">Edge-TTS (雲端免顯存 · 低延遲)</option>
                  <option value="googletts">Google Cloud TTS (雙語雲端 · 雲端額度護欄)</option>
                </select>
              </div>
            </div>

            <!-- Edge TTS 中文語音設定與英文語音設定 -->
            <template v-if="ttsDraft.type === 'edgetts'">
              <div class="setting-form-row">
                <div class="field-label-group">
                  <label for="tts-voice-zh-tw" class="field-main-label">中文語音設定 (zh-TW)</label>
                  <span class="field-sub-hint">當前繁體中文模式使用的播音聲線</span>
                </div>
                <div class="field-control-area">
                  <select id="tts-voice-zh-tw" class="std-select" v-model="ttsDraft.ref_file">
                    <option v-for="voice in edgeVoiceOptions" :key="voice.id" :value="voice.id">
                      {{ voice.label || `${voice.name || voice.id}${voice.gender ? `（${voice.gender === 'female' ? '女聲' : '男聲'}）` : ''}` }}
                    </option>
                  </select>
                </div>
              </div>

              <div class="setting-form-row">
                <div class="field-label-group">
                  <label for="tts-voice-en-us" class="field-main-label">英文語音設定 (en-US)</label>
                  <span class="field-sub-hint">當前英文模式使用的播音聲線</span>
                </div>
                <div class="field-control-area">
                  <select id="tts-voice-en-us" class="std-select" v-model="ttsDraft.voice_en_us">
                    <option v-for="voice in edgeEnVoiceOptions" :key="voice.id" :value="voice.id">
                      {{ voice.label || `${voice.name || voice.id}${voice.gender ? `（${voice.gender === 'female' ? '美式女聲' : '美式男聲'}）` : ''}` }}
                    </option>
                  </select>
                </div>
              </div>
            </template>

            <!-- Google Cloud TTS 雙語動態聲線與語速設定 -->
            <template v-else-if="ttsDraft.type === 'googletts'">
              <div
                class="google-credential-status"
                :class="speech.tts.google_credentials_ready ? 'ready' : 'pending'"
                role="status"
              >
                <i :class="speech.tts.google_credentials_ready ? 'bi bi-check-circle-fill' : 'bi bi-exclamation-triangle-fill'" aria-hidden="true"></i>
                <div>
                  <strong>{{ speech.tts.google_credentials_ready ? '伺服器端憑證已就緒' : '伺服器端憑證尚未就緒' }}</strong>
                  <p>
                    {{ speech.tts.google_credentials_hint || '請於伺服器端設定 config/google_tts.env（參考 config/google_tts.env.example）或環境變數 NOVA_GOOGLE_TTS_CREDENTIALS。' }}
                  </p>
                </div>
              </div>

              <div class="setting-form-row">
                <div class="field-label-group">
                  <label for="tts-voice-zh-tw" class="field-main-label">中文語音設定 (cmn-TW)</label>
                  <span class="field-sub-hint">依目前額度狀態顯示模型階級與剩餘免費百分比；停用階級無法選用。</span>
                </div>
                <div class="field-control-area google-voice-control">
                  <select id="tts-voice-zh-tw" class="std-select" v-model="ttsDraft.ref_file">
                    <option
                      v-for="voice in googleZhVoiceOptions"
                      :key="voice.id"
                      :value="voice.id"
                      :disabled="Boolean(voice.blocked)"
                    >
                      {{ formatGoogleVoiceOptionLabel(voice) }}
                    </option>
                  </select>
                  <button
                    type="button"
                    id="btn-refresh-google-voices"
                    class="btn-secondary"
                    :disabled="refreshingGoogleVoices"
                    @click="handleRefreshGoogleVoices"
                  >
                    <i class="bi bi-arrow-clockwise" :class="{ spin: refreshingGoogleVoices }"></i> 重新載入聲線
                  </button>
                </div>
              </div>

              <div class="setting-form-row">
                <div class="field-label-group">
                  <label for="tts-voice-en-us" class="field-main-label">英文語音設定 (en-US)</label>
                  <span class="field-sub-hint">英文對話模式使用之 Google Cloud TTS 聲線</span>
                </div>
                <div class="field-control-area">
                  <select id="tts-voice-en-us" class="std-select" v-model="ttsDraft.voice_en_us">
                    <option
                      v-for="voice in googleEnVoiceOptions"
                      :key="voice.id"
                      :value="voice.id"
                      :disabled="Boolean(voice.blocked)"
                    >
                      {{ formatGoogleVoiceOptionLabel(voice) }}
                    </option>
                  </select>
                </div>
              </div>

              <div class="setting-form-row">
                <div class="field-label-group">
                  <label for="tts-google-speaking-rate" class="field-main-label">語速倍率 (speaking_rate)</label>
                  <span class="field-sub-hint">支援 0.25 ~ 4.0（預設 1.0 為標準語速）</span>
                </div>
                <div class="field-control-area">
                  <input
                    id="tts-google-speaking-rate"
                    type="number"
                    min="0.25"
                    max="4.0"
                    step="0.05"
                    class="std-input"
                    v-model.number="ttsDraft.speaking_rate"
                  />
                </div>
              </div>

              <p v-if="googleVoicesError" class="google-voices-error" role="alert">{{ googleVoicesError }}</p>
            </template>
          </section>

          <GoogleTtsQuotaCard
            v-if="ttsDraft.type === 'googletts' || speech.tts.type === 'googletts'"
            :quota="speech.tts.google_quota"
            :alert="googleQuotaAlert"
            :updating="updatingGoogleQuota"
            :error-message="googleQuotaError"
            @refresh="handleRefreshGoogleQuota"
            @update-quota="handleUpdateGoogleQuota"
          />
        </div>

        <!-- ── 分類 5：知識庫檢索與工作台 ── -->
        <div
          v-show="activeSettingsTab === 'knowledge'"
          class="settings-category-panel unified-role-panel knowledge-hub-panel"
          id="catPanel-knowledge"
          role="tabpanel"
          aria-labelledby="railTab-knowledge"
        >
          <div class="knowledge-subtabs" role="tablist" aria-label="知識庫分頁">
            <button
              v-for="(tab, index) in knowledgeSubTabs"
              :key="tab.id"
              :id="`knowledgeSubTab-${tab.id}`"
              type="button"
              role="tab"
              class="knowledge-subtab-btn"
              :class="{ active: activeKnowledgeSubTab === tab.id }"
              :aria-selected="activeKnowledgeSubTab === tab.id"
              :aria-controls="`knowledgeSubPanel-${tab.id}`"
              :tabindex="activeKnowledgeSubTab === tab.id ? 0 : -1"
              @click="selectKnowledgeSubTab(tab.id)"
              @keydown="handleKnowledgeSubTabKeydown($event, index)"
            >
              <i :class="tab.icon" aria-hidden="true"></i>
              <span>{{ tab.label }}</span>
            </button>
          </div>

          <div
            v-show="activeKnowledgeSubTab === 'retrieval'"
            id="knowledgeSubPanel-retrieval"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="knowledgeSubTab-retrieval"
          >
            <KnowledgeSettings
              ref="knowledgeSettingsRef"
              :avatar-id="runtime.avatar.avatar_id"
              :active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'retrieval'"
            />
          </div>

          <div
            v-if="knowledgeWorkbenchVisited"
            v-show="activeKnowledgeSubTab === 'workbench'"
            id="knowledgeSubPanel-workbench"
            class="knowledge-subpanel"
            role="tabpanel"
            aria-labelledby="knowledgeSubTab-workbench"
          >
            <KnowledgeWorkbench
              ref="knowledgeWorkbenchRef"
              :active="activeSettingsTab === 'knowledge' && activeKnowledgeSubTab === 'workbench'"
              @catalog-updated="refreshKnowledgeSettings"
              @notification="(msg, kind) => $emit('notification', msg, kind)"
            />
          </div>
        </div>

        <!-- ── 分類 6：系統偏好與自訂 ── -->
        <div
          v-show="activeSettingsTab === 'experience'"
          class="settings-category-panel"
          id="catPanel-experience"
          role="tabpanel"
          aria-labelledby="railTab-experience"
        >
          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-palette-fill"></i> 外觀主題與操作語系</div>
                <div class="card-subtitle-desc">自訂控制台視覺風格與介面繁簡語言。</div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">介面色彩主題</span>
                <span class="field-sub-hint">目前套用的主題會以紫色外框標示。</span>
              </div>
              <div class="field-control-area">
                <div class="grid-options-row theme-choice-grid" role="radiogroup" aria-label="介面色彩主題">
                  <button
                    v-for="theme in themeOptions"
                    :key="theme.id"
                    type="button"
                    class="option-card-btn theme-choice-card"
                    :class="{ selected: selectedThemeValue === theme.id }"
                    :aria-checked="selectedThemeValue === theme.id"
                    role="radio"
                    @click="selectTheme(theme.id)"
                  >
                    <span class="opt-title">{{ theme.icon }} {{ theme.label }}</span>
                    <span class="opt-detail">{{ theme.desc }}</span>
                  </button>
                </div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">介面語系 (Language)</span>
              </div>
              <div class="field-control-area">
                <select class="std-select" v-model="settings.uiLanguage" @change="onLanguageChange">
                  <option value="zh-TW">繁體中文 (台灣正體)</option>
                  <option value="en-US">English (US)</option>
                </select>
              </div>
            </div>
          </section>

          <section class="setting-card">
            <div class="card-title-row">
              <div>
                <div class="card-title-text"><i class="bi bi-speedometer"></i> 診斷監控與錄製配置</div>
                <div class="card-subtitle-desc">效能除錯輔助與本機影片封裝選項。</div>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">顯示即時除錯監控浮層</span>
                <span class="field-sub-hint">即時顯示 WebRTC 封包遺失率、FPS 與延遲統計</span>
              </div>
              <div class="field-control-area">
                <label class="std-switch">
                  <input type="checkbox" v-model="settings.showDebugPanel">
                  <span class="std-slider-track"></span>
                </label>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">訊息精確時間戳記</span>
                <span class="field-sub-hint">在每條對話氣泡旁標注發送與接收時間</span>
              </div>
              <div class="field-control-area">
                <label class="std-switch">
                  <input type="checkbox" v-model="settings.showTimestamp">
                  <span class="std-slider-track"></span>
                </label>
              </div>
            </div>

            <div class="setting-form-row">
              <div class="field-label-group">
                <span class="field-main-label">影片錄製封裝格式</span>
              </div>
              <div class="field-control-area">
                <select class="std-select" v-model="settings.recordFormat">
                  <option value="mp4">MP4 (H.264 · 廣泛相容)</option>
                  <option value="webm">WebM (VP8/VP9)</option>
                </select>
              </div>
            </div>
          </section>

          <div class="experience-weather-section">
            <WeatherSettings
              :active="activeSettingsTab === 'experience'"
            />
          </div>
        </div>

      </div>

      <!-- 滿板固定底部動作條 -->
      <footer class="settings-fixed-footer">
        <button type="button" class="btn-restore-gray" @click="confirmKind = 'reset'">
          <i class="bi bi-arrow-counterclockwise"></i> 還原所有預設
        </button>
        <div class="footer-right-actions">
          <span class="dirty-badge-text" id="dirtyIndicator" v-if="hasUnsavedChanges">
            <i class="bi bi-exclamation-circle-fill"></i> 有未儲存的變更
          </span>
          <button type="button" class="btn-apply-primary" @click="saveAndApplyFullSettings">
            <i class="bi bi-check-lg"></i> 儲存並套用設定
          </button>
        </div>
      </footer>
    </main>

    <!-- 確認對話方塊 -->
    <transition name="fade">
      <div v-if="confirmKind" class="confirm-dialog-overlay" @click="confirmKind = ''">
        <div class="confirm-dialog" @click.stop role="dialog" aria-modal="true">
          <div class="confirm-header">
            <i class="bi bi-exclamation-triangle"></i>
            <h4>{{ confirmDialogTitle }}</h4>
          </div>
          <div class="confirm-body">
            {{ confirmDialogMessage }}
          </div>
          <div class="confirm-footer">
            <button type="button" class="btn-secondary" @click="confirmKind = ''">{{ t('settings.cancel') }}</button>
            <button
              type="button"
              :class="['reset', 'delete-avatar', 'delete-background', 'purge-avatar'].includes(confirmKind) ? 'btn-danger' : 'btn-primary'"
              @click="confirmAction"
            >
              {{ t('settings.confirm') }}
            </button>
          </div>
        </div>
      </div>
    </transition>

  </div>
</template>

<script setup>
import { computed, nextTick, ref, watch, onMounted, onUnmounted } from 'vue'
import { useI18n } from '../composables/useI18n'
import { useRuntimeSettings } from '../composables/useRuntimeSettings'
import { avatarScenePreviewUrl } from '../scenePreview.js'
import KnowledgeSettings from './KnowledgeSettings.vue'
import KnowledgeWorkbench from './KnowledgeWorkbench.vue'
import WeatherSettings from './WeatherSettings.vue'
import PrerecordedAvatarPanel from './PrerecordedAvatarPanel.vue'
import SpeechPathField from './SpeechPathField.vue'
import GoogleTtsQuotaCard from './GoogleTtsQuotaCard.vue'
import { formatGoogleVoiceOptionLabel } from '../googleTtsQuota.js'
import {
  boardReopenPresentation,
  micStyle,
  placeStageBoard,
  previewScale,
  STAGE_CAPTION_RATIO
} from '../stageBoardLayout.js'
import { composerGeometry } from '../conversationAttachments.js'
import ConversationComposer from './ConversationComposer.vue'
import { placeStageCaption } from '../stageBoardLayout.js'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS, readMigratedStorage } from '../storageKeys.js'
import { speechPathPickerState } from '../remoteAccess.js'

const selectedPresentation = ref('musetalk')
const onPresentationLoaded = (value) => { selectedPresentation.value = value.mode }

const { t, setLocale } = useI18n()
const props = defineProps({
  isConnected: {
    type: Boolean,
    default: false
  },
  currentTheme: {
    type: String,
    default: 'obsidian'
  },
  initialTab: {
    type: String,
    default: 'ai'
  }
})

const emit = defineEmits([
  'settings-changed',
  'notification',
  'request-disconnect',
  'avatar-ready',
  'switch-theme',
  'close-settings'
])

const showSettings = ref(true)
const isFullBleed = ref(true)
const normalizeSettingsTab = (tabId) => {
  if (!tabId) return 'ai'
  return tabId === 'rag' ? 'knowledge' : tabId
}

const activeSettingsTab = ref(normalizeSettingsTab(props.initialTab))
const activeKnowledgeSubTab = ref('retrieval')
const knowledgeWorkbenchVisited = ref(false)
const knowledgeSubTabs = [
  { id: 'retrieval', label: '知識庫檢索', icon: 'bi bi-journal-text' },
  { id: 'workbench', label: '知識庫工作台', icon: 'bi bi-database-fill-gear' }
]
const knowledgeSettingsRef = ref(null)
const knowledgeWorkbenchRef = ref(null)
const settingsContentRef = ref(null)
const confirmKind = ref('')
const stagePreviewRef = ref(null)
const stagePreviewSize = ref({ width: 405, height: 720 })
const stagePreviewCaptionRef = ref(null)
const stagePreviewCaptionHeight = ref(120)
const stagePreviewComposerBox = ref(null)
let composerDragOffset = null
let stagePreviewObserver = null
const stageDirectEditTarget = ref('')
const EDITOR_HEIGHT_STORAGE_KEY = STORAGE_KEYS.editorHeights
const DEFAULT_EDITOR_HEIGHTS = Object.freeze({
  prompt: 176,
  activation: 96,
  speech: 96,
  board: 96
})

const loadEditorHeights = () => {
  try {
    const stored = JSON.parse(readMigratedStorage(
      localStorage,
      EDITOR_HEIGHT_STORAGE_KEY,
      LEGACY_STORAGE_KEYS.editorHeights
    ) || '{}')
    return Object.fromEntries(Object.entries(DEFAULT_EDITOR_HEIGHTS).map(([key, fallback]) => {
      const value = Number(stored[key])
      return [key, Number.isFinite(value) && value >= 72 && value <= 1600 ? Math.round(value) : fallback]
    }))
  } catch {
    return { ...DEFAULT_EDITOR_HEIGHTS }
  }
}

const editorHeights = ref(loadEditorHeights())

const persistEditorHeights = () => {
  localStorage.setItem(EDITOR_HEIGHT_STORAGE_KEY, JSON.stringify(editorHeights.value))
}

const rememberEditorHeight = (event) => {
  const editor = event.currentTarget
  const key = editor.dataset.editorKey
  const height = Math.round(parseFloat(getComputedStyle(editor).height))
  if (!key || !Number.isFinite(height) || height < 72) return
  editorHeights.value = { ...editorHeights.value, [key]: height }
  persistEditorHeights()
}

const stageBoardStyles = [
  { id: 'glass', icon: '🪟', label: '毛玻璃視窗', desc: '半透霧面高雅質感' },
  { id: 'slate', icon: '🎬', label: '場記板', desc: '實色底與高對比色條' },
  { id: 'cue', icon: '🏷️', label: '廣播字卡', desc: '獨立懸浮條目小卡' }
]

const themeOptions = [
  { id: 'obsidian', icon: '🌙', label: '深色模式', desc: '低眩光的控制台深色介面' },
  { id: 'bento', icon: '☀️', label: '淺色模式', desc: '明亮、高對比的設定介面' }
]

const boardPresets = [
  { id: 'tl', labelKey: 'settings.stage.posTl' },
  { id: 'tc', labelKey: 'settings.stage.posTc' },
  { id: 'tr', labelKey: 'settings.stage.posTr' },
  { id: 'ml', labelKey: 'settings.stage.posMl' },
  { id: 'mc', labelKey: 'settings.stage.posMc' },
  { id: 'mr', labelKey: 'settings.stage.posMr' },
  { id: 'bl', labelKey: 'settings.stage.posBl' },
  { id: 'bc', labelKey: 'settings.stage.posBc' },
  { id: 'br', labelKey: 'settings.stage.posBr' }
]

const ruleFields = [
  { key: 'activation', label: '看板啟用規則', description: '判斷本輪使用簡答或看板；理解語意，不只比對關鍵字。' },
  { key: 'speech', label: '口語回答規則', description: '控制數字人口語摘要與看板提示方式。' },
  { key: 'board', label: '看板內容規則', description: '控制條列項目、細節與追問指涉方式。' }
]

const {
  runtime,
  ollama,
  llamacpp,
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
  applyingAvatar,
  applyingStage,
  backgrounds,
  loadBackgrounds,
  uploadBackground,
  selectBackground,
  deleteBackground,
  restoreBackground,
  deleteCharacter,
  archivedCharacters,
  loadArchivedCharacters,
  restoreCharacter,
  permanentlyDeleteCharacter,
  applyMouthQuality,
  selectedOutputHeight,
  outputHeightOptions,
  outputDimensions,
  videoDirty,
  applyingVideo,
  videoError,
  applyVideoSettings,
  qualityDraft,
  qualityDirty,
  applyingQuality,
  qualityError,
  settingsError,
  modelsError,
  stageError,
  selectedEngine,
  selectedAvatarId,
  selectedLlm,
  selectedSystemPrompt,
  selectedRestrictionPrompt,
  selectedAssistantName,
  selectedOutputLocale,
  selectedEnforceOutputLocale,
  selectedForbiddenSelfNames,
  selectedResponseMaxChars,
  selectedBoardMaxItems,
  selectedReplyMode,
  selectedSemanticWaitSeconds,
  rulesDraft,
  rulesApplied,
  rulesLimits,
  rulesLoading,
  rulesSaving,
  rulesError,
  rulesNotice,
  rulesDirty,
  restoreDefaultRules,
  applyReplyRules,
  applyLlmBehavior,
  promptDirty,
  selectedStageCaptionMaxChars,
  selectedStageIdleResetSeconds,
  stageIdleResetError,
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
  selectedBoardPreview,
  isStageConfiguring,
  selectedBoardOpenX,
  selectedBoardOpenY,
  selectedMicX,
  selectedMicY,
  selectedMicPreset,
  selectedWelcomeText,
  selectedWelcomeSpeak,
  selectedRecommendedPrompts,
  stageWelcomeError,
  stageRecommendedPromptsError,
  addRecommendedPrompt,
  removeRecommendedPrompt,
  boardSizeError,
  selectBoardPreset,
  markBoardPositionCustom,
  selectMicPreset,
  markMicPositionCustom,
  responseLengthError,
  boardItemsError,
  stageCaptionLengthError,
  filteredCharacters,
  llmDirty,
  stageDirty,
  composerDraft,
  avatarDirty,
  loadRuntimeSettings,
  loadOllamaModels,
  applyLlmModel,
  applyStageSettings,
  selectProvider,
  applyAvatar,
  importCharacter,
  importing,
  importJob,
  importError,
  selectEngine,
  selectCharacter,
  vad,
  vadDraft,
  vadDirty,
  vadError,
  applyingVad,
  applyVadSettings,
  speech,
  sttDraft,
  ttsDraft,
  sttDirty,
  sttEngineOptions,
  sttModelOptions,
  ttsDirty,
  edgeVoiceOptions,
  edgeEnVoiceOptions,
  googleZhVoiceOptions,
  googleEnVoiceOptions,
  googleQuotaAlert,
  applyingStt,
  applyingTts,
  refreshingGoogleVoices,
  updatingGoogleQuota,
  speechError,
  googleQuotaError,
  googleVoicesError,
  loadSpeechSettings,
  applySttSettings,
  applyTtsSettings,
  loadGoogleTtsQuota,
  updateGoogleTtsQuota,
  refreshGoogleTtsVoices
} = useRuntimeSettings()

const handleRefreshGoogleVoices = async () => {
  try {
    await refreshGoogleTtsVoices()
    emit('notification', '已重新載入 Google Cloud TTS 聲線清單', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleRefreshGoogleQuota = async () => {
  try {
    const data = await loadGoogleTtsQuota({ sync: true })
    const syncState = data?.quota?.cloud_sync
    if (syncState?.status === 'error' && syncState.error) {
      emit('notification', `本機額度已更新；BigQuery 雲端帳單同步失敗：${syncState.error}`, 'error')
      return
    }
    emit(
      'notification',
      syncState?.status === 'synced'
        ? '已同步 Google Cloud BigQuery 帳單與額度狀態'
        : '已更新 Google Cloud TTS 額度狀態',
      'success'
    )
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleUpdateGoogleQuota = async (payload) => {
  try {
    await updateGoogleTtsQuota(payload)
    emit('notification', 'Google Cloud TTS 額度護欄設定已更新', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const pathPickerState = computed(() => speechPathPickerState({
  serverAvailable: speech.local_path_picker_available
}))
const customSttPathOverride = ref(false)
const useCustomSttPath = computed(() => (
  customSttPathOverride.value
  || (Boolean(sttDraft.model_size) && !sttModelOptions.value.includes(sttDraft.model_size))
))

watch(() => sttDraft.type, () => {
  customSttPathOverride.value = false
})

function toggleCustomSttPath() {
  if (useCustomSttPath.value) {
    customSttPathOverride.value = false
    if (sttModelOptions.value.length && !sttModelOptions.value.includes(sttDraft.model_size)) {
      sttDraft.model_size = sttModelOptions.value[0]
    }
    return
  }
  customSttPathOverride.value = true
}

async function chooseSpeechPath(target, kind) {
  try {
    const response = await fetch('/api/speech/path-picker', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind }) })
    const result = await response.json()
    if (!response.ok || result.code !== 0) throw new Error(result.msg || '選擇路徑失敗')
    if (!result.data?.path) return
    if (target === 'stt') sttDraft.model_size = result.data.path
  } catch (error) { speechError.value = error.message }
}

const activeLlmBackend = computed(() => {
  if (selectedProvider.value === 'llamacpp') return llamacpp
  if (selectedProvider.value === 'openai') return cloud
  return ollama
})

const currentBoardStyleLabel = computed(() => {
  const s = stageBoardStyles.find(item => item.id === selectedBoardStyle.value)
  return s ? s.label : '毛玻璃'
})

const settingsTabs = computed(() => [
  { id: 'ai', icon: 'bi bi-cpu-fill', label: 'AI 模型與規則' },
  { id: 'avatar', icon: 'bi bi-person-video3', label: '數位人與畫質' },
  { id: 'stage', icon: 'bi bi-badge-cc-fill', label: '舞台與看板排版' },
  { id: 'voice', icon: 'bi bi-soundwave', label: '語音活動與辨識' },
  { id: 'knowledge', icon: 'bi bi-database-fill-gear', label: '知識庫與工作台' },
  { id: 'experience', icon: 'bi bi-palette-fill', label: '系統偏好與自訂' }
])

const stagePreviewAvatar = computed(() => {
  const avatarId = selectedAvatarId.value || runtime.avatar.avatar_id
  return runtime.characters.find((character) => character.id === avatarId) || null
})

const stageScenePreviewUrl = computed(() => avatarScenePreviewUrl(
  stagePreviewAvatar.value,
  runtime.stage?.background_id
))

const stagePreviewAvatarName = computed(() => (
  stagePreviewAvatar.value?.label || stagePreviewAvatar.value?.name || stagePreviewAvatar.value?.id || '目前數位人'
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
const stagePreviewCaptionStyle = computed(() => placeStageCaption({
  stageW: stagePreviewSize.value.width, stageH: stagePreviewSize.value.height,
  x: selectedCaptionX.value, y: selectedCaptionY.value, width: selectedCaptionWidth.value,
  captionH: stagePreviewCaptionHeight.value,
  composer: composerDraft.composer_enabled ? stagePreviewComposerBox.value : null
}))

const measureStagePreview = () => {
  const stageNode = stagePreviewRef.value
  if (!stageNode?.clientWidth || !stageNode?.clientHeight) return
  stagePreviewSize.value = { width: stageNode.clientWidth, height: stageNode.clientHeight }
  const captions = stagePreviewCaptionRef.value
  if (captions) stagePreviewCaptionHeight.value = Math.max(captions.offsetHeight, captions.scrollHeight)
}

const observeStagePreview = () => {
  stagePreviewObserver?.disconnect()
  if (!window.ResizeObserver) return
  stagePreviewObserver = new ResizeObserver(measureStagePreview)
  if (stagePreviewRef.value) stagePreviewObserver.observe(stagePreviewRef.value)
  if (stagePreviewCaptionRef.value) stagePreviewObserver.observe(stagePreviewCaptionRef.value)
  measureStagePreview()
}

const composerFields = [
  { key:'composer_x', label:'輸入框水平位置', min:0, max:100, unit:'%' },
  { key:'composer_y', label:'輸入框垂直位置', min:0, max:100, unit:'%' },
  { key:'composer_width', label:'輸入框寬度', min:40, max:100, unit:'%' },
  { key:'composer_height', label:'輸入框高度', min:120, max:480, unit:'px' },
  { key:'composer_font_size', label:'輸入框字級', min:12, max:28, unit:'px' },
  { key:'composer_opacity', label:'輸入框背景不透明度', min:0, max:100, unit:'%' }
]
const clampPercent = (value) => Math.max(0, Math.min(100, Math.round(value)))

const startStageDirectEdit = (target, event) => {
  stageDirectEditTarget.value = target
  if (target === 'composer') {
    const bounds = event.currentTarget.getBoundingClientRect()
    composerDragOffset = { x: event.clientX - bounds.left, y: event.clientY - bounds.top }
  }
  event.currentTarget.setPointerCapture?.(event.pointerId)
}

const moveStageDirectEdit = (event) => {
  const target = stageDirectEditTarget.value
  const rect = stagePreviewRef.value?.getBoundingClientRect()
  if (!target || !rect?.width || !rect?.height) return

  const x = ((event.clientX - rect.left) / rect.width) * 100
  const y = ((event.clientY - rect.top) / rect.height) * 100
  if (target === 'composer') {
    const canvas = stagePreviewRef.value
    const scale = rect.width / (canvas.offsetWidth || rect.width)
    const box = composerGeometry(composerDraft, canvas.clientWidth, canvas.clientHeight)
    const left = (event.clientX - rect.left - composerDragOffset.x) / scale - canvas.clientLeft
    const top = (event.clientY - rect.top - composerDragOffset.y) / scale - canvas.clientTop
    composerDraft.composer_x = clampPercent((left - box.pad) / Math.max(1, canvas.clientWidth - box.width - box.pad * 2) * 100)
    composerDraft.composer_y = clampPercent((top - box.pad) / Math.max(1, canvas.clientHeight - box.height - box.pad * 2) * 100)
    return
  }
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
  composerDragOffset = null
  try {
    await applyStageSettings()
    emit('notification', '舞台位置已套用。', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const defaultSettings = {
  useStun: false,
  stunServer: 'stun:stun.miwifi.com:3478',
  customStunServer: '',
  autoRecord: false,
  recordFormat: 'mp4',
  showDebugPanel: false,
  showTimestamp: true,
  theme: 'obsidian',
  uiLanguage: 'zh-TW',
  videoSize: 100
}

const normalizeThemeValue = (theme) => (
  theme === 'bento' || theme === 'white' || theme === 'light' ? 'bento' : 'obsidian'
)

const settings = ref({ ...defaultSettings })
const selectedThemeValue = ref(normalizeThemeValue(props.currentTheme))

const selectSettingsTab = (tabId) => {
  const normalized = normalizeSettingsTab(tabId)
  if (normalized === 'knowledge' && activeKnowledgeSubTab.value === 'workbench') {
    knowledgeWorkbenchVisited.value = true
  }
  activeSettingsTab.value = normalized
  if (settingsContentRef.value) settingsContentRef.value.scrollTop = 0
}

const selectKnowledgeSubTab = (subTabId) => {
  if (subTabId === 'workbench') knowledgeWorkbenchVisited.value = true
  activeKnowledgeSubTab.value = subTabId
}

const handleKnowledgeSubTabKeydown = (event, currentIndex) => {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key]
  if (!step) return
  event.preventDefault()
  const next = knowledgeSubTabs[(currentIndex + step + knowledgeSubTabs.length) % knowledgeSubTabs.length].id
  selectKnowledgeSubTab(next)
  nextTick(() => document.getElementById(`knowledgeSubTab-${next}`)?.focus?.())
}

const refreshKnowledgeSettings = () => {
  knowledgeSettingsRef.value?.load?.()
}

const handleTabKeydown = (event, currentIndex) => {
  const lastIndex = settingsTabs.value.length - 1
  let nextIndex = currentIndex
  if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
    nextIndex = currentIndex === lastIndex ? 0 : currentIndex + 1
  } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
    nextIndex = currentIndex === 0 ? lastIndex : currentIndex - 1
  } else {
    return
  }
  event.preventDefault()
  selectSettingsTab(settingsTabs.value[nextIndex].id)
}

const formatOllamaOption = (model) => {
  const extras = [model.parameter_size, model.size_label].filter(Boolean)
  return extras.length ? `${model.name} · ${extras.join(' · ')}` : model.name
}

const handleRefreshLlmModels = async () => {
  try {
    await loadOllamaModels({
      preserveSelection: true,
      preset: selectedCloudPreset.value,
      baseUrl: selectedCloudBaseUrl.value
    })
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyLlm = async () => {
  try {
    await applyLlmModel()
    emit('notification', t('notifications.llmSettingsUpdated'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyReplyRules = async () => {
  try {
    await applyReplyRules()
    emit('notification', '回覆規則已儲存，從下一輪生效。', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyPromptAndRules = async () => {
  try {
    await applyLlmBehavior()
    emit('notification', 'Prompt 與回覆規則已儲存並套用。', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyVideoSettings = async () => {
  try {
    const result = await applyVideoSettings()
    emit('notification', t(result.requires_reconnect ? 'settings.videoOutput.savedReconnect' : 'settings.videoOutput.saved'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyMouthQuality = async () => {
  try {
    await applyMouthQuality()
    emit('notification', t('notifications.qualityApplied'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyStage = async () => {
  try {
    await applyStageSettings()
    emit('notification', t('notifications.stageSettingsUpdated'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplyAvatar = () => {
  if (props.isConnected) {
    confirmKind.value = 'avatar'
    return
  }
  applyAvatarChange()
}

const applyAvatarChange = async () => {
  try {
    if (props.isConnected) {
      emit('request-disconnect')
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    await applyAvatar()
    emit('avatar-ready')
    emit('notification', t('notifications.avatarSwitched'), 'success')
  } catch (error) {
    if (error.status === 409 && error.payload?.need_disconnect) {
      emit('request-disconnect')
      emit('notification', t('settings.avatar.needDisconnect'), 'warning')
      return
    }
    emit('notification', error.message, 'error')
  }
}

const handleApplyVad = async () => {
  try {
    vadDraft.type = 'silero'
    const data = await applyVadSettings()
    if (data.warmup_error) {
      emit('notification', data.warmup_error, 'warning')
      return
    }
    emit('notification', `${t('notifications.vadSwitched')}: Silero VAD`, 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleApplySpeech = (kind) => {
  if (props.isConnected) {
    confirmKind.value = kind
    return
  }
  applySpeechChange(kind)
}

const applySpeechChange = async (kind) => {
  try {
    if (props.isConnected) {
      emit('request-disconnect')
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    const apply = kind === 'stt' ? applySttSettings : applyTtsSettings
    try {
      await apply()
    } catch (error) {
      if (!error.payload?.need_disconnect) throw error
      await new Promise((resolve) => setTimeout(resolve, 750))
      await apply()
    }
    if (kind === 'stt') {
      emit('notification', t('settings.speech.sttApplied'), 'success')
    } else {
      emit('notification', t('settings.speech.ttsApplied'), 'success')
    }
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const selectTheme = (theme) => {
  selectedThemeValue.value = theme
  settings.value.theme = theme
  emit('switch-theme', theme)
}

const onLanguageChange = () => {
  setLocale(settings.value.uiLanguage)
}

const syncTheme = (theme) => {
  selectedThemeValue.value = normalizeThemeValue(theme)
  settings.value.theme = selectedThemeValue.value
}


const hasUnsavedChanges = computed(() => {
  return Boolean(
    llmDirty.value ||
    promptDirty.value ||
    rulesDirty.value ||
    stageDirty.value ||
    avatarDirty.value ||
    qualityDirty.value ||
    videoDirty.value ||
    vadDirty.value ||
    sttDirty.value ||
    ttsDirty.value
  )
})

const saveAndApplyFullSettings = async () => {
  try {
    const promises = []
    let videoSave = null
    if (promptDirty.value || rulesDirty.value) await applyLlmBehavior()
    if (llmDirty.value) await applyLlmModel()
    if (stageDirty.value) promises.push(applyStageSettings())
    if (qualityDirty.value) promises.push(applyMouthQuality())
    if (videoDirty.value) {
      videoSave = applyVideoSettings()
      promises.push(videoSave)
    }
    if (avatarDirty.value) promises.push(applyAvatarChange())
    if (vadDirty.value) promises.push(applyVadSettings())
    if (sttDirty.value) promises.push(applySpeechChange('stt'))
    if (ttsDirty.value) promises.push(applySpeechChange('tts'))

    persistLocalSettings()
    if (promises.length > 0) {
      await Promise.all(promises)
      if (videoSave) {
        const result = await videoSave
        emit('notification', t(result.requires_reconnect ? 'settings.videoOutput.savedReconnect' : 'settings.videoOutput.saved'), 'success')
      } else {
        emit('notification', '✅ 設定已成功套用至全系統！', 'success')
      }
    } else {
      emit('notification', t('notifications.settingsSaved'), 'success')
    }
    emit('close-settings')
  } catch (err) {
    emit('notification', err.message, 'error')
  }
}

const persistLocalSettings = () => {
  localStorage.setItem(STORAGE_KEYS.settings, JSON.stringify(settings.value))
  emit('settings-changed', settings.value)
}

const resetSettings = () => {
  settings.value = { ...defaultSettings }
  localStorage.removeItem(STORAGE_KEYS.settings)
  emit('settings-changed', settings.value)
  emit('notification', t('notifications.settingsReset'), 'success')
}

const importFile = ref(null)
const importAvatarId = ref('')
const importGreenScreen = ref(true)
const backgroundFileInput = ref(null)
const avatarToDelete = ref(null)
const archivedAvatarToDelete = ref(null)
const backgroundToDelete = ref(null)
const importFileInput = ref(null)
const importNamePlaceholder = computed(() => `${selectedEngine.value || 'avatar'}_custom`)
const canStartImport = computed(() => !!importFile.value && !importing.value && !applyingAvatar.value)

const onImportDragOver = () => {}
const onImportDrop = (event) => {
  const file = event.dataTransfer?.files?.[0]
  if (file) {
    importFile.value = file
    importError.value = ''
  }
}
const onImportFileChange = (event) => {
  const file = event.target.files?.[0]
  importFile.value = file || null
  importError.value = ''
}

const handleImportCharacter = async () => {
  if (!canStartImport.value) return
  try {
    if (props.isConnected) {
      emit('request-disconnect')
      await new Promise((resolve) => setTimeout(resolve, 250))
    }
    const result = await importCharacter({
      file: importFile.value,
      engine: selectedEngine.value,
      avatarId: importAvatarId.value.trim(),
      greenScreen: importGreenScreen.value
    })
    await loadRuntimeSettings()
    selectedEngine.value = result.engine
    selectedAvatarId.value = result.avatar_id
    importFile.value = null
    importAvatarId.value = ''
    if (importFileInput.value) importFileInput.value.value = ''
    emit('notification', t('notifications.avatarImported'), 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleUploadBackground = async () => {
  try {
    const file = backgroundFileInput.value?.files?.[0]
    const item = await uploadBackground(file)
    await selectBackground(item.id)
    if (backgroundFileInput.value) backgroundFileInput.value.value = ''
    emit('notification', '背景已上傳並套用', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const handleSelectBackground = async (id) => {
  try {
    await selectBackground(id)
    emit('notification', id ? '背景已切換' : '已顯示原始畫面', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const requestDeleteBackground = (background) => {
  backgroundToDelete.value = background
  confirmKind.value = 'delete-background'
}

const handleDeleteBackground = async () => {
  try {
    await deleteBackground(backgroundToDelete.value.id)
    emit('notification', '背景已移至本機回收區', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  } finally {
    backgroundToDelete.value = null
  }
}

const handleRestoreBackground = async (archiveName) => {
  try {
    await restoreBackground(archiveName)
    emit('notification', '背景已復原', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const requestDeleteAvatar = (character) => {
  avatarToDelete.value = character
  confirmKind.value = 'delete-avatar'
}

const handleDeleteAvatar = async () => {
  try {
    await deleteCharacter(avatarToDelete.value.id)
    emit('notification', '數字人已移至本機封存', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  } finally {
    avatarToDelete.value = null
  }
}

const handleRestoreAvatar = async (archiveName) => {
  try {
    await restoreCharacter(archiveName)
    emit('notification', '數字人已復原', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  }
}

const requestPermanentlyDeleteAvatar = (item) => {
  archivedAvatarToDelete.value = item
  confirmKind.value = 'purge-avatar'
}

const handlePermanentlyDeleteAvatar = async () => {
  try {
    await permanentlyDeleteCharacter(archivedAvatarToDelete.value.archive_name)
    emit('notification', '數字人已永久刪除', 'success')
  } catch (error) {
    emit('notification', error.message, 'error')
  } finally {
    archivedAvatarToDelete.value = null
  }
}

const confirmDialogTitle = computed(() => {
  if (confirmKind.value === 'delete-background') return '刪除背景'
  if (confirmKind.value === 'delete-avatar') return '刪除數字人'
  if (confirmKind.value === 'purge-avatar') return '永久刪除數字人'
  if (confirmKind.value === 'avatar') return t('settings.avatar.confirmTitle')
  if (confirmKind.value === 'stt' || confirmKind.value === 'tts') return t('settings.speech.confirmTitle')
  return t('settings.confirmTitle')
})

const confirmDialogMessage = computed(() => {
  if (confirmKind.value === 'delete-background') return `將 ${backgroundToDelete.value?.label || ''} 移至本機背景回收區？之後可以復原。`
  if (confirmKind.value === 'delete-avatar') return `將 ${avatarToDelete.value?.label || avatarToDelete.value?.id || ''} 從角色庫移出並封存於本機？`
  if (confirmKind.value === 'purge-avatar') return `永久刪除 ${archivedAvatarToDelete.value?.avatar_id || ''}？回收區中的原片和角色素材都會移除，且無法復原。`
  if (confirmKind.value === 'avatar') return t('settings.avatar.confirmMessage')
  if (confirmKind.value === 'stt' || confirmKind.value === 'tts') return t('settings.speech.confirmMessage')
  return t('settings.confirmMessage')
})

const confirmAction = () => {
  const kind = confirmKind.value
  confirmKind.value = ''
  if (kind === 'reset') resetSettings()
  else if (kind === 'delete-background') handleDeleteBackground()
  else if (kind === 'delete-avatar') handleDeleteAvatar()
  else if (kind === 'purge-avatar') handlePermanentlyDeleteAvatar()
  else if (kind === 'avatar') applyAvatarChange()
  else if (kind === 'stt' || kind === 'tts') applySpeechChange(kind)
}

const loadRuntimePanel = async () => {
  const [runtimeResult] = await Promise.allSettled([
    loadRuntimeSettings(),
    loadOllamaModels(),
    loadBackgrounds().catch((error) => console.error('Failed to load backgrounds:', error)),
    loadArchivedCharacters().catch((error) => console.error('Failed to load archived avatars:', error))
  ])
  if (runtimeResult.status === 'fulfilled') {
    vadDraft.type = 'silero'
    if (vad.type !== 'silero' || (vad.enabled && vad.asr_mode !== 'server')) {
      await applyVadSettings().catch((error) => {
        console.error('Failed to normalize VAD settings:', error)
      })
    }
  } else {
    console.error('Failed to load runtime settings:', runtimeResult.reason)
  }
}

onMounted(() => {
  observeStagePreview()
  loadRuntimePanel()
  const savedSettings = readMigratedStorage(
    localStorage,
    STORAGE_KEYS.settings,
    LEGACY_STORAGE_KEYS.settings
  )
  if (savedSettings) {
    try {
      settings.value = { ...defaultSettings, ...JSON.parse(savedSettings) }
    } catch (e) {
      console.error(e)
    }
  }
  selectedThemeValue.value = normalizeThemeValue(props.currentTheme)
})

onUnmounted(() => {
  stagePreviewObserver?.disconnect()
})

watch(activeSettingsTab, (tab) => {
  isStageConfiguring.value = (tab === 'stage')
  if (tab === 'voice' && (ttsDraft.type === 'googletts' || speech.tts.type === 'googletts')) {
    void loadGoogleTtsQuota({ sync: true }).catch(() => {})
  }
}, { immediate: true })

watch(settings, () => {
  emit('settings-changed', settings.value)
}, { deep: true })

watch(() => props.currentTheme, (t) => {
  if (t) selectedThemeValue.value = normalizeThemeValue(t)
})

const openSettings = (tab = 'ai') => {
  if (typeof tab === 'string') selectSettingsTab(tab)
  showSettings.value = true
}

const closeSettings = () => {
  emit('close-settings')
}

const toggleSettings = () => {
  showSettings.value = !showSettings.value
}

defineExpose({
  openSettings,
  closeSettings,
  toggleSettings,
  showSettings,
  isFullBleed,
  activeSettingsTab,
  selectSettingsTab,
  syncTheme
})
</script>

<style scoped>
.confirm-dialog-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.75);
  backdrop-filter: blur(8px);
  z-index: 9999;
  display: flex;
  align-items: center;
  justify-content: center;
}

.confirm-dialog {
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  padding: 24px;
  max-width: 440px;
  width: 90%;
  box-shadow: var(--shadow-lg);
}

.confirm-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  color: var(--warning);
  font-size: 18px;
}

.confirm-header h4 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--text-primary);
}

.confirm-body {
  font-size: 13.5px;
  color: var(--text-secondary);
  line-height: 1.5;
  margin-bottom: 20px;
}

.confirm-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.btn-secondary {
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-default);
  color: var(--text-primary);
  font-size: 13px;
}

.btn-danger {
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  background: var(--danger);
  color: #fff;
  border: none;
  font-size: 13px;
  font-weight: 600;
}

.stt-prewarm-progress {
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-subtle);
}

.google-credential-status {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  margin-bottom: 12px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  line-height: 1.45;
}

.google-credential-status.ready {
  background: rgba(34, 197, 94, 0.1);
  border: 1px solid rgba(34, 197, 94, 0.35);
  color: var(--success, #22c55e);
}

.google-credential-status.pending {
  background: var(--warning-surface, rgba(245, 158, 11, 0.14));
  border: 1px solid color-mix(in srgb, var(--warning, #f59e0b) 45%, transparent);
  color: var(--warning, #f59e0b);
}

.google-credential-status p {
  margin: 2px 0 0;
  color: var(--text-secondary);
}

.google-voice-control {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

.google-voice-control .std-select {
  flex: 1 1 240px;
}

.google-voices-error {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--danger, #f87171);
}

.runtime-state-banner {
  min-height: 44px;
  margin-bottom: 16px;
  padding: 10px 14px;
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--text-secondary);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
}

.runtime-state-banner.error {
  color: var(--warning);
  background: var(--warning-surface);
  border-color: color-mix(in srgb, var(--warning) 45%, transparent);
}

.btn-retry {
  margin-left: auto;
  flex-shrink: 0;
  padding: 6px 12px;
  color: var(--text-primary);
  background: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  font-weight: 600;
}

.empty-state-card {
  min-height: 150px;
  padding: 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  text-align: center;
  color: var(--text-tertiary);
  background: var(--bg-input);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-md);
}

.empty-state-card i { font-size: 30px; color: var(--brand-light); }
.empty-state-card strong { color: var(--text-primary); }

.progress-track {
  height: 4px;
  width: 100%;
  background: var(--bg-surface);
  border-radius: 2px;
  overflow: hidden;
  position: relative;
}

.progress-fill-indeterminate {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 40%;
  background: linear-gradient(90deg, var(--brand), var(--brand-light));
  border-radius: 2px;
  animation: indeterminate 1.5s infinite ease-in-out;
}

@keyframes indeterminate {
  0% { left: -40%; }
  50% { left: 40%; width: 50%; }
  100% { left: 100%; width: 20%; }
}

@media (prefers-reduced-motion: reduce) {
  .progress-fill-indeterminate {
    animation: none;
    left: 0;
    width: 100%;
  }
}
</style>

<style scoped>
.unified-role-panel { display: block; }
.knowledge-hub-panel { display: flex; flex-direction: column; gap: 16px; width: 100%; min-width: 0; }
.knowledge-subtabs {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  align-self: flex-start;
  padding: 4px;
  border-radius: 10px;
  background: var(--bg-sunken, rgba(255, 255, 255, 0.04));
  border: 1px solid var(--border-subtle);
}
.knowledge-subtab-btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease;
}
.knowledge-subtab-btn:hover {
  color: var(--text-primary);
  background: var(--bg-hover, rgba(255, 255, 255, 0.06));
}
.knowledge-subtab-btn.active {
  background: var(--brand-ink, var(--brand, #4f7cff));
  color: var(--on-brand, #ffffff);
}
.knowledge-subpanel {
  width: 100%;
  min-width: 0;
}
.experience-weather-section { grid-column: 1 / -1; }
.experience-weather-section :deep(.weather-layout) { margin-top: 0; }
.stage-layout-preview .standalone-stage-preview{width:100%;max-width:calc(min(82dvh,760px) * .5625);height:auto;min-height:0;aspect-ratio:9 / 16;margin-inline:auto;border:0;box-shadow:0 0 0 1px var(--border-subtle)}
.stage-preview-composer{z-index:6;cursor:grab;touch-action:none}
</style>
