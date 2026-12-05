// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// The recycle bin and confirm dialog guard irreversible deletes; the settings panel
// tests stub both, so their own rendering and events are covered here.
import assert from 'node:assert/strict'
import test from 'node:test'

import * as vue from 'vue'
import { loadComponent, mount, all, button, textContent, settle } from './helpers/componentHarness.js'

const RecycleBin = await loadComponent(new URL('../src/components/settings/SettingsRecycleBin.vue', import.meta.url))
const ConfirmDialog = await loadComponent(new URL('../src/components/settings/SettingsConfirmDialog.vue', import.meta.url), {
  '../../composables/useI18n': { useI18n: () => ({ t: key => key }) },
  // The in-memory nodes have no classList for the fade transition; render the slot directly.
  vue: { ...vue, Transition: (_props, { slots }) => slots.default?.() }
})

const rows = [
  { archive_name: 'a-1', label: '大廳背景', avatar_id: 'host-a' },
  { archive_name: 'b-2', label: '夜景背景', avatar_id: 'host-b' }
]
const byClass = (root, cls) => all(root, n => n.props?.class === cls)

test('回收區沒有項目時不顯示', async t => {
  const view = mount(RecycleBin, { title: '背景回收區', rows: [] })
  t.after(view.unmount)
  await settle()
  assert.equal(byClass(view.root, 'recycle-bin').length, 0)
})

test('不可永久刪除的回收區：復原帶回整列，忙碌時停用', async t => {
  const restored = []
  const view = mount(RecycleBin, { title: '背景回收區', rows, busy: false, onRestore: row => restored.push(row) })
  t.after(view.unmount)
  await settle()

  assert.match(textContent(view.root), /背景回收區（2）/)
  assert.equal(byClass(view.root, 'recycle-row').length, 2)
  assert.equal(all(view.root, n => n.type === 'button' && textContent(n).includes('刪除')).length, 0, '不可永久刪除時不應有刪除鈕')
  const restore = all(view.root, n => n.type === 'button' && textContent(n).includes('復原'))
  restore[1].props.onClick()
  assert.deepEqual(restored, [rows[1]])

  view.props.busy = true
  await settle()
  for (const btn of all(view.root, n => n.type === 'button')) assert.equal(btn.props.disabled, true)
})

test('可永久刪除的回收區：復原與刪除各自帶回整列並使用標籤欄位', async t => {
  const restored = []
  const purged = []
  const view = mount(RecycleBin, {
    title: '數位人回收區', rows, labelKey: 'avatar_id', purgeable: true,
    onRestore: row => restored.push(row), onPurge: row => purged.push(row)
  })
  t.after(view.unmount)
  await settle()

  assert.match(textContent(view.root), /host-a/)
  button(view.root, '復原').props.onClick()
  const purge = all(view.root, n => n.type === 'button' && n.props['aria-label'] === '永久刪除 host-b')[0]
  assert.ok(purge, '永久刪除鈕應以該列標籤命名')
  assert.equal(purge.props.class, 'btn-danger')
  purge.props.onClick()
  assert.deepEqual(restored, [rows[0]])
  assert.deepEqual(purged, [rows[1]])
})

test('確認對話框：關閉時不顯示，開啟後確認、取消與點遮罩各自發出事件', async t => {
  const events = []
  const view = mount(ConfirmDialog, {
    open: false, title: '永久刪除數字人', message: '無法復原', danger: true,
    onConfirm: () => events.push('confirm'), onCancel: () => events.push('cancel')
  })
  t.after(view.unmount)
  await settle()
  assert.equal(all(view.root, n => n.props?.role === 'dialog').length, 0)

  view.props.open = true
  await settle()
  const dialog = all(view.root, n => n.props?.role === 'dialog')[0]
  assert.ok(dialog)
  assert.match(textContent(dialog), /永久刪除數字人/)
  assert.match(textContent(dialog), /無法復原/)

  const [cancel, confirm] = all(dialog, n => n.type === 'button')
  assert.equal(cancel.props.class, 'btn-secondary')
  assert.equal(confirm.props.class, 'btn-danger')
  confirm.props.onClick()
  cancel.props.onClick()
  byClass(view.root, 'confirm-dialog-overlay')[0].props.onClick()
  assert.deepEqual(events, ['confirm', 'cancel', 'cancel'])
})
