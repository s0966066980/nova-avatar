// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'
import { LOCALES, loadLocale, setLocale, t as translate, useI18n } from '../src/composables/useI18n.js'
import en from '../src/locales/en-US.js'
import ja from '../src/locales/ja-JP.js'
import ko from '../src/locales/ko-KR.js'
import { STORAGE_KEYS } from '../src/storageKeys.js'
import { stubGlobals } from './helpers/componentHarness.js'
import { consoleStrings } from './helpers/uiStrings.js'

const dictionaries = { 'en-US': en, 'ja-JP': ja, 'ko-KR': ko }
const placeholders = text => [...text.matchAll(/\{\d+\}/g)].map(String).sort()

function browser(t, saved = {}) {
  const stored = new Map(Object.entries(saved)), html = {}
  const restore = stubGlobals({
    localStorage: { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value) },
    document: { documentElement: { setAttribute: (name, value) => { html[name] = value } } }
  })
  t.after(async () => { await setLocale('zh-TW'); restore() })
  return { stored, html }
}

test('控制台沒有寫死的中文，三種外語都有每一句介面文字', () => {
  const { keys, raw } = consoleStrings()
  assert.deepEqual(raw, [], '範本文字要包在 t() 裡')
  assert.ok(keys.size > 1000)
  for (const [locale, messages] of Object.entries(dictionaries)) {
    const missing = [...keys].filter(([key]) => key && !(key in messages)).map(([key, file]) => `${file}: ${key}`)
    assert.deepEqual(missing, [], `${locale} 缺少翻譯`)
  }
})

test('三份字典的鍵與佔位符一致，英文與韓文不殘留中文', () => {
  for (const [locale, messages] of Object.entries(dictionaries)) {
    assert.deepEqual(Object.keys(messages), Object.keys(en), locale)
    for (const [key, value] of Object.entries(messages)) {
      assert.ok(value.trim(), `${locale}: ${key}`)
      assert.deepEqual(placeholders(value), placeholders(key), `${locale}: ${key}`)
      if (locale !== 'ja-JP') assert.doesNotMatch(value, /[\u3400-\u9fff]/, `${locale}: ${key}`)
    }
  }
})

test('切換語系立即生效、記住選擇，切回繁體中文顯示原文', async (t) => {
  const { stored, html } = browser(t)
  const { locale } = useI18n()
  assert.deepEqual(LOCALES.map(item => item.id), ['zh-TW', 'en-US', 'ja-JP', 'ko-KR'])
  for (const [id, messages] of Object.entries(dictionaries)) {
    await setLocale(id)
    assert.equal(locale.value, id)
    assert.equal(translate('儲存並套用'), messages['儲存並套用'])
    assert.equal(translate('{0} 個場次連線中', 3), messages['{0} 個場次連線中'].replace('{0}', '3'))
    assert.equal(stored.get(STORAGE_KEYS.language), id)
    assert.equal(html.lang, id)
  }
  await setLocale('zh-TW')
  assert.equal(translate('儲存並套用'), '儲存並套用')
  assert.equal(html.lang, 'zh-TW')
})

test('後選的語系優先於較慢載入的語系，未知的語系改用繁體中文', async (t) => {
  browser(t, { [STORAGE_KEYS.language]: 'ko-KR' })
  await loadLocale()
  assert.equal(useI18n().locale.value, 'ko-KR')
  await Promise.all([setLocale('ja-JP'), setLocale('en-US')])
  assert.equal(useI18n().locale.value, 'en-US')
  await setLocale('xx')
  assert.equal(useI18n().locale.value, 'zh-TW')
})

test('伺服器訊息依樣式翻譯，已填入的值照原樣或一併翻譯，查不到時顯示原文', async (t) => {
  browser(t)
  await setLocale('en-US')
  assert.equal(translate('角色 mei 已存在，請換一個名稱'), en['角色 {0} 已存在，請換一個名稱'].replace('{0}', 'mei'))
  assert.equal(translate('看板寬度必須是整數'), en['{0}必須是整數'].replace('{0}', en['看板寬度']))
  assert.equal(translate('沒有收錄的句子'), '沒有收錄的句子')
  assert.equal(translate(undefined), undefined)
})
