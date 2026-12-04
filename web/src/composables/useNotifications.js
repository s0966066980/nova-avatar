// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref } from 'vue'

const DISPLAY_MS = 3000

// Toast queue for the console; each toast removes itself after DISPLAY_MS.
export function useNotifications() {
  const notifications = ref([])
  let notificationIdCounter = 0

  const showNotification = (message, type = 'info') => {
    const id = notificationIdCounter++
    notifications.value.push({ id, message, type })
    setTimeout(() => {
      const index = notifications.value.findIndex(n => n.id === id)
      if (index > -1) notifications.value.splice(index, 1)
    }, DISPLAY_MS)
  }

  const getNotificationIcon = (type) => {
    switch (type) {
      case 'success': return 'bi bi-check-circle-fill'
      case 'error': return 'bi bi-x-circle-fill'
      case 'warning': return 'bi bi-exclamation-triangle-fill'
      default: return 'bi bi-info-circle-fill'
    }
  }

  return { notifications, showNotification, getNotificationIcon }
}
