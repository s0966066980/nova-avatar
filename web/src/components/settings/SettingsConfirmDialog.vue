<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <transition name="fade">
    <div v-if="open" class="confirm-dialog-overlay" @click="emit('cancel')">
      <section class="confirm-dialog" role="dialog" aria-modal="true" :aria-label="title" @click.stop>
        <h4><i class="bi bi-exclamation-triangle" aria-hidden="true"></i>{{ title }}</h4>
        <p>{{ message }}</p>
        <footer>
          <button type="button" class="btn-secondary" @click="emit('cancel')">{{ t('取消') }}</button>
          <button type="button" :class="danger ? 'btn-danger' : 'btn-primary'" @click="emit('confirm')">{{ t('確定') }}</button>
        </footer>
      </section>
    </div>
  </transition>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'

defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
  message: { type: String, default: '' },
  danger: { type: Boolean, default: false }
})

const emit = defineEmits(['confirm', 'cancel'])
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>
.confirm-dialog-overlay { position: fixed; inset: 0; z-index: 9999; display: grid; place-items: center; background: var(--scrim); backdrop-filter: blur(4px); }
.confirm-dialog { width: min(90%, 440px); padding: 24px; border: 1px solid var(--border-default); border-radius: var(--radius-lg); background: var(--bg-surface); box-shadow: var(--shadow-lg); }
h4 { display: flex; align-items: center; gap: 10px; margin: 0 0 12px; color: var(--text-primary); font-size: 16px; font-weight: 700; }
h4 i { color: var(--warning); font-size: 18px; }
p { margin: 0 0 20px; color: var(--text-secondary); font-size: 13.5px; line-height: 1.5; }
footer { display: flex; justify-content: flex-end; gap: 10px; }
</style>
