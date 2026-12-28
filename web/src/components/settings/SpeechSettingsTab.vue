<!-- Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
     Modified by HongXian0903, 2026. See LICENSE and NOTICE. -->
<template>
  <div
    v-show="active"
    class="settings-category-panel"
    id="catPanel-voice"
    role="tabpanel"
    aria-labelledby="railTab-voice"
  >
    <!-- 分頁 1：Silero VAD 免持收音 -->
    <section v-show="subTab === 'vad'" class="setting-card" style="grid-column: 1 / -1;">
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

    <!-- 分頁 2：STT 語音辨識 -->
    <section v-show="subTab === 'stt'" class="setting-card" style="grid-column: 1 / -1;">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-mic-fill"></i> STT 語音辨識與預設語系</div>
          <div class="card-subtitle-desc">配置語音轉文字模型、識別語系與新對話預設語言。</div>
        </div>
        <button
          type="button"
          class="btn-apply-primary"
          style="padding: 6px 14px; font-size: 12px;"
          :disabled="applyingStt"
          @click="handleApplySpeech('stt')"
        >
          <i class="bi bi-check2" :class="{ spin: applyingStt }"></i> 套用 STT
        </button>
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
          <label for="stt-language" class="field-main-label">語音辨識語言（中／英／日／韓設定）</label>
          <span class="field-sub-hint">設定 STT 對中、英、日、韓語音輸入的辨識模式</span>
        </div>
        <div class="field-control-area">
          <select id="stt-language" class="std-select" v-model="sttDraft.language">
            <option value="auto">自動偵測 (auto)</option>
            <option value="zh">繁體中文 (zh)</option>
            <option value="en">English (en)</option>
            <option value="ja">日本語 (ja)</option>
            <option value="ko">한국어 (ko)</option>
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
          {{ t('settings.speech.prewarmProgressHint') }}
        </p>
      </div>

      <!-- 新對話預設語系 -->
      <div class="setting-form-row">
        <div class="field-label-group">
          <label for="conversation-default-locale" class="field-main-label">新對話預設語系</label>
          <span class="field-sub-hint">新建立舞台或控制台對話時使用的預設語系</span>
        </div>
        <div class="field-control-area">
          <select
            id="conversation-default-locale"
            class="std-select"
            :value="defaultLocale"
            @change="handleDefaultLocaleChange($event.target.value)"
          >
            <option v-for="loc in localeOptions" :key="loc.code" :value="loc.code">
              {{ loc.label }}
            </option>
          </select>
        </div>
      </div>
    </section>

    <!-- 分頁 3：TTS 語音合成 -->
    <section v-show="subTab === 'tts'" class="setting-card" style="grid-column: 1 / -1;">
      <div class="card-title-row">
        <div>
          <div class="card-title-text"><i class="bi bi-volume-up-fill"></i> TTS 語音合成與多語聲線</div>
          <div class="card-subtitle-desc">選擇語音合成引擎、各語系預設聲線並試聽播音效果。</div>
        </div>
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

      <!-- TTS 引擎 -->
      <div class="setting-form-row">
        <div class="field-label-group">
          <span class="field-main-label">TTS 語音合成引擎</span>
          <span class="field-sub-hint">主引擎須支援中／英／日／韓四語系；單語系引擎請於下方覆寫區掛載。</span>
        </div>
        <div class="field-control-area">
          <select id="tts-engine" class="std-select" v-model="ttsDraft.type">
            <option value="edgetts">Edge-TTS (雲端免顯存 · 低延遲)</option>
            <option value="googletts">Google Cloud TTS (四語雲端)</option>
            <option value="melotts">MeloTTS (本機離線 · 四語 MIT)</option>
            <option value="magpietts">NVIDIA MagpieTTS 357M (本機超低延遲 · 四語)</option>
          </select>
        </div>
      </div>

      <!-- 神經語音環境就緒提示 -->
      <div
        v-if="selectedNeuralReadinessWarning"
        class="google-credential-status pending"
        role="status"
      >
        <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>
        <div>
          <strong>{{ selectedNeuralReadinessWarning.title }}</strong>
          <p>{{ selectedNeuralReadinessWarning.detail }}</p>
        </div>
      </div>

      <!-- Google Cloud TTS 伺服器端憑證狀態 -->
      <div
        v-if="ttsDraft.type === 'googletts'"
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

      <!-- 資料驅動四語預設聲線選單與試聽按鈕 -->
      <div
        v-for="row in ttsLocaleVoiceRows"
        :key="`${ttsDraft.type}-${row.code}`"
        class="setting-form-row"
      >
        <div class="field-label-group">
          <label :for="`tts-voice-${row.code.toLowerCase()}`" class="field-main-label">{{ row.label }}</label>
          <span class="field-sub-hint">{{ row.hint }}</span>
        </div>
        <div class="field-control-area google-voice-control">
          <select
            :id="`tts-voice-${row.code.toLowerCase()}`"
            class="std-select"
            v-model="ttsDraft[row.draftModelField]"
            @change="selectLocaleVoice(row.code, $event.target.value)"
          >
            <option v-for="voice in row.options" :key="voice.id" :value="voice.id">
              {{ voice.label || `${voice.name || voice.id}${voice.gender ? `（${voice.gender === 'female' ? '女聲' : '男聲'}）` : ''}` }}
            </option>
          </select>
          <button
            type="button"
            class="btn-secondary"
            :disabled="previewingLocale === row.code"
            @click="handlePreviewLocaleVoice(row.code)"
          >
            <i class="bi bi-volume-up" aria-hidden="true"></i> 試聽
          </button>
          <button
            v-if="row.isPrimaryRefresh"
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

      <!-- Google Cloud TTS / MeloTTS 語速設定 -->
      <template v-if="ttsDraft.type === 'googletts' || ttsDraft.type === 'melotts'">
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
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from '../../composables/useI18n'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import SpeechPathField from '../SpeechPathField.vue'
import { speechPathPickerState } from '../../remoteAccess.js'

