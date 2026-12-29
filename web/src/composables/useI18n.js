// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0).
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// Console UI language. The Traditional Chinese source text is the key, so
// zh-TW needs no dictionary and a missing translation shows the source text.
import { computed, shallowReactive, shallowRef } from 'vue'
import { LEGACY_STORAGE_KEYS, STORAGE_KEYS, readMigratedStorage } from '../storageKeys.js'

export const DEFAULT_LOCALE = 'zh-TW'
const loaders = {
  'en-US': () => import('../locales/en-US.js'),
  'ja-JP': () => import('../locales/ja-JP.js'),
  'ko-KR': () => import('../locales/ko-KR.js')
}
export const LOCALES = [
  { id: DEFAULT_LOCALE, label: '繁體中文（台灣）' },
  { id: 'en-US', label: 'English (US)' },
  { id: 'ja-JP', label: '日本語' },
  { id: 'ko-KR', label: '한국어' }
]

export const normalizeLocale = locale => (loaders[locale] ? locale : DEFAULT_LOCALE)

const HAN = /[\u3400-\u9fff]/
const escapeRegExp = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// Server messages arrive with their values filled in; match them against the
// dictionary keys that have placeholders, the most specific key first.
function patternsOf(messages) {
  return Object.keys(messages)
    .map(key => ({ key, literal: key.replace(/\{\d+\}/g, '') }))
    .filter(({ key, literal }) => key !== literal && (literal.match(/[\u3400-\u9fff]/g) || []).length > 1)
    .sort((a, b) => b.literal.length - a.literal.length)
    .map(({ key }) => {
      const order = []
      const source = key.split(/\{(\d+)\}/).map((part, index) => {
        if (index % 2 === 0) return escapeRegExp(part)
        order.push(Number(part))
        return '([\\s\\S]*?)'
      }).join('')
      return { key, order, regexp: new RegExp(`^${source}$`) }
    })
}

const current = shallowRef({ locale: DEFAULT_LOCALE, messages: null, patterns: [], cache: new Map() })
let requested = DEFAULT_LOCALE

const fill = (text, args) => args.length ? text.replace(/\{(\d+)\}/g, (_, index) => args[index] ?? '') : text

function lookup({ messages, patterns, cache }, text) {
  if (cache.has(text)) return cache.get(text)
  let result = messages[text] || text
  if (result === text) for (const { key, order, regexp } of patterns) {
    const match = text.match(regexp)
    if (!match) continue
    const args = []
    order.forEach((position, index) => { args[position] = lookup(current.value, match[index + 1]) })
    result = fill(messages[key], args)
    break
  }
  if (cache.size > 2000) cache.clear()
  cache.set(text, result)
  return result
}

// Translate UI text, or a message from the server. `{0}`, `{1}` take the arguments.
export function t(text, ...args) {
  const state = current.value
  if (!state.messages || typeof text !== 'string') return typeof text === 'string' ? fill(text, args) : text
  if (state.messages[text]) return fill(state.messages[text], args)
  return args.length || !HAN.test(text) ? fill(text, args) : lookup(state, text)
}

export async function setLocale(locale) {
  const next = normalizeLocale(locale)
  requested = next
  localStorage.setItem(STORAGE_KEYS.language, next)
  if (next === current.value.locale) return
  try {
    const messages = loaders[next] ? (await loaders[next]()).default : null
    // A later choice wins over a slower download.
    if (requested !== next) return
    current.value = { locale: next, messages, patterns: messages ? patternsOf(messages) : [], cache: new Map() }
    globalThis.document?.documentElement?.setAttribute('lang', next)
  } catch (error) {
    console.error('Failed to load the UI language:', error)
  }
}

export const loadLocale = () => setLocale(readMigratedStorage(localStorage, STORAGE_KEYS.language, LEGACY_STORAGE_KEYS.language))

const visitorMessages = shallowReactive({})
const visitorLoads = new Set()

// Text of a component the console and the visitor stage share: the stage passes its
// conversation locale, the console none. English shows until the dictionary arrives.
export function visitorText(locale, zh, en) {
  if (!locale) return t(zh)
  if (locale === 'en-US') return en
  if (!loaders[locale]) return zh
  if (!visitorLoads.has(locale)) {
    visitorLoads.add(locale)
    loaders[locale]().then(module => { visitorMessages[locale] = module.default },
      error => { visitorLoads.delete(locale); console.error('Failed to load the stage language:', error) })
  }
  return visitorMessages[locale]?.[zh] || en
}

const locale = computed(() => current.value.locale)

export function useI18n() {
  return { locale, setLocale }
}
