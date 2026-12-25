// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// The knowledge-base status shown in the settings system status list: fetched once
// from the server and updated whenever the knowledge workbench reports a newer one.
import { ref } from 'vue'
import { knowledgeApi } from '../knowledge/api.js'

export function useKnowledgeStatus() {
  const knowledgeStatus = ref({ loading: true })

  const updateKnowledgeStatus = (nextStatus) => {
    if (nextStatus && typeof nextStatus === 'object') {
      knowledgeStatus.value = { ...nextStatus, loading: false }
    }
  }

  const loadKnowledgeStatus = async () => {
    try {
      knowledgeStatus.value = { ...await knowledgeApi.getStatus(), loading: false }
    } catch (error) {
      knowledgeStatus.value = { configured: true, ready: false, error: error.message, loading: false }
    }
  }

  return { knowledgeStatus, updateKnowledgeStatus, loadKnowledgeStatus }
}
