// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import test from 'node:test'

import { createViteConfig } from '../vite.config.js'

function getManualChunks() {
  const resolved = createViteConfig({
    command: 'build',
    env: { VITE_CONFIG_QUIET: '1' }
  })
  return resolved.build.rollupOptions.output.manualChunks
}

test('vite build config exposes function-based manualChunks for vendor splitting', () => {
  const manualChunks = getManualChunks()
  assert.equal(typeof manualChunks, 'function')
})

test('manualChunks splits vue, bootstrap, and markdown JS packages into dedicated chunks', () => {
  const manualChunks = getManualChunks()

  assert.equal(
    manualChunks('/repo/web/node_modules/vue/dist/vue.runtime.esm-bundler.js'),
    'vendor'
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/@vue/runtime-dom/dist/runtime-dom.esm-bundler.js'),
    'vendor'
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/bootstrap/dist/js/bootstrap.bundle.min.js'),
    'bootstrap'
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/dompurify/dist/purify.es.mjs'),
    'markdown'
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/marked/lib/marked.esm.js'),
    'markdown'
  )
})

test('manualChunks leaves CSS assets, app modules, and other packages untouched', () => {
  const manualChunks = getManualChunks()

  assert.equal(
    manualChunks('/repo/web/node_modules/bootstrap/dist/css/bootstrap.min.css'),
    undefined
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/highlight.js/styles/atom-one-dark.css'),
    undefined
  )
  assert.equal(
    manualChunks('/repo/web/src/sanitizeHtml.js'),
    undefined
  )
  assert.equal(
    manualChunks('/repo/web/src/App.vue'),
    undefined
  )
  assert.equal(
    manualChunks('/repo/web/node_modules/highlight.js/lib/core.js'),
    undefined
  )
})
