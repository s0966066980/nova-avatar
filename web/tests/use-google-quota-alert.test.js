// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive, ref } from 'vue'

import { useGoogleQuotaAlert } from '../src/console/useGoogleQuotaAlert.js'

const quota = { allow_overage: false, tiers: {} }

function setup({ profiles = [], composition = null, activeId = '', speech, runtime } = {}) {
  return useGoogleQuotaAlert({
    roleRuntime: reactive({ active_profile_id: activeId }),
    roleLibrary: ref({ profiles, composition }),
    speech,
    runtime
  })
}

test('作用中角色的 TTS 類型優先於全域語音設定', () => {
  const { activeRoleProfile, activeTtsType } = setup({
    profiles: [{ id: 'a', tts: { type: 'googletts' } }, { id: 'b', tts: { type: 'edgetts' } }],
    activeId: 'b',
    speech: { tts: { type: 'cosyvoice' } }
  })
  assert.equal(activeRoleProfile.value.id, 'b')
  assert.equal(activeTtsType.value, 'edgetts')
})

test('沒有角色設定時退回語音設定，再退回 runtime', () => {
  assert.equal(setup({ speech: { tts: { type: 'cosyvoice' } } }).activeTtsType.value, 'cosyvoice')
  assert.equal(setup({ runtime: { tts: { type: 'edgetts' } } }).activeTtsType.value, 'edgetts')
  assert.equal(setup().activeTtsType.value, '')
})

test('speech 未提供時不會拋錯且不顯示額度警示', () => {
  const { googleQuotaAlert } = setup()
  assert.equal(googleQuotaAlert.value.visible, false)
})

test('非 Google TTS 時不顯示額度警示', () => {
  const { googleQuotaAlert } = setup({
    profiles: [{ id: 'a', tts: { type: 'edgetts' } }],
    activeId: 'a',
    speech: { tts: { type: 'edgetts', google_tts_quota: quota } }
  })
  assert.equal(googleQuotaAlert.value.visible, false)
})
