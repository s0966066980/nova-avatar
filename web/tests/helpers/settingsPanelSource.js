// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// The source of SettingsPanel.vue together with the children and composables split out
// of it, for tests that assert on what the settings center renders or wires. Reading all
// of them keeps those tests independent of which file a piece of the panel lives in.
import { existsSync, readdirSync, readFileSync } from 'node:fs'

const src = new URL('../../src/', import.meta.url)

const childDir = new URL('components/settings/', src)
const children = existsSync(childDir)
  ? readdirSync(childDir).filter(name => name.endsWith('.vue')).sort().map(name => `components/settings/${name}`)
  : []

export const settingsPanelSource = [
  'components/SettingsPanel.vue',
  ...children,
  'composables/useSettingsNavigation.js',
  'composables/useAssetTrash.js',
  'composables/useKnowledgeStatus.js'
].filter(file => existsSync(new URL(file, src))).map(file => readFileSync(new URL(file, src), 'utf8')).join('\n')
