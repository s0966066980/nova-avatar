// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'

import { useNotifications } from '../src/composables/useNotifications.js'

test('通知依序加入，三秒後各自移除', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { notifications, showNotification } = useNotifications()

  showNotification('第一則', 'success')
  t.mock.timers.tick(1000)
  showNotification('第二則')
  assert.deepEqual(notifications.value.map(n => [n.message, n.type]), [['第一則', 'success'], ['第二則', 'info']])

  t.mock.timers.tick(2000)
  assert.deepEqual(notifications.value.map(n => n.message), ['第二則'])
  t.mock.timers.tick(1000)
  assert.equal(notifications.value.length, 0)
})

test('通知圖示依類型對應，未知類型使用資訊圖示', () => {
  const { getNotificationIcon } = useNotifications()
  assert.equal(getNotificationIcon('success'), 'bi bi-check-circle-fill')
  assert.equal(getNotificationIcon('error'), 'bi bi-x-circle-fill')
  assert.equal(getNotificationIcon('warning'), 'bi bi-exclamation-triangle-fill')
  assert.equal(getNotificationIcon('whatever'), 'bi bi-info-circle-fill')
})
