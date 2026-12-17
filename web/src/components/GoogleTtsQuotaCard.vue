<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="setting-card google-quota-card" aria-labelledby="googleTtsQuotaTitle">
    <div class="card-title-row">
      <div>
        <div class="card-title-text" id="googleTtsQuotaTitle">
          <i class="bi bi-shield-check" aria-hidden="true"></i> Google Cloud TTS 雲端語音額度護欄
        </div>
        <div class="card-subtitle-desc">
          本機持久化追蹤每月免費字元用量（剩餘 ≤ 20% 警戒提醒，剩餘 ≤ 5% 自動鎖定該階級防超額計費）。
        </div>
      </div>
      <div class="google-quota-actions">
        <button
          type="button"
          id="btn-refresh-google-voices"
          class="btn-secondary"
          :disabled="refreshingVoices || updating"
          @click="$emit('refresh-voices')"
        >
          <i class="bi bi-music-note-list" :class="{ spin: refreshingVoices }" aria-hidden="true"></i> 重新載入聲線
        </button>
        <button
          type="button"
          id="btn-refresh-google-quota"
          class="btn-secondary"
          :disabled="updating"
          @click="$emit('refresh')"
        >
          <i class="bi bi-arrow-clockwise" :class="{ spin: updating }" aria-hidden="true"></i> 重新整理額度
        </button>
      </div>
    </div>

    <div
      class="google-credential-status"
      :class="credentials?.ready ? 'ready' : 'pending'"
      role="status"
    >
      <i :class="credentials?.ready ? 'bi bi-check-circle-fill' : 'bi bi-exclamation-triangle-fill'" aria-hidden="true"></i>
      <div>
        <strong>{{ credentials?.ready ? '伺服器端憑證已就緒' : '伺服器端憑證尚未就緒' }}</strong>
        <p>{{ googleCredentialsHint(credentials) }}</p>
      </div>
    </div>

    <div
      v-if="alert?.visible"
      class="google-quota-banner"
      :class="alert.severity === 'danger' ? 'danger' : 'warning'"
      role="status"
      aria-live="polite"
    >
      <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>
      <div class="google-quota-banner-body">
        <strong>{{ alert.headline }}</strong>
        <ul v-if="alert.details?.length">
          <li v-for="(line, idx) in alert.details" :key="idx">{{ line }}</li>
        </ul>
      </div>
    </div>

    <p v-if="errorMessage || voicesError" class="google-quota-error" role="alert">{{ errorMessage || voicesError }}</p>

    <div class="google-quota-meta">
      <span>帳務週期：<strong>{{ quota?.month || quota?.period || '—' }}</strong>（{{ quota?.timezone || 'America/Los_Angeles' }}）</span>
      <span>
        下次重置時間（本地）：<strong>{{ resetTimeLabel || '—' }}</strong>
        <template v-if="resetCountdownLabel">（{{ resetCountdownLabel }}）</template>
      </span>
    </div>

    <div class="setting-form-row google-overage-row">
      <div class="field-label-group">
        <label for="google-quota-allow-overage" class="field-main-label">允許超過免費額度（跨月自動關閉）</label>
        <span class="field-sub-hint">
          未開啟前，任一階級達 95% 上限即硬性停用；開啟後可能產生 GCP 帳單計費，系統會於每月 1 日 00:00 (US Pacific) 重置時自動關閉。
        </span>
      </div>
      <div class="field-control-area">
        <label class="google-toggle-label">
          <input
            id="google-quota-allow-overage"
            type="checkbox"
            :checked="Boolean(quota?.allow_overage)"
            :disabled="updating || !quota"
            @change="onToggleAllowOverage"
          >
          <span>{{ quota?.allow_overage ? '已開啟（可能產生 GCP 計費）' : '已關閉（僅限免費額度內）' }}</span>
        </label>
      </div>
    </div>

    <div v-if="tierRows.length" class="google-tier-list">
      <div
        v-for="tier in tierRows"
        :key="tier.tier"
        class="google-tier-item"
        :class="tierStatusClass(tier)"
      >
        <div class="google-tier-header">
          <div class="google-tier-title">
            <strong>{{ formatTierDisplayName(tier.tier) }}</strong>
            <span class="google-tier-key">{{ tier.tier }}</span>
            <span class="google-tier-badge" :class="tierStatusClass(tier)">{{ tierStatusText(tier) }}</span>
          </div>
          <button
            type="button"
            class="btn-secondary google-lock-btn"
            :disabled="updating"
            @click="onToggleTierLock(tier)"
          >
            <i :class="tier.manually_locked ? 'bi bi-unlock' : 'bi bi-lock'" aria-hidden="true"></i>
            {{ tier.manually_locked ? '解除手動鎖定' : '手動鎖定階級' }}
          </button>
        </div>

        <div
          class="progress-track google-quota-track"
          role="progressbar"
          :aria-label="`${formatTierDisplayName(tier.tier)} 免費額度使用進度`"
          :aria-valuenow="tierUsedPct(tier)"
          aria-valuemin="0"
          aria-valuemax="100"
        >
          <div
            class="google-quota-fill"
            :class="tierStatusClass(tier)"
            :style="{ width: `${tierUsedPct(tier)}%` }"
          ></div>
        </div>

        <div class="google-tier-stats">
          <span>本月已用：<strong>{{ formatCount(tier.used) }}</strong> 字元</span>
          <span>95% 硬停用上限：<strong>{{ formatCount(tier.hard_stop_limit) }}</strong></span>
          <span>每月免費額度：<strong>{{ formatCount(tier.free_limit) }}</strong></span>
          <span>剩餘：<strong>{{ formatRemainingPct(tier.remaining_pct) }}</strong></span>
        </div>
      </div>
    </div>

    <form v-if="tierRows.length" class="google-offset-form" @submit.prevent="submitUsedOffset">
      <div class="google-offset-header">
        <strong>人工向上校正已用字元</strong>
        <span>僅支援將已用字元往上調高以對齊 GCP 主控台累計用量，不提供歸零或下修。</span>
      </div>
      <div class="google-offset-controls">
        <select
          id="google-quota-offset-tier"
          v-model="selectedOffsetTier"
          class="std-select"
          :disabled="updating"
          aria-label="選擇要向上校正的階級"
        >
          <option v-for="tier in tierRows" :key="tier.tier" :value="tier.tier">
            {{ formatTierDisplayName(tier.tier) }}（目前 {{ formatCount(tier.used) }} 字元）
          </option>
        </select>
        <input
          id="google-quota-offset-value"
          v-model="offsetInput"
          type="number"
          class="std-input"
          :min="selectedTierCurrentUsed + 1"
          step="1"
          :disabled="updating"
          :placeholder="`須大於 ${selectedTierCurrentUsed}`"
          aria-label="校正後累計已用字元數"
        >
        <button
          id="btn-google-quota-offset"
          type="submit"
          class="btn-apply-primary"
          :disabled="updating"
        >
          向上校正已用字元
        </button>
      </div>
      <p v-if="offsetError" class="google-quota-error" role="alert">{{ offsetError }}</p>
    </form>
  </section>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import {
  GOOGLE_QUOTA_TIER_ORDER,
  formatRemainingPct,
  formatResetCountdown,
  formatResetTimeLocal,
  formatTierDisplayName,
  googleCredentialsHint,
  validateUpwardUsedOffset,
} from '../googleTtsQuota.js'

