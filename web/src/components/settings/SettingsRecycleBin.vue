<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <details v-if="rows.length" class="recycle-bin">
    <summary>{{ t('{0}（{1}）', title, rows.length) }}</summary>
    <div v-for="item in rows" :key="item.archive_name" class="recycle-row">
      <span>{{ item[labelKey] }}</span>
      <div v-if="purgeable" class="recycle-actions">
        <button type="button" class="btn-secondary" @click="emit('restore', item)">{{ t('復原') }}</button>
        <button type="button" class="btn-danger"
          :aria-label="t('永久刪除 {0}', item[labelKey])"
          @click="emit('purge', item)">{{ t('刪除') }}</button>
      </div>
      <button v-else type="button" class="btn-secondary"
        :disabled="busy" @click="emit('restore', item)">{{ t('復原') }}</button>
    </div>
  </details>
</template>

<script setup>
// One recycle bin list shared by the background and the avatar trash. Rows are the
// archived items as the server lists them; the parent maps `restore` and `purge`
// (which carry the row) onto its own actions.
import { t } from '../../composables/useI18n.js'
defineProps({
  title: { type: String, required: true },
  rows: { type: Array, default: () => [] },
  labelKey: { type: String, default: 'label' },
  busy: { type: Boolean, default: false },
  purgeable: { type: Boolean, default: false }
})

const emit = defineEmits(['restore', 'purge'])
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>
.recycle-bin summary { cursor: pointer; font-size: 12px; }
.recycle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.recycle-actions { display: flex; align-items: center; gap: 6px; flex: none; }
</style>
