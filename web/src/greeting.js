// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import { t } from './composables/useI18n.js'
const segmenter = new Intl.Segmenter(undefined, { granularity: 'grapheme' })
export function visibleLength(text) {
  return [...segmenter.segment(String(text || ''))].filter(({ segment }) => !/^\p{White_Space}+$/u.test(segment)).length
}
// Pre-written greetings of the languages other than Chinese.
export const FOREIGN_SCRIPTS = [
  { field: 'scripts_en', title: '英文預寫招呼', item: '英文文案 {0}', remove: '刪除英文文案', add: '新增英文文案',
    hint: '英文舞台只使用以下文案；沒有英文文案時略過招呼，不自動翻譯。' },
  { field: 'scripts_ja', title: '日文預寫招呼', item: '日文文案 {0}', remove: '刪除日文文案', add: '新增日文文案',
    hint: '日文舞台只使用以下文案；沒有日文文案時略過招呼，不自動翻譯。' },
  { field: 'scripts_ko', title: '韓文預寫招呼', item: '韓文文案 {0}', remove: '刪除韓文文案', add: '新增韓文文案',
    hint: '韓文舞台只使用以下文案；沒有韓文文案時略過招呼，不自動翻譯。' }
]
export function greetingError(settings) {
  if (!Number.isInteger(settings.min_chars) || !Number.isInteger(settings.max_chars) || settings.min_chars <= 0 || settings.max_chars < settings.min_chars) return t('請填寫有效的正整數字數範圍，最少字數不可大於最多字數。')
  if (settings.mode === 'ai' && !visibleLength(settings.prompt)) return t('請填寫招呼 Prompt。')
  if (settings.mode === 'scripts' && ![...settings.scripts, ...FOREIGN_SCRIPTS.flatMap(({ field }) => settings[field] || [])].some(text => visibleLength(text))) return t('請填寫至少一篇預寫文案。')
  return ''
}
