<!-- Copyright (c) 2026 HongXian0903; SPDX-License-Identifier: Apache-2.0 -->
<!-- MuseTalk 推論畫質：每份數位人設定檔各自的嘴型貼回效果。 -->
<template>
  <section class="setting-card">
    <div class="card-title-row">
      <div>
        <div class="card-title-text"><i class="bi bi-sliders" aria-hidden="true"></i> {{ t('MuseTalk 推論畫質') }}</div>
        <div class="card-subtitle-desc">{{ t('調整嘴型貼回效果，每位數位人各自設定，無需重製素材。') }}</div>
      </div>
    </div>
    <template v-if="profile">
      <div class="setting-form-row">
        <div class="field-label-group"><label for="quality-profile" class="field-main-label">{{ t('數位人設定檔') }}</label></div>
        <div class="field-control-area">
          <select id="quality-profile" v-model="selected" class="std-select">
            <option v-for="p in profiles" :key="p.id" :value="p.id">{{ p.name }}</option>
          </select>
        </div>
      </div>
      <div class="setting-form-row">
        <div class="field-label-group"><label for="quality-interpolation" class="field-main-label">{{ t('貼回插值演算法') }}</label></div>
        <div class="field-control-area">
          <select id="quality-interpolation" class="std-select" :value="quality.paste_interpolation" @change="update({ paste_interpolation: $event.target.value })">
            <option value="lanczos">Lanczos</option>
            <option value="cubic">Bicubic</option>
            <option value="linear">Bilinear</option>
          </select>
        </div>
      </div>
      <div class="setting-form-row">
        <div class="field-label-group"><label for="quality-sharpen" class="field-main-label">{{ t('嘴部銳化強度') }}</label></div>
        <div class="field-control-area">
          <div class="std-slider-combo">
            <input id="quality-sharpen" type="range" class="std-range" min="0" max="2" step="0.1"
              :value="quality.mouth_sharpen" @input="update({ mouth_sharpen: $event.target.valueAsNumber })">
            <span class="std-val-pill">{{ quality.mouth_sharpen.toFixed(1) }}</span>
          </div>
        </div>
      </div>
      <p v-if="profilesDirty" class="card-footnote" role="status">{{ t('數位人設定檔有未儲存的修改，請先到該頁儲存，再套用推論畫質。') }}</p>
      <button type="button" class="btn-apply-primary" :disabled="busy || profilesDirty || !(dirty || pendingApply)" @click="save">{{ busy ? t('處理中…') : t('儲存並套用') }}</button>
    </template>
    <p v-else class="card-footnote" role="status">{{ t('尚無使用 MuseTalk 的數位人設定檔。') }}</p>
  </section>
</template>

<script setup>
import { t } from '../../composables/useI18n.js'
import { computed, ref, watch } from 'vue'
import { useRoles } from '../../composables/useRoles.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'

// Saving here would make an unsaved draft on the profiles page conflict with the new revision.
const props = defineProps({ profilesDirty: Boolean })
const emit = defineEmits(['notification'])
const { roleLibrary, libraryRuntime, roleRequest, applyComposition } = useRoles()
const { runtime } = useRuntimeSettings()

const profiles = computed(() => (roleLibrary.value?.profiles || []).filter(p => p.engine === 'musetalk'))
const selected = ref(''), drafts = ref({}), busy = ref(false)
watch(profiles, list => {
  if (!list.some(p => p.id === selected.value)) selected.value = roleLibrary.value?.composition?.main.profile_id || list[0]?.id || ''
}, { immediate: true })
const profile = computed(() => profiles.value.find(p => p.id === selected.value) || profiles.value[0])
const quality = computed(() => drafts.value[profile.value.id] || profile.value.mouth_quality || {
  paste_interpolation: runtime.avatar_quality.paste_interpolation, mouth_sharpen: runtime.avatar_quality.mouth_sharpen
})
const update = change => { drafts.value = { ...drafts.value, [profile.value.id]: { ...quality.value, ...change } } }
const dirty = computed(() => Object.keys(drafts.value).length > 0)
const pendingApply = computed(() => !libraryRuntime.profiles_applied || roleLibrary.value?.revision !== libraryRuntime.active_revision)

async function save() {
  if (props.profilesDirty) return
  busy.value = true
  try {
    if (dirty.value) {
      const library = roleLibrary.value
      await roleRequest('', 'PUT', {
        profiles: library.profiles.map(p => drafts.value[p.id] ? { ...p, mouth_quality: drafts.value[p.id] } : p),
        expected_profiles_revision: library.profiles_revision
      })
      drafts.value = {}
    }
    if (!await applyComposition()) return
    emit('notification', libraryRuntime.pending ? t('設定已儲存，待控制台與舞台皆斷線後套用。') : t('推論畫質已儲存，下一場對話採用。'), 'success')
  } catch (error) { emit('notification', error.message, 'error') } finally { busy.value = false }
}
</script>

<style scoped src="./settingsButtons.css"></style>
