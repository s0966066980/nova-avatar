<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="setting-card" aria-labelledby="stage-ask-title">
    <div class="card-title-row">
      <div>
        <h2 id="stage-ask-title" class="card-title-text"><i class="bi bi-grid-fill" aria-hidden="true"></i> {{ t('點圖提問') }}</h2>
        <p class="card-subtitle-desc">{{ t('舞台麥克風兩旁的四張圖，訪客點一下就問出設定好的問句。可存多個版本，選取的版本會用在舞台上。') }}</p>
      </div>
    </div>

    <div class="ask-versions" role="radiogroup" :aria-label="t('使用中的版本')">
      <button v-for="(set, index) in askDraft.sets" :key="index" type="button" role="radio" class="option-card-btn"
        :class="{ selected: askDraft.active === index }" :aria-checked="askDraft.active === index" @click="choose(index)">
        {{ set.name || t('未命名') }}
      </button>
      <button type="button" class="btn-secondary" :disabled="askDraft.sets.length >= MAX_SETS" @click="add"><i class="bi bi-plus-lg" aria-hidden="true"></i> {{ t('新增版本') }}</button>
    </div>

    <template v-if="current">
      <div class="ask-name">
        <label for="stage-ask-name" class="field-main-label">{{ t('版本名稱') }}</label>
        <input id="stage-ask-name" v-model="current.name" class="std-input" maxlength="30">
        <button type="button" class="btn-secondary" :disabled="askDraft.sets.length < 2" @click="remove"><i class="bi bi-trash" aria-hidden="true"></i> {{ t('刪除版本') }}</button>
      </div>

      <ol class="ask-slots">
        <li v-for="(item, index) in current.items" :key="index">
          <button type="button" class="ask-slot-picture" :style="{ background: item.color }" :aria-expanded="picking === index"
            :aria-label="t('更換{0}的圖示與顏色', t(SLOTS[index]))" @click="picking = picking === index ? -1 : index"><i :class="`bi bi-${item.icon}`" aria-hidden="true"></i></button>
          <div class="ask-slot-question">
            <label :for="`stage-ask-question-${index}`" class="field-sub-hint">{{ t(SLOTS[index]) }}</label>
            <input :id="`stage-ask-question-${index}`" v-model="item.question" class="std-input" maxlength="60">
          </div>
          <div v-if="picking === index" class="ask-picker">
            <div class="ask-colors" role="group" :aria-label="t('顏色')">
              <button v-for="color in ASK_COLORS" :key="color" type="button" :style="{ background: color }"
                :aria-label="t('顏色 {0}', color)" :aria-pressed="item.color === color" @click="item.color = color"></button>
            </div>
            <div class="ask-icons" role="group" :aria-label="t('圖示')">
              <button v-for="icon in ASK_ICONS" :key="icon" type="button" :aria-label="icon" :title="icon"
                :aria-pressed="item.icon === icon" @click="item.icon = icon"><i :class="`bi bi-${icon}`" aria-hidden="true"></i></button>
            </div>
          </div>
        </li>
      </ol>
    </template>
    <p v-if="askError" class="ask-error" role="alert">{{ askError }}</p>
  </section>
</template>

<script setup>
// The page footer saves this card.
import { computed, ref } from 'vue'
import { t } from '../../composables/useI18n.js'
import { useRuntimeSettings } from '../../composables/useRuntimeSettings'
import { ASK_COLORS, ASK_ICONS } from '../../stage/stageAsk.js'

const MAX_SETS = 12
const SLOTS = ['左上', '左下', '右上', '右下']
const { askDraft, askError } = useRuntimeSettings()
const picking = ref(-1)
const current = computed(() => askDraft.sets[askDraft.active])

function choose(index) {
  askDraft.active = index
  picking.value = -1
}
function add() {
  const copy = JSON.parse(JSON.stringify(current.value))
  copy.name = t('{0} 複本', copy.name).slice(0, 30)
  askDraft.sets.push(copy)
  choose(askDraft.sets.length - 1)
}
function remove() {
  askDraft.sets.splice(askDraft.active, 1)
  choose(Math.min(askDraft.active, askDraft.sets.length - 1))
}
</script>

<style scoped src="./settingsButtons.css"></style>
<style scoped>
.ask-versions, .ask-name { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.ask-versions .option-card-btn { width: auto; padding: 8px 14px; }
.ask-name { margin-top: 14px; }
.ask-name .std-input { flex: 1 1 10rem; width: auto; min-width: 0; }
.btn-secondary:disabled { opacity: .45; cursor: not-allowed; }
.ask-slots { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 12px; }
.ask-slots li { display: grid; grid-template-columns: 56px minmax(0, 1fr); gap: 6px 12px; align-items: center; }
.ask-slot-picture { width: 56px; height: 56px; border: 0; border-radius: 15px; color: #fff; font-size: 28px; line-height: 1; display: grid; place-items: center; overflow: hidden; }
.ask-slot-picture .bi-restroom { font-size: .8em; }
.ask-slot-question { display: grid; gap: 4px; }
.ask-picker { grid-column: 1 / -1; display: grid; gap: 10px; padding: 12px; border: 1px solid var(--border-default); border-radius: var(--radius-sm); }
.ask-colors { display: flex; gap: 8px; }
.ask-colors button { width: 32px; height: 32px; border: 0; border-radius: 50%; }
.ask-icons { display: grid; grid-template-columns: repeat(auto-fill, 40px); gap: 6px; }
.ask-icons button { height: 40px; border: 1px solid transparent; border-radius: var(--radius-sm); background: var(--bg-surface-elevated); color: var(--text-primary); font-size: 19px; display: grid; place-items: center; overflow: hidden; }
.ask-icons .bi-restroom { font-size: .8em; }
.ask-picker [aria-pressed=true] { outline: 3px solid var(--brand); outline-offset: 1px; }
.ask-error { color: var(--danger); font-size: 13px; margin: 10px 0 0; }
</style>
