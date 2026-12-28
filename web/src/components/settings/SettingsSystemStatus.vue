<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <section class="rail-status" aria-labelledby="railStatusTitle">
    <h2 id="railStatusTitle" class="rail-status-title">{{ t('系統狀態') }}</h2>
    <ul class="rail-status-list" aria-live="polite">
      <li v-for="row in systemStatus" :key="row.id" class="sys-row" :data-tone="row.tone" :title="`${row.name}${t('：')}${row.text}`">
        <i :class="[row.icon, { spin: row.tone === 'busy' && row.icon.includes('arrow-repeat') }]" aria-hidden="true"></i>
        <div><b>{{ row.name }}</b><span>{{ row.text }}</span></div>
      </li>
    </ul>
  </section>
</template>

<script setup>
// The status list under the settings rail. The rows come from the pure
// `systemStatusRows`; the connection and settings-load state arrive as props, the
// runtime and speech state from the shared runtime settings.
import { t } from '../../composables/useI18n.js'
import { computed } from 'vue'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { systemStatusRows } from '../../systemStatus.js'

const props = defineProps({
  connectionStatus: { type: String, default: 'disconnected' },
  sessionId: { type: Number, default: 0 },
  llmPartialGpu: { type: Boolean, default: false },
  loading: { type: Boolean, default: false },
  error: { type: [String, Object], default: '' },
  knowledge: { type: Object, default: () => ({ loading: true }) }
})

const { runtime, speech } = useRuntimeSettings()

const systemStatus = computed(() => systemStatusRows({
  connectionStatus: props.connectionStatus,
  sessionId: props.sessionId,
  llmPartialGpu: props.llmPartialGpu,
  loading: props.loading,
  error: props.error,
  runtime,
  stt: speech.stt,
  knowledge: props.knowledge
}))
</script>
