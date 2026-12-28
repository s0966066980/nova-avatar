<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<!-- 檔案選擇欄位：瀏覽器內建按鈕的文字跟著瀏覽器語言，這裡改用介面語言。 -->
<template>
  <span class="file-picker">
    <input ref="input" type="file" v-bind="$attrs" @change="name = $event.target.files?.[0]?.name || ''">
    <span class="btn-secondary" aria-hidden="true">{{ t('選擇檔案') }}</span>
    <span class="file-picker-name" aria-hidden="true">{{ name || t('未選擇檔案') }}</span>
  </span>
</template>

<script setup>
import { t } from '../composables/useI18n.js'
import { ref } from 'vue'

defineOptions({ inheritAttrs: false })
const input = ref(null), name = ref('')
function clear() { if (input.value) input.value.value = ''; name.value = '' }
defineExpose({ file: () => input.value?.files?.[0], clear })
</script>

<style scoped>
.file-picker { position: relative; display: inline-flex; align-items: center; gap: 10px; min-width: 0; max-width: 100%; font-size: 13px; }
.file-picker input { position: absolute; inset: 0; width: 100%; height: 100%; min-height: 0; margin: 0; padding: 0; opacity: 0; cursor: pointer; }
.file-picker input::file-selector-button { cursor: pointer; }
.file-picker input:focus-visible + span { outline: 2px solid var(--focus-ring); outline-offset: 3px; }
.file-picker input:disabled { cursor: not-allowed; }
.file-picker input:disabled ~ span { opacity: .45; }
.file-picker .btn-secondary { flex: none; }
.file-picker-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
