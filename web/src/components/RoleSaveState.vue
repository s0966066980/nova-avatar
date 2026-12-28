<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<!-- Save state of one composition scope: saving, failed, unsaved, or the saved version. -->
<template>
  <span v-if="state.text" class="rc-save-state" :class="state.cls" role="status"><i :class="state.icon" aria-hidden="true"></i>{{ state.text }}</span>
</template>

<script setup>
import { t } from '../composables/useI18n.js'
import { computed } from 'vue'
import { isDirty } from '../roles/roleComposition.js'

const props = defineProps({ scope: { type: Object, required: true } })
const state = computed(() => {
  const s = props.scope
  if (s.status === 'saving') return { cls: 'busy', icon: 'bi bi-arrow-repeat spin', text: t('儲存中…') }
  if (s.status === 'error') return { cls: 'err', icon: 'bi bi-exclamation-octagon', text: t('儲存失敗，草稿仍保留') }
  if (isDirty(s)) return { cls: 'dirty', icon: 'bi bi-exclamation-triangle', text: t('有未儲存的變更') }
  return { cls: '', icon: 'bi bi-check-circle', text: s.base.revision ? t('已儲存 · {0}', s.savedAt || t('第 {0} 版', s.base.revision)) : '' }
})
</script>