const props = defineProps({
  quota: { type: Object, default: null },
  credentials: { type: Object, default: null },
  alert: { type: Object, default: () => ({ visible: false, severity: 'none', details: [] }) },
  updating: { type: Boolean, default: false },
  refreshingVoices: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
  voicesError: { type: String, default: '' },
})

const emit = defineEmits(['refresh', 'refresh-voices', 'update-quota'])

const selectedOffsetTier = ref('standard')
const offsetInput = ref('')
const offsetError = ref('')

const tierRows = computed(() => {
  const tiers = props.quota?.tiers
  if (!tiers || typeof tiers !== 'object') return []
  return GOOGLE_QUOTA_TIER_ORDER
    .map((key) => tiers[key])
    .filter(Boolean)
})

const resetTimeLabel = computed(() => formatResetTimeLocal(props.quota?.next_reset_at))
const resetCountdownLabel = computed(() => formatResetCountdown(props.quota?.next_reset_at))

const selectedTierCurrentUsed = computed(() => {
  const row = props.quota?.tiers?.[selectedOffsetTier.value]
  return Number(row?.used || 0)
})

watch(tierRows, (rows) => {
  if (rows.length && !rows.some((row) => row.tier === selectedOffsetTier.value)) {
    selectedOffsetTier.value = rows[0].tier
  }
})

function formatCount(value) {
  const num = Number(value || 0)
  return Number.isFinite(num) ? num.toLocaleString() : '0'
}

function tierUsedPct(tier) {
  const freeLimit = Number(tier?.free_limit || 0)
  if (freeLimit <= 0) return Number(tier?.used || 0) > 0 ? 100 : 0
  return Math.max(0, Math.min(100, Math.round((Number(tier?.used || 0) / freeLimit) * 100)))
}

