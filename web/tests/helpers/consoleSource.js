// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// The source of App.vue and the console modules and composables it composes, for tests that
// assert on console behaviour regardless of which file it lives in.
import { readdirSync, readFileSync } from 'node:fs'

const src = new URL('../../src/', import.meta.url)

export const consoleSource = [
  'App.vue',
  'composables/useConsoleConversation.js',
  ...readdirSync(new URL('console/', src)).filter(name => name.endsWith('.js')).sort().map(name => `console/${name}`)
].map(file => readFileSync(new URL(file, src), 'utf8')).join('\n')
