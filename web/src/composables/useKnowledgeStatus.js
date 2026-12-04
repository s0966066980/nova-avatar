// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// The knowledge-base status shown in the settings system status list: fetched once
// from the server and updated whenever the knowledge workbench reports a newer one.
import { ref } from 'vue'

export function useKnowledgeStatus() {
  const knowledgeStatus = ref({ loading: true })

  const updateKnowledgeStatus = (nextStatus) => {
    if (nextStatus && typeof nextStatus === 'object') {
      knowledgeStatus.value = { ...nextStatus, loading: false }
    }
  }

  const loadKnowledgeStatus = async () => {
    try {
      const response = await fetch('/api/knowledge/status')
      const body = await response.json()
      if (response.ok && body?.code === 0 && body.data) {
        knowledgeStatus.value = { ...body.data, loading: false }
      } else {
        knowledgeStatus.value = { configured: true, ready: false, error: body?.msg || '', loading: false }
      }
    } catch {
      knowledgeStatus.value = { configured: true, ready: false, error: '無法讀取狀態', loading: false }
    }
  }

  return { knowledgeStatus, updateKnowledgeStatus, loadKnowledgeStatus }
}
