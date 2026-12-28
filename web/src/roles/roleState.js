// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from '../composables/useI18n.js'
export function canRoleInput(role) {
  return !role?.applying && ['ready', 'announcement', 'disabled'].includes(role?.phase || 'disabled')
}

export function canRoleReturn(role) {
  return Boolean(role?.enabled && role.can_return && role.phase === 'ready' && !role.applying)
}

export function rolePhaseLabel(phase) {
  return { ready: t('就緒'), announcement: t('交接說明中'), transition: t('角色轉場中'),
    disabled: t('單角色模式') }[phase] || t('準備中')
}
