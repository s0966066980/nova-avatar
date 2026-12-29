<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="setting-card" aria-labelledby="pronunciation-title">
    <div class="card-title-row">
      <div>
        <h2 id="pronunciation-title" class="card-title-text"><i class="bi bi-volume-up" aria-hidden="true"></i> {{ t('發音替換') }}</h2>
        <p class="card-subtitle-desc">{{ t('把會唸錯的詞換成讀音正確的寫法，只影響中文聲音；字幕、看板與對話紀錄保留原文。儲存後從下一輪對話生效。') }}</p>
      </div>
    </div>

    <div class="setting-form-row">
      <div class="field-label-group">
        <label for="pronunciation-voice" class="field-main-label">{{ t('試聽聲音') }}</label>
      </div>
      <div class="field-control-area">
        <select id="pronunciation-voice" v-model="profileId" class="std-select">
          <option v-for="item in profiles" :key="item.id" :value="item.id">{{ item.name }}</option>
        </select>
      </div>
    </div>

    <p v-if="!pronunciationDraft.length" class="field-sub-hint">{{ t('尚未設定發音替換。') }}</p>
    <ul v-else class="pronunciation-list">
      <li v-for="(rule, index) in pronunciationDraft" :key="index">
        <input v-model="rule.source" type="text" class="std-input" :placeholder="t('原文')" :aria-label="t('第 {0} 筆原文', index + 1)">
        <i class="bi bi-arrow-right" aria-hidden="true"></i>
        <input v-model="rule.spoken" type="text" class="std-input" :placeholder="t('替代寫法')" :aria-label="t('第 {0} 筆替代寫法', index + 1)">
        <button type="button" class="btn-secondary" :disabled="!canPreview(rule.source)" @click="play(rule.source)">{{ t('聽原文') }}</button>
        <button type="button" class="btn-secondary" :disabled="!canPreview(rule.spoken)" @click="play(rule.spoken)">{{ t('聽替代') }}</button>
        <button type="button" class="btn-secondary" :aria-label="t('刪除第 {0} 筆發音替換', index + 1)" @click="pronunciationDraft.splice(index, 1)"><i class="bi bi-trash" aria-hidden="true"></i></button>
        <p v-if="isSingleHan(rule.source)" class="field-sub-hint">{{ t('單一中文字會影響所有含這個字的詞，建議改用完整詞語。') }}</p>
      </li>
    </ul>
    <button type="button" class="btn-secondary" @click="pronunciationDraft.push({ source: '', spoken: '' })"><i class="bi bi-plus-lg" aria-hidden="true"></i> {{ t('新增發音替換') }}</button>

    <p v-if="pronunciationError" class="pronunciation-error" role="alert">{{ pronunciationError }}</p>
    <p v-if="preview.busy" role="status">{{ t('合成試聽句中…') }}</p>
    <p v-if="preview.error" class="pronunciation-error" role="alert">{{ preview.error }}</p>
    <audio v-if="preview.audio" :src="preview.audio" controls autoplay></audio>
  </section>
</template>

<script setup>
// The page footer saves this card.
import { computed, ref } from 'vue'
import { t } from '../../composables/useI18n.js'
import { useRoles } from '../../composables/useRoles.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings.js'

const { pronunciationDraft, pronunciationError, previewProfileVoice } = useRuntimeSettings()
const { roleLibrary } = useRoles()

const profiles = computed(() => roleLibrary.value?.profiles || [])
const chosen = ref('')
// The main avatar's voice until another profile is chosen.
const profileId = computed({
  get: () => profiles.value.some(item => item.id === chosen.value) ? chosen.value : roleLibrary.value?.composition?.main?.profile_id || '',
  set: id => { chosen.value = id }
})
const voice = computed(() => profiles.value.find(item => item.id === profileId.value)?.tts)

const isSingleHan = text => /^\p{Script=Han}$/u.test(text.trim())
const preview = ref({})
const canPreview = text => Boolean(!preview.value.busy && voice.value?.ref_file && text.trim())
async function play(word) {
  preview.value = { busy: true }
  try {
    preview.value = { audio: await previewProfileVoice(voice.value, word) }
  } catch (error) {
    preview.value = { error: error.message }
  }
}
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>
.setting-card { grid-column: 1 / -1; }
.pronunciation-list { list-style: none; margin: 0 0 12px; padding: 0; display: grid; gap: 10px; }
.pronunciation-list li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.pronunciation-list .std-input { flex: 1 1 10.5rem; min-width: 0; width: auto; }
.pronunciation-list p { flex: 1 0 100%; margin: 0; }
.btn-secondary:disabled { opacity: .45; cursor: not-allowed; }
.pronunciation-error { color: var(--danger); font-size: 13px; margin: 10px 0 0; }
audio { display: block; margin-top: 10px; max-width: 100%; }
</style>