function tierStatusClass(tier) {
  if (tier?.blocked || tier?.manually_locked || (Number(tier?.free_limit || 0) > 0 && tier?.hard_stop_active)) {
    return 'danger'
  }
  if (tier?.warning_active && Number(tier?.free_limit || 0) > 0) {
    return 'warning'
  }
  return 'normal'
}

function tierStatusText(tier) {
  if (tier?.manually_locked) return '手動鎖定'
  if (Number(tier?.free_limit || 0) === 0) {
    return props.quota?.allow_overage ? '0 免費額度（超過模式可計費使用）' : '0 免費額度（已停用）'
  }
  if (tier?.blocked) return '已達 95% 硬停用'
  if (tier?.hard_stop_active && props.quota?.allow_overage) return '超過免費額度（計費中）'
  if (tier?.warning_active) return '警戒（剩餘 ≤ 20%）'
  return '正常'
}

function onToggleAllowOverage(event) {
  const checked = Boolean(event.target?.checked)
  emit('update-quota', { allow_overage: checked })
}

function onToggleTierLock(tier) {
  emit('update-quota', { tier: tier.tier, locked: !tier.manually_locked })
}

function submitUsedOffset() {
  offsetError.value = ''
  const check = validateUpwardUsedOffset(offsetInput.value, selectedTierCurrentUsed.value)
  if (!check.valid) {
    offsetError.value = check.error
    return
  }
  emit('update-quota', { tier: selectedOffsetTier.value, used_offset: check.value })
  offsetInput.value = ''
}
</script>

<style scoped>
.google-quota-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.google-quota-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.google-credential-status {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--text);
}

.google-credential-status.ready {
  background: var(--ok-surface);
  border: 1px solid var(--ok-border);
}

.google-credential-status.ready i {
  color: var(--ok);
}

.google-credential-status.pending {
  background: var(--warn-surface);
  border: 1px solid var(--warn-border);
}

.google-credential-status.pending i {
  color: var(--warn);
}

.google-credential-status p {
  margin: 2px 0 0;
  color: var(--text-2);
}

.google-quota-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  line-height: 1.5;
  color: var(--text);
}

.google-quota-banner.warning {
  background: var(--warn-surface);
  border: 1px solid var(--warn-border);
}

.google-quota-banner.warning > i {
  color: var(--warn);
}

.google-quota-banner.danger {
  background: var(--danger-surface);
  border: 1px solid var(--danger-border);
}

.google-quota-banner.danger > i {
  color: var(--danger);
}

.google-quota-banner-body ul {
  margin: 4px 0 0;
  padding-left: 18px;
  color: var(--text);
}

.google-quota-error {
  margin: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--danger);
}

.google-quota-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 12.5px;
  color: var(--text-2);
}

.google-toggle-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text);
  cursor: pointer;
}

.google-tier-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}

.google-tier-item {
  padding: 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-raised);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.google-tier-item.warning {
  border-color: var(--warn-border);
}

.google-tier-item.danger {
  border-color: var(--danger-border);
}

.google-tier-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.google-tier-title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 13px;
}

.google-tier-key {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-3);
}

.google-tier-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
}

.google-tier-badge.normal {
  background: var(--ok-surface);
  border: 1px solid var(--ok-border);
  color: var(--ok);
}

.google-tier-badge.warning {
  background: var(--warn-surface);
  border: 1px solid var(--warn-border);
  color: var(--warn);
}

.google-tier-badge.danger {
  background: var(--danger-surface);
  border: 1px solid var(--danger-border);
  color: var(--danger);
}

.google-lock-btn {
  padding: 4px 10px;
  font-size: 11.5px;
  white-space: nowrap;
}

.google-quota-track {
  height: 7px;
  background: var(--bg-surface);
  border-radius: 999px;
  overflow: hidden;
}

.google-quota-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.2s ease;
}

.google-quota-fill.normal {
  background: var(--brand);
}

.google-quota-fill.warning {
  background: var(--warn);
}

.google-quota-fill.danger {
  background: var(--danger);
}

.google-tier-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 14px;
  font-size: 12px;
  color: var(--text-2);
}

.google-offset-form {
  padding: 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-raised);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.google-offset-header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-2);
}

.google-offset-header strong {
  color: var(--text);
}

.google-offset-controls {
  display: grid;
  grid-template-columns: minmax(160px, 1.2fr) minmax(120px, 1fr) auto;
  gap: 8px;
  align-items: center;
}

@media (max-width: 720px) {
  .google-offset-controls {
    grid-template-columns: 1fr;
  }
}
</style>