const props = defineProps({
  active: { type: Boolean, default: false },
  isConnected: { type: Boolean, default: false },
  subTab: { type: String, default: 'vad' }
})

const emit = defineEmits(['notification', 'request-confirm'])

const { t } = useI18n()
const {
  vadDraft,
  applyingVad,
  applyVadSettings,
  speech,
  defaultLocale,
  localeOptions,
  previewingLocale,
  sttDraft,
  ttsDraft,
  sttDirty,
  sttEngineOptions,
  sttModelOptions,
  ttsDirty,
  ttsLocaleVoiceRows,
  applyingStt,
  applyingTts,
  refreshingGoogleVoices,
  googleVoicesError,
  applySttSettings,
  applyTtsSettings,
  saveDefaultLocale,
  selectLocaleVoice,
  previewLocaleVoice,
  refreshGoogleTtsVoices
} = useRuntimeSettings()

const selectedNeuralReadinessWarning = computed(() => {
  const engines = Array.isArray(speech.tts.engines) ? speech.tts.engines : []
  const byId = Object.fromEntries(engines.map((item) => [item.id, item]))
  const activeNeural = []
  if (ttsDraft.type === 'magpietts' && byId.magpietts?.available === false) {
    activeNeural.push(byId.magpietts)
  }
  for (const loc of Object.keys(ttsDraft.locale_overrides || {})) {
    if (ttsDraft.locale_overrides?.[loc]?.type === 'magpietts' && byId.magpietts?.available === false && !activeNeural.includes(byId.magpietts)) {
      activeNeural.push(byId.magpietts)
    }
  }
  if (!activeNeural.length) return null
  return {
    title: `${activeNeural.map((item) => item.label || item.id).join('、')} 環境尚未就緒`,
    detail: activeNeural[0].setup || activeNeural[0].message || '請先安裝 MagpieTTS 執行環境'
  }
})

