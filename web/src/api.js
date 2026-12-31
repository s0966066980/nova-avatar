// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import { t } from './composables/useI18n.js'

// POST JSON to the backend. It reports a refusal by status, by `code` or by both,
// so either one throws, with the backend's own message when it sent one.
export async function postJson(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok || payload.code) {
    throw new Error(t(payload.msg) || `HTTP ${response.status}`)
  }
  return payload
}
