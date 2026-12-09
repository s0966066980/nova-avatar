// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const stageHtml = readFileSync(new URL('../stage.html', import.meta.url), 'utf8')
const stageLocale = readFileSync(new URL('../src/stageLocale.js', import.meta.url), 'utf8')
const appVue = readFileSync(new URL('../src/App.vue', import.meta.url), 'utf8')

test('web/stage.html and stageLocale.js contain no veilAlt or console navigation links', () => {
  assert.doesNotMatch(stageHtml, /veilAlt/)
  assert.doesNotMatch(stageHtml, /開啟控制台/)
  assert.doesNotMatch(stageHtml, /window\.location\.href\s*=\s*['"]\/['"]/)
  assert.doesNotMatch(stageHtml, /<a\b[^>]*href=["']\/["']/i)
  assert.doesNotMatch(stageLocale, /開啟控制台|Open console/i)
})

test('App.vue renders the console without an admin auth login gate or disabled badge', () => {
  assert.doesNotMatch(appVue, /fetchAdminAuthStatus/)
  assert.doesNotMatch(appVue, /id="adminLoginGate"/)
  assert.doesNotMatch(appVue, /id="adminAuthDisabledBadge"/)
  assert.doesNotMatch(appVue, /未啟用管理者認證/)
})