const pathPickerState = computed(() => speechPathPickerState({
  hostname: typeof window !== 'undefined' ? window.location.hostname : '',
  serverAvailable: speech.local_path_picker_available
}))
const customSttPathOverride = ref(false)
const useCustomSttPath = computed(() => (
  customSttPathOverride.value ||
  (Boolean(sttDraft.model_size) && !sttModelOptions.value.includes(sttDraft.model_size))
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
    const response = await fetch('/api/speech/path-picker', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target, kind })
    })
    const payload = await response.json()
    if (!response.ok || payload.code !== 0) {
      throw new Error(payload.msg || '無法開啟檔案選擇器')
    }
    const picked = payload.data?.path
    if (!picked) return
    if (target === 'stt') {
      customSttPathOverride.value = true
      sttDraft.model_size = picked
    }
  } catch (error) {
    emit('notification', { type: 'error', title: '無法選擇路徑', message: error.message })
  }
}

const handleDefaultLocaleChange = async (locale) => {
  try {
    await saveDefaultLocale(locale)
    emit('notification', { type: 'success', title: '預設語系已更新', message: `新對話將預設使用 ${locale}` })
  } catch (error) {
    emit('notification', { type: 'error', title: '無法更新預設語系', message: error.message })
  }
}

const handlePreviewLocaleVoice = async (locale) => {
  try {
    await previewLocaleVoice(locale)
  } catch (error) {
    emit('notification', { type: 'error', title: '試聽失敗', message: error.message })
  }
}

const handleRefreshGoogleVoices = async () => {
  try {
    const res = await refreshGoogleTtsVoices()
    const total = (res?.zh_tw?.length || 0) + (res?.en_us?.length || 0) + (res?.ja_jp?.length || 0) + (res?.ko_kr?.length || 0)
    emit('notification', { type: 'success', title: 'Google 聲線已更新', message: `共載入 ${total} 組可用聲線` })
  } catch (error) {
    emit('notification', { type: 'error', title: '聲線重新載入失敗', message: error.message })
  }
}

const handleApplyVad = async () => {
  try {
    const data = await applyVadSettings()
    if (data?.pending) {
      emit('notification', {
        type: 'info',
        title: '收音設定已排程',
        message: data.msg || '設定已儲存，待控制台與舞台皆斷線後套用'
      })
    } else if (data.warmup_error) {
      emit('notification', { type: 'warning', title: 'VAD 設定已儲存，但預熱失敗', message: data.warmup_error })
    } else {
      emit('notification', { type: 'success', title: 'VAD 設定已套用', message: data.enabled ? '已切換為全雙工 Silero VAD 偵測' : '已關閉自動偵測' })
    }
  } catch (error) {
    emit('notification', { type: 'error', title: '無法套用 VAD 設定', message: error.message })
  }
}

const applySpeechChange = async (kind) => {
  try {
    if (kind === 'stt') {
      const data = await applySttSettings()
      if (data?.pending) {
        emit('notification', {
          type: 'info',
          title: '語音辨識變更已排程',
          message: data.msg || '設定已儲存，待控制台與舞台皆斷線後套用'
        })
        return
      }
      emit('notification', { type: 'success', title: '語音辨識已切換', message: `使用 ${sttDraft.type} (${sttDraft.model_size})` })
    } else {
      await applyTtsSettings()
      emit('notification', { type: 'success', title: '語音合成已切換', message: `使用 ${ttsDraft.type}` })
    }
  } catch (error) {
    emit('notification', { type: 'error', title: kind === 'stt' ? '無法套用 STT 設定' : '無法套用 TTS 設定', message: error.message })
  }
}

const handleApplySpeech = (kind) => {
  if (kind === 'stt') {
    applySpeechChange('stt')
    return
  }
  if (props.isConnected && ttsDirty.value) {
    emit('request-confirm', {
      kind,
      title: '套用 TTS 設定將先結束目前對話',
      message: '目前有 WebRTC 連線正在進行中。確定要套用並重建語音管線嗎？',
      onConfirm: () => applySpeechChange(kind)
    })
    return
  }
  applySpeechChange(kind)
}
</script>

<style scoped>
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
