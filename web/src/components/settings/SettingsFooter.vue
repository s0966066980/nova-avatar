<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <!-- 滿板固定底部動作條 -->
  <footer v-show="!['roles', 'knowledge', 'greeting'].includes(activePage)" class="settings-fixed-footer">
    <button v-if="activeSettingsTab === 'experience'" type="button" class="btn-restore-gray" @click="emit('reset')">
      <i class="bi bi-arrow-counterclockwise"></i> {{ t('還原系統偏好預設') }}
    </button>
    <!-- Preferences apply and persist as they change. -->
    <div v-else class="footer-right-actions">
      <span class="dirty-badge-text" id="dirtyIndicator" v-if="hasUnsavedChanges">
        <i class="bi bi-exclamation-circle-fill"></i> {{ t('有未儲存的變更') }}
      </span>
      <button type="button" class="btn-apply-primary" :disabled="saving || invalid" @click="emit('save')">
        <i class="bi bi-check-lg"></i> {{ t('儲存並套用本頁設定') }}
      </button>
    </div>
  </footer>
</template>

<script setup>
// Presentation only: the panel decides what saving and resetting do.
import { t } from '../../composables/useI18n.js'
defineProps({
  activePage: { type: String, default: '' },
  activeSettingsTab: { type: String, default: '' },
  hasUnsavedChanges: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  invalid: { type: Boolean, default: false }
})
const emit = defineEmits(['reset', 'save'])
</script>
