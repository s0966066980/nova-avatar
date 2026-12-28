// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from './composables/useI18n.js'
// Rows for the settings center's "系統狀態" list. Each row carries an icon,
// a name and a sentence, so the state never depends on colour alone.
// Tones: ok, warn, danger, busy (in progress) and idle (nothing running).
const STT_LABELS = { whisper: 'Whisper' }

function consoleRow(connectionStatus, sessionId) {
  const name = t('控制台連線')
  if (connectionStatus === 'connected') {
    return { tone: 'ok', icon: 'bi bi-broadcast', name, text: t('WebRTC 已連線{0}', sessionId > 0 ? ` · #${sessionId}` : '') }
  }
  if (['connecting', 'reconnecting'].includes(connectionStatus)) return { tone: 'busy', icon: 'bi bi-arrow-repeat', name, text: t('連線中…') }
  return { tone: 'idle', icon: 'bi bi-broadcast', name, text: t('尚未連線') }
}

function backendRow({ loading, error, runtime }) {
  const name = t('後端服務')
  if (error) return { tone: 'danger', icon: 'bi bi-x-octagon', name, text: t('無法讀取目前設定') }
  if (loading) return { tone: 'busy', icon: 'bi bi-arrow-repeat', name, text: t('正在讀取設定…') }
  if (!runtime?.model_ready) return { tone: 'busy', icon: 'bi bi-hourglass-split', name, text: t('數位人模型載入中') }
  return { tone: 'ok', icon: 'bi bi-check-circle', name, text: t('模型已就緒') }
}

function llmRow(llmPartialGpu, runtime) {
  const name = t('本機 LLM')
  const model = runtime?.llm?.model || ''
  if (llmPartialGpu) {
    return { tone: 'warn', icon: 'bi bi-exclamation-triangle', name, text: t('未全部載入 GPU，回覆會變慢') }
  }
  return model
    ? { tone: 'ok', icon: 'bi bi-cpu', name, text: model }
    : { tone: 'idle', icon: 'bi bi-cpu', name, text: t('尚未選擇模型') }
}

function sttRow(stt) {
  const engine = (stt?.engines || []).find(item => item.id === stt?.type)
  const label = t(engine?.label) || STT_LABELS[stt?.type] || stt?.type || t('未設定')
  return { tone: 'ok', icon: 'bi bi-mic', name: t('語音辨識'), text: [label, stt?.model_size].filter(Boolean).join(' · ') }
}

function stageRow(runtime) {
  const count = Number(runtime?.session_count) || 0
  return count > 0
    ? { tone: 'ok', icon: 'bi bi-display', name: t('舞台場次'), text: t('{0} 個場次連線中', count) }
    : { tone: 'idle', icon: 'bi bi-display', name: t('舞台場次'), text: t('目前沒有場次') }
}

function knowledgeRow(knowledge) {
  const name = t('知識庫檢索')
  if (!knowledge) {
    return { tone: 'idle', icon: 'bi bi-database', name, text: t('尚未檢查本機檢索') }
  }
  if (knowledge.loading) {
    return { tone: 'busy', icon: 'bi bi-arrow-repeat', name, text: t('檢查 Haystack + Qdrant…') }
  }
  if (knowledge.configured === false) {
    return { tone: 'idle', icon: 'bi bi-database', name, text: t('尚未啟用本機知識庫') }
  }
  if (knowledge.ready) {
    const engine = knowledge.engine || 'Haystack + Qdrant'
    const text = [engine, knowledge.embedding_model].filter(Boolean).join(' · ')
    return { tone: 'ok', icon: 'bi bi-database-check', name, text }
  }
  const detail = knowledge.embedding_model ? t('嵌入服務未啟動（{0}）', knowledge.embedding_model) : t('嵌入服務未啟動')
  return { tone: 'warn', icon: 'bi bi-database-exclamation', name, text: detail }
}

export function systemStatusRows({ connectionStatus, sessionId, llmPartialGpu, loading, error, runtime, stt, knowledge }) {
  const rows = [
    { id: 'console', ...consoleRow(connectionStatus, sessionId) },
    { id: 'stage', ...stageRow(runtime) },
    { id: 'backend', ...backendRow({ loading, error, runtime }) },
    { id: 'llm', ...llmRow(llmPartialGpu, runtime) },
    { id: 'stt', ...sttRow(stt) },
    { id: 'knowledge', ...knowledgeRow(knowledge) }
  ]
  const pending = runtime?.pending_settings?.items || []
  if (pending.length) {
    rows.push({ id: 'pending', tone: 'warn', icon: 'bi bi-clock-history', name: t('待套用設定'), text: t('{0} 項，斷線後更新', pending.length) })
  }
  return rows
}

// /health is public: it only says whether the local LLM runs fully on the GPU.
// Layer counts and VRAM holders stay in the backend log.
export function readBackendHealth(data) {
  return {
    ready: Boolean(data?.ready),
    modelReady: Boolean(data?.model_ready),
    llmPartialGpu: data?.llm_full_gpu === false
  }
}
