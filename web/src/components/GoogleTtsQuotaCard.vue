<!--
Copyright (c) 2026 HongXian0903
SPDX-License-Identifier: Apache-2.0
-->
<template>
  <section class="setting-card full-span google-quota-card" aria-labelledby="googleTtsQuotaTitle">
    <div class="card-title-row">
      <div>
        <div class="card-title-text" id="googleTtsQuotaTitle">
          <i class="bi bi-shield-check"></i> Google Cloud TTS 雲端語音額度護欄
        </div>
        <div class="card-subtitle-desc">
          結合本機即時預扣（每輪發話立即更新）與 Google Cloud Billing (BigQuery) 帳單向上對齊（剩餘 ≤ 20% 警戒提醒，剩餘 ≤ 5% 自動鎖定該階級防超額計費）。
        </div>
      </div>
      <button
        type="button"
        id="btn-refresh-google-quota"
        class="btn-secondary"
        :disabled="updating"
        @click="$emit('refresh')"
      >
        <i class="bi bi-arrow-clockwise" :class="{ spin: updating }"></i> 重新整理額度
      </button>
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

    <p v-if="errorMessage" class="google-quota-error" role="alert">{{ errorMessage }}</p>

    <div class="google-quota-meta">
      <span>帳務週期：<strong>{{ quota?.period || '—' }}</strong>（{{ quota?.timezone || 'America/Los_Angeles' }}）</span>
      <span>下次重置時間（本地）：<strong>{{ resetTimeLabel || '—' }}</strong></span>
    </div>

    <div class="google-cloud-sync-strip" :class="cloudSyncClass" role="status">
      <div class="google-cloud-sync-head">
        <i :class="cloudSyncIcon" aria-hidden="true"></i>
        <strong>{{ cloudSyncLabel }}</strong>
        <span v-if="cloudSync?.last_synced_at" class="google-cloud-sync-time">
          （最後同步：{{ formatSyncTimeLocal(cloudSync.last_synced_at) }}）
        </span>
      </div>
      <p class="google-cloud-sync-desc">
        <template v-if="cloudSync?.status === 'synced'">
          已向上對齊 BigQuery 帳單匯出表 <code>{{ cloudSync.table }}</code>（GCP 出帳約有數小時至 24 小時延遲，期間由本機即時預扣累計並於雲端出帳後自動向上對齊）。
        </template>
        <template v-else-if="cloudSync?.status === 'error'">
          {{ cloudSync.error || '無法查詢 BigQuery 帳單匯出資料表' }}；目前以本機即時預扣累計進行護欄阻擋。
        </template>
        <template v-else>
          尚未設定 <code>NOVA_GOOGLE_TTS_BILLING_TABLE</code>（於 <code>config/google_tts.env</code> 指定 BigQuery Billing Export 資料表後即可自動與 GCP 帳單向上對齊）。
        </template>
      </p>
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
            <i :class="tier.manually_locked ? 'bi bi-unlock' : 'bi bi-lock'"></i>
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
          <span>本月已用（即時預扣／雲端對齊）：<strong>{{ formatCount(tier.used) }}</strong> 字元</span>
          <span v-if="cloudSync?.status === 'synced'">BigQuery 雲端已出帳：<strong>{{ formatCount(tier.cloud_used) }}</strong> 字元</span>
          <span>95% 硬停用上限：<strong>{{ formatCount(tier.hard_stop_limit) }}</strong></span>
          <span>每月免費額度：<strong>{{ formatCount(tier.free_limit) }}</strong></span>
          <span>剩餘：<strong>{{ formatRemainingPct(tier.remaining_pct) }}</strong></span>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import {
  GOOGLE_QUOTA_TIER_ORDER,
  formatRemainingPct,
  formatResetTimeLocal,
  formatTierDisplayName,
} from '../googleTtsQuota.js'

const props = defineProps({
  quota: { type: Object, default: null },
  alert: { type: Object, default: () => ({ visible: false, severity: 'none', details: [] }) },
  updating: { type: Boolean, default: false },
  errorMessage: { type: String, default: '' },
})

const emit = defineEmits(['refresh', 'update-quota'])

