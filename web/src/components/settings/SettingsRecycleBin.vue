<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0

Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/components/SettingsPanel.vue.
Modified by HongXian0903, 2026. See LICENSE and NOTICE.
-->
<template>
  <details v-if="rows.length" class="recycle-bin">
    <summary>{{ title }}（{{ rows.length }}）</summary>
    <div v-for="item in rows" :key="item.archive_name" class="recycle-row">
      <span>{{ item[labelKey] }}</span>
      <div v-if="purgeable" class="recycle-actions">
        <button type="button" class="btn-secondary btn-xs" @click="emit('restore', item)">復原</button>
        <button type="button" class="btn-danger btn-xs"
          :aria-label="`永久刪除 ${item[labelKey]}`"
          @click="emit('purge', item)">刪除</button>
      </div>
      <button v-else type="button" class="btn-secondary btn-xs"
        :disabled="busy" @click="emit('restore', item)">復原</button>
    </div>
  </details>
</template>

<script setup>
// One recycle bin list shared by the background and the avatar trash. Rows are the
// archived items as the server lists them; the parent maps `restore` and `purge`
// (which carry the row) onto its own actions.
defineProps({
  title: { type: String, required: true },
  rows: { type: Array, default: () => [] },
  labelKey: { type: String, default: 'label' },
  busy: { type: Boolean, default: false },
  purgeable: { type: Boolean, default: false }
})

const emit = defineEmits(['restore', 'purge'])
</script>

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

/* SettingsPanel's scoped button rules do not reach this component's own buttons.
   Same rules and order as there: .btn-xs comes first, so the later padding wins. */
.btn-xs { padding: 3px 8px; font-size: 11px; }

.btn-secondary {
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-default);
  color: var(--text-primary);
  font-size: 13px;
}

.btn-danger {
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  background: var(--danger);
  color: var(--on-danger);
  border: none;
  font-size: 13px;
  font-weight: 600;
}
</style>
