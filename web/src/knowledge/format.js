// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from '../composables/useI18n.js'
// Pure display helpers of the knowledge workbench. No state, no DOM.

export function formatBytes(bytes) {
  const n = Number(bytes) || 0
  if (n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

export function formatScore(score) {
  if (typeof score !== 'number' || !Number.isFinite(score)) return ''
  return t('相似度 {0}（{1}%）', score.toFixed(3), (score * 100).toFixed(1))
}

export function isTextDocument(name = '') {
  const lower = String(name).toLowerCase()
  return lower.endsWith('.txt') || lower.endsWith('.md')
}

export function docIcon(name = '') {
  const lower = String(name).toLowerCase()
  if (lower.endsWith('.pdf')) return 'bi bi-file-earmark-pdf'
  if (lower.endsWith('.docx')) return 'bi bi-file-earmark-word'
  if (lower.endsWith('.md')) return 'bi bi-markdown'
  return 'bi bi-file-earmark-text'
}

export function docStatusLabel(st) {
  if (st === 'ready') return t('解析完成')
  if (st === 'empty') return t('無可抽取文字')
  if (st === 'failed') return t('解析失敗')
  return t('未知狀態')
}

export function docStatusClass(st) {
  if (st === 'ready') return 'is-ok'
  if (st === 'empty') return 'is-warn'
  if (st === 'failed') return 'is-danger'
  return ''
}

export function downloadPercent(model) {
  if (!model.total_bytes || model.total_bytes <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((model.downloaded_bytes / model.total_bytes) * 100)))
}