const tierRows = computed(() => {
  const tiers = props.quota?.tiers
  if (!tiers || typeof tiers !== 'object') return []
  return GOOGLE_QUOTA_TIER_ORDER
    .map((key) => tiers[key])
    .filter(Boolean)
})

const resetTimeLabel = computed(() => formatResetTimeLocal(props.quota?.next_reset_at))
const cloudSync = computed(() => props.quota?.cloud_sync || null)

const cloudSyncClass = computed(() => {
  const status = cloudSync.value?.status
  if (status === 'synced') return 'synced'
  if (status === 'error') return 'error'
  return 'unconfigured'
})

const cloudSyncIcon = computed(() => {
  const status = cloudSync.value?.status
  if (status === 'synced') return 'bi bi-cloud-check-fill'
  if (status === 'error') return 'bi bi-cloud-slash-fill'
  return 'bi bi-cloud-minus'
})

const cloudSyncLabel = computed(() => {
  const status = cloudSync.value?.status
  if (status === 'synced') return '已同步雲端即時帳單（BigQuery）'
  if (status === 'error') return '雲端帳單同步異常（BigQuery）'
  return '雲端帳單同步未啟用'
})

function formatSyncTimeLocal(isoString) {
  if (!isoString) return '—'
  const d = new Date(isoString)
  if (Number.isNaN(d.getTime())) return String(isoString)
  return d.toLocaleString()
}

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
</script>

<style scoped>
.google-quota-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.google-quota-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  line-height: 1.5;
}

.google-quota-banner.warning {
  background: var(--warning-surface, rgba(245, 158, 11, 0.14));
  border: 1px solid color-mix(in srgb, var(--warning, #f59e0b) 45%, transparent);
  color: var(--warning, #f59e0b);
}

.google-quota-banner.danger {
  background: rgba(239, 68, 68, 0.12);
  border: 1px solid rgba(239, 68, 68, 0.45);
  color: var(--danger, #f87171);
}

.google-quota-banner-body ul {
  margin: 4px 0 0;
  padding-left: 18px;
  color: var(--text-primary);
}

.google-quota-error {
  margin: 0;
  font-size: 12.5px;
  color: var(--danger, #f87171);
}

.google-quota-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 12.5px;
  color: var(--text-secondary);
}

.google-cloud-sync-strip {
  display: grid;
  gap: 4px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface-elevated);
  font-size: 12.5px;
}

.google-cloud-sync-strip.synced {
  border-color: rgba(34, 197, 94, 0.35);
}

.google-cloud-sync-strip.error {
  border-color: rgba(239, 68, 68, 0.45);
}

.google-cloud-sync-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.google-cloud-sync-strip.synced .google-cloud-sync-head i {
  color: var(--success, #22c55e);
}

.google-cloud-sync-strip.error .google-cloud-sync-head i {
  color: var(--danger, #f87171);
}

.google-cloud-sync-time {
  color: var(--text-tertiary);
  font-size: 12px;
}

.google-cloud-sync-desc {
  margin: 0;
  color: var(--text-secondary);
  line-height: 1.5;
}

.google-toggle-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-primary);
  cursor: pointer;
}

.google-tier-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 12px;
}

.google-tier-item {
  padding: 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.google-tier-item.warning {
  border-color: color-mix(in srgb, var(--warning, #f59e0b) 45%, transparent);
}

.google-tier-item.danger {
  border-color: rgba(239, 68, 68, 0.45);
}

.google-tier-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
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
  color: var(--text-tertiary);
}

.google-tier-badge {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
}

.google-tier-badge.normal {
  background: rgba(34, 197, 94, 0.14);
  color: var(--success, #22c55e);
}

.google-tier-badge.warning {
  background: var(--warning-surface, rgba(245, 158, 11, 0.14));
  color: var(--warning, #f59e0b);
}

.google-tier-badge.danger {
  background: rgba(239, 68, 68, 0.14);
  color: var(--danger, #f87171);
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
  background: var(--brand, #4f7cff);
}

.google-quota-fill.warning {
  background: var(--warning, #f59e0b);
}

.google-quota-fill.danger {
  background: var(--danger, #ef4444);
}

.google-tier-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 14px;
  font-size: 12px;
  color: var(--text-secondary);
}
</style>
