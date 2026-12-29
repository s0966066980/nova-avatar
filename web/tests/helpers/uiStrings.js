// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// Every Chinese text of the console (all of web/src except the visitor stage and
// the dictionaries): `keys` go through t() or are looked up later as constants;
// `raw` is template text that would stay Chinese in every language.
import { readdirSync, readFileSync } from 'node:fs'
import { babelParse, parse, walk } from '@vue/compiler-sfc'

const src = new URL('../../src/', import.meta.url)
const HAN = /[\u3400-\u9fff]/
// Developer logs, prompts sent to the avatar, speech written for visitors and text matching.
const UNTRANSLATED = new Set(['台', '臺', '這題我請{0}來回答。',
  '請只回答「語音測試正常」。不要補充其他內容。', '請用一句話簡短介紹 Nova Avatar，並完整說完。',
  '請簡短說明目前數字人的語音與影像推論流程。', '請用三句完整的話說明即時語音數字人的延遲、同步與穩定性。',
  '繁體中文（台灣）', '日本語'])

function collect(code, found, file) {
  let ast
  try { ast = babelParse(`(${code})`, { sourceType: 'module' }) } catch { ast = babelParse(code, { sourceType: 'module' }) }
  walk(ast.program, { enter(node, parent) {
    if (node.type === 'CallExpression' && (node.callee.object?.name === 'console' || node.callee.name === 'quickSend')) return this.skip()
    const text = node.type === 'StringLiteral' ? node.value
      : node.type === 'TemplateLiteral' ? node.quasis.map((part, i) => part.value.cooked + (i < node.expressions.length ? `{${i}}` : '')).join('') : ''
    const translated = parent?.type === 'CallExpression' && parent.callee.name === 't' && parent.arguments[0] === node
    if ((translated || HAN.test(text)) && !UNTRANSLATED.has(text)) found.keys.set(text, file)
  } })
}

function collectTemplate(node, found, file) {
  if (node.type === 2 && HAN.test(node.content) && !UNTRANSLATED.has(node.content.trim())) found.raw.push(`${file}: ${node.content.trim()}`)
  if (node.type === 5) collect(node.content.loc.source, found, file)
  for (const prop of node.props || []) {
    if (prop.type === 6 && HAN.test(prop.value?.content || '')) found.raw.push(`${file}: ${prop.name}="${prop.value.content}"`)
    if (prop.type === 7 && prop.exp && !['for', 'slot'].includes(prop.name)) collect(prop.exp.loc.source, found, file)
  }
  for (const child of node.children || []) collectTemplate(child, found, file)
}

export function consoleStrings() {
  const found = { keys: new Map(), raw: [] }
  for (const file of readdirSync(src, { recursive: true })) {
    if (!/\.(js|vue)$/.test(file) || /^(stage|locales)\//.test(file)) continue
    const source = readFileSync(new URL(file, src), 'utf8')
    if (file.endsWith('.js')) { collect(source, found, file); continue }
    const { descriptor } = parse(source, { filename: file })
    if (descriptor.template) collectTemplate(descriptor.template.ast, found, file)
    if (descriptor.scriptSetup) collect(descriptor.scriptSetup.content, found, file)
  }
  return found
}
