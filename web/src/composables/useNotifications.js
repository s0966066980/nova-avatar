// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref } from 'vue'

const DISPLAY_MS = 3000
const ICONS = {
  success: 'bi bi-check-circle-fill',
  error: 'bi bi-x-circle-fill',
  warning: 'bi bi-exclamation-triangle-fill',
  info: 'bi bi-info-circle-fill'
}

// Toast queue for the console; each toast removes itself after DISPLAY_MS.
export function useNotifications() {
  const notifications = ref([])
  let lastId = 0

  const showNotification = (message, type = 'info') => {
    const id = ++lastId
    notifications.value.push({ id, message, type })
    setTimeout(() => {
      notifications.value = notifications.value.filter((shown) => shown.id !== id)
    }, DISPLAY_MS)
  }

  const getNotificationIcon = (type) => ICONS[type] ?? ICONS.info

  return { notifications, showNotification, getNotificationIcon }
}
