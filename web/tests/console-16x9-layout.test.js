// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { existsSync, readFileSync, createReadStream, statSync } from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { spawn } from 'node:child_process'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const webRoot = fileURLToPath(new URL('..', import.meta.url))
const read = (rel) => readFileSync(path.join(webRoot, rel), 'utf8')

test('16:9 版面靜態樣式契約：全高 Flex 外殼、解除固定寬高比、無巢狀 footer 與避開底列之除錯浮層', () => {
  const proto = read('src/console-prototype.css')
  const glass = read('src/console-glass.css')
  const settingsPanelCss = read('src/styles/settings-panel.css')
  const knowledgeSettings = read('src/components/KnowledgeSettings.vue')
  const knowledgeWorkbench = read('src/components/KnowledgeWorkbench.vue')
  const greetingTab = read('src/components/settings/GreetingSettingsTab.vue')
  const stageTab = read('src/components/settings/StageSettingsTab.vue')
  const debugPanel = read('src/components/DebugPanel.vue')

  assert.match(proto, /\.app-root-shell\s*\{[^}]*display:\s*flex;[^}]*flex-direction:\s*column;/)
  assert.doesNotMatch(proto, /@media\s*\(max-width:\s*1280px\)/)
  assert.match(proto, /@media\s*\(max-width:\s*1279px\)/)
  assert.match(proto, /@media\s*\(min-width:\s*1280px\)\s*and\s*\(min-height:\s*640px\)/)

  // Check base .app-viewport / .settings-page-layout / .settings-main-container do not rely on 100vw
  const appViewportBlock = proto.match(/\.app-viewport\s*\{[^}]*\}/)?.[0] || ''
  assert.doesNotMatch(appViewportBlock, /100vw/)
  const settingsLayoutBlock = proto.match(/\.settings-page-layout\s*\{[^}]*\}/)?.[0] || ''
  assert.doesNotMatch(settingsLayoutBlock, /100vw/)
  const settingsMainBlock = proto.match(/\.settings-main-container\s*\{[^}]*\}/)?.[0] || ''
  assert.doesNotMatch(settingsMainBlock, /100vw/)

  assert.match(glass, /#app\s+\.greeting-card\s*>\s*\.card-title-row/)
  assert.match(settingsPanelCss, /\.settings-page-layout\s+\.settings-pillar-panel\s*\{[^}]*flex:\s*1\s+1\s+0;/)
  assert.match(knowledgeSettings, /@media\s*\(min-width:\s*1280px\)\s*and\s*\(min-height:\s*640px\)\s*\{[^}]*\.rag-studio\s*\{[^}]*aspect-ratio:\s*auto;/)
  assert.match(knowledgeWorkbench, /@media\s*\(min-width:\s*1280px\)\s*and\s*\(min-height:\s*640px\)\s*\{[^}]*\.kw-root\s*\{[^}]*aspect-ratio:\s*auto;/)
  assert.doesNotMatch(greetingTab, /<footer\b/)
  assert.match(stageTab, /class="stage-preview-viewport"/)

  const bottomMatch = debugPanel.match(/\.debug-panel\s*\{[^}]*bottom:\s*(\d+)px/)
  assert.ok(bottomMatch && Number(bottomMatch[1]) >= 76, 'DebugPanel bottom must be >= 76px to clear footer actions')
})

function findChromium() {
  for (const candidate of [process.env.CHROME_PATH, '/usr/bin/chromium-browser', '/snap/bin/chromium', '/usr/bin/google-chrome']) {
    if (candidate && existsSync(candidate)) return candidate
  }
  return ''
}

function mockApi(urlPath) {
  if (urlPath === '/api/health') return { code: 0, data: { ready: true, model_ready: true } }
  if (urlPath === '/api/settings') return {
    code: 0,
    data: {
      llm: {
        provider: 'ollama', model: 'gemma3:4b', system_prompt: '你是展示助手',
        assistant_profile: { assistant_name: '小新', restriction_prompt: '', output_locale: 'zh-TW', enforce_output_locale: true, forbidden_self_names: [] },
        response_max_chars: 260, board_max_items: 5, semantic_wait_seconds: 3.5,
        reply_rules: { revision: 1, activation: '預設啟動', speech: '預設口語', board: '預設看板' }
      },
      avatar: {
        type: 'musetalk', avatar_id: 'demo_avatar',
        face_detectors: [{ id: 's3fd', label: 'S3FD', description: '預設偵測器', available: true }],
        quality: { paste_interpolation: 'lanczos', mouth_sharpen: 0.6, musetalk: { bbox_shift: 0, extra_margin: 10 } }
      },
      video: { max_height: 0, height_options: [0, 720, 1080], source_width: 1080, source_height: 1920 },
      characters: [
        { id: 'demo_avatar', label: '示範數位人', resolution: '1080x1920', fps: 25, type: 'musetalk', green_screen: true },
        { id: 'host_02', label: '展場主持', resolution: '1080x1920', fps: 25, type: 'musetalk', green_screen: false }
      ],
      musetalk_weights: { active: '', items: [{ id: '', label: '官方預設權重', description: '內建 UNet', trt_engine_ready: true }], archived: [] },
      stage: {
        background_id: '', board_style: 'glass', board_width: 280, board_height: 320, board_transparency: 28,
        board_x: 100, board_y: 0, board_preset: 'tr', board_preview: true, board_open_x: 50, board_open_y: 8,
        mic_x: 50, mic_y: 88, mic_preset: 'bc', caption_x: 50, caption_y: 78, caption_width: 84,
        caption_max_chars: 180, idle_reset_seconds: 20,
        composer_enabled: true, composer_x: 50, composer_y: 94, composer_width: 82, composer_height: 150, composer_font_size: 16, composer_opacity: 72,
        composer_placeholder_zh: '輸入問題', composer_placeholder_en: 'Ask a question',
        welcome_text: '歡迎來到展示現場！', welcome_speak: true, welcome_mode: 'ai',
        welcome_prompt: '用親切自然語氣歡迎訪客', welcome_min_chars: 12, welcome_max_chars: 60,
        recommended_prompts: ['這裡有哪些展區？', '今天的活動時間？'],
        recommended_prompts_mode: 'ai', recommended_prompts_prompt: '產生三個展場常見問題',
        recommended_prompts_count: 3, recommended_prompts_max_chars: 28, recommended_prompts_use_kb: true
      },
      vad: { type: 'silero', enabled: true, asr_mode: 'server', threshold: 0.5, min_silence_ms: 650 },
      speech: {
        default_locale: 'zh-TW', local_path_picker_available: false,
        stt: { type: 'faster_whisper', model_size: 'small', language: 'auto', engines: [{ id: 'faster_whisper', label: 'Faster Whisper', available: true, models: ['small', 'medium'] }] },
        tts: { type: 'edgetts', speaking_rate: 1.0, engines: [{ id: 'edgetts', label: 'Edge-TTS', available: true }], voices: { 'zh-TW': [{ id: 'zh-TW-HsiaoChenNeural', label: '曉臻' }], 'en-US': [{ id: 'en-US-JennyNeural', label: 'Jenny' }], 'ja-JP': [{ id: 'ja-JP-NanamiNeural', label: 'Nanami' }], 'ko-KR': [{ id: 'ko-KR-SunHiNeural', label: 'SunHi' }] } }
      },
      pending_settings: { items: [], error: '' }
    }
  }
  if (urlPath === '/api/llm/reply-rules') return { code: 0, data: { rules: { revision: 1, activation: '預設啟動', speech: '預設口語', board: '預設看板' }, defaults: { revision: 1, activation: '預設啟動', speech: '預設口語', board: '預設看板' } } }
  if (urlPath.startsWith('/api/ollama/models') || urlPath.startsWith('/api/llm/models')) return { code: 0, data: { base_url: 'http://127.0.0.1:11434', models: [{ name: 'gemma3:4b', size_label: '3.3GB', recommended: true }], cloud: { presets: [{ id: 'gemini', label: 'Gemini', key_configured: false, requires_api_key: true }], key_configured: false } } }
  if (urlPath.startsWith('/api/backgrounds')) return { code: 0, data: { background_id: '', items: [{ id: 'bg1', label: '展場大廳', kind: 'image', preview_url: '' }], archived: [] } }
  if (urlPath.startsWith('/api/avatars/archived')) return { code: 0, data: { items: [] } }
  if (urlPath.startsWith('/api/rag/datasets') || urlPath.startsWith('/api/knowledge/datasets')) return { code: 0, data: { datasets: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28, status: 'ready', source: 'local' }], items: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28, status: 'ready' }] } }
  if (urlPath.startsWith('/api/rag/avatars') || urlPath.startsWith('/api/rag/settings')) return { code: 0, data: { enabled: true, dataset_ids: ['ds1'], top_k: 4, similarity_threshold: 0.35, strict_mode: false, strict_refusal_text: '', datasets: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28 }] } }
  if (urlPath.startsWith('/api/knowledge/status') || urlPath.startsWith('/api/knowledge/models')) return { code: 0, data: { ready: true, storage_path: '/data/knowledge', embedding_model: 'bge-m3', models: [{ id: 'bge-m3', name: 'BGE-M3', installed: true, active: true, kind: 'embedding' }] } }
  if (urlPath.startsWith('/api/weather')) return { code: 0, data: { enabled: true, configured: true, county: '臺北市', town: '信義區', counties: ['臺北市', '新北市'], source_name: '中央氣象署', source_url: 'https://www.cwa.gov.tw' } }
  if (urlPath.startsWith('/api/proximity')) return { code: 0, data: { enabled: false, trigger_distance_m: 0.5, leave_distance_m: 0.8, dwell_seconds: 0.8, absent_reset_seconds: 5, cooldown_seconds: 30, poll_fps: 3, confidence: 0.5, camera_source: '0', status: { available: true, running: false, state: 'disabled', error: '' } } }
  return { code: 0, data: {} }
}

const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff': 'font/woff', '.woff2': 'font/woff2', '.json': 'application/json' }

test('無頭 Chromium 驗證控制台與設定中心 16 個子分頁於 1280×720 與 1920×1080（淺色／深色）不重疊且不溢出', { timeout: 120_000 }, async (t) => {
  const chromeBin = findChromium()
  const distDir = path.join(webRoot, 'dist')
  if (!chromeBin) {
    t.skip('No local Chromium binary found')
    return
  }
  if (!existsSync(path.join(distDir, 'index.html'))) {
    t.skip('web/dist/index.html not built yet')
    return
  }

  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1')
    if (url.pathname.startsWith('/api/')) {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(mockApi(url.pathname)))
      return
    }
    const rel = url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\/+/, '')
    const filePath = path.join(distDir, rel)
    if (existsSync(filePath) && statSync(filePath).isFile()) {
      res.writeHead(200, { 'Content-Type': MIME[path.extname(filePath)] || 'application/octet-stream' })
      createReadStream(filePath).pipe(res)
    } else {
      res.writeHead(404)
      res.end('not found')
    }
  })

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const origin = `http://127.0.0.1:${server.address().port}`
  const debugPort = 21200 + Math.floor(Math.random() * 800)
  const chrome = spawn(chromeBin, [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    `--remote-debugging-port=${debugPort}`, 'about:blank'
  ], { stdio: 'ignore' })

  let ws
  t.after(() => {
    try { ws?.close() } catch {}
    try { chrome.kill() } catch {}
    server.close()
  })

  let wsUrl = ''
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${debugPort}/json`)
      const list = await res.json()
      const page = list.find((item) => item.type === 'page')
      if (page?.webSocketDebuggerUrl) { wsUrl = page.webSocketDebuggerUrl; break }
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 150))
  }
  assert.ok(wsUrl, 'Failed to connect to headless Chromium DevTools')

  ws = new WebSocket(wsUrl)
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
  let id = 0
  const pending = new Map()
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id)
      pending.delete(msg.id)
      if (msg.error) reject(new Error(msg.error.message))
      else resolve(msg.result)
    }
  }
  const cdp = (method, params = {}) => new Promise((resolve, reject) => {
    const mid = ++id
    pending.set(mid, { resolve, reject })
    ws.send(JSON.stringify({ id: mid, method, params }))
  })
  const evalJs = async (expression) => {
    const result = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails))
    return result.result.value
  }

  await cdp('Page.enable')
  await cdp('Runtime.enable')

  const tabs = [
    ['avatar-stage', 'character'],
    ['avatar-stage', 'weights'],
    ['avatar-stage', 'background'],
    ['avatar-stage', 'board'],
    ['ai-greeting', 'model'],
    ['ai-greeting', 'rules'],
    ['ai-greeting', 'greeting'],
    ['voice', 'vad'],
    ['voice', 'stt'],
    ['voice', 'tts'],
    ['knowledge', 'retrieval'],
    ['knowledge', 'workbench'],
    ['knowledge', 'weather'],
    ['knowledge', 'proximity'],
    ['experience', 'appearance'],
    ['experience', 'diagnostics']
  ]

  const allFailures = []
  for (const theme of ['light', 'dark']) {
    for (const vp of [{ width: 1280, height: 720 }, { width: 1920, height: 1080 }]) {
      await cdp('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false })
      await cdp('Page.navigate', { url: origin })
      await new Promise((resolve) => setTimeout(resolve, 650))
      await evalJs(`document.documentElement.setAttribute('data-theme', '${theme}')`)
      await new Promise((resolve) => setTimeout(resolve, 100))

      const consoleIssues = await evalJs(`(() => {
        const issues = []
        const W = innerWidth, H = innerHeight
        const root = document.documentElement
        if (root.scrollWidth > W + 1) issues.push('root scrollWidth ' + root.scrollWidth + ' > ' + W)
        if (root.scrollHeight > H + 1) issues.push('root scrollHeight ' + root.scrollHeight + ' > ' + H)
        const nav = document.querySelector('.app-navbar')?.getBoundingClientRect()
        const vp = document.querySelector('.app-viewport')?.getBoundingClientRect()
        const dock = document.querySelector('.studio-input-dock')?.getBoundingClientRect()
        const sf = document.querySelector('.stage-dock-footer')?.getBoundingClientRect()
        const chat = document.querySelector('.studio-chat-panel')?.getBoundingClientRect()
        const stage = document.querySelector('.studio-stage-panel')?.getBoundingClientRect()
        if (nav && vp && nav.bottom > vp.top + 1) issues.push('navbar overlaps viewport')
        if (vp && vp.bottom > H + 1) issues.push('viewport exceeds H')
        if (dock && dock.bottom > H + 1) issues.push('studio-input-dock exceeds H')
        if (sf && sf.bottom > H + 1) issues.push('stage-dock-footer exceeds H')
        if (chat && stage && chat.right > stage.left + 1) issues.push('chat overlaps stage')
        return issues
      })()`)
      for (const issue of consoleIssues) allFailures.push(`[${theme} ${vp.width}x${vp.height} console] ${issue}`)

      // Open VoiceTestPanel & check composer dock stays inside viewport
      await evalJs(`document.getElementById('btnConsoleTools')?.click()`)
      await new Promise((resolve) => setTimeout(resolve, 80))
      await evalJs(`document.querySelector('.tools-dropdown-menu button')?.click()`)
      await new Promise((resolve) => setTimeout(resolve, 150))
      const vtDockIssues = await evalJs(`(() => {
        const dock = document.querySelector('.studio-input-dock')?.getBoundingClientRect()
        const vt = document.querySelector('.voice-test-panel')?.getBoundingClientRect()
        const issues = []
        if (dock && dock.bottom > innerHeight + 1) issues.push('VoiceTest pushes input-dock past H')
        if (vt && dock && vt.bottom > dock.top + 1) issues.push('VoiceTest overlaps input-dock')
        return issues
      })()`)
      for (const issue of vtDockIssues) allFailures.push(`[${theme} ${vp.width}x${vp.height} console-voicetest] ${issue}`)
      await evalJs(`document.querySelector('.diagnostic-active-pill')?.click()`)

      // Open Settings Center
      await evalJs(`document.getElementById('btnViewSettings')?.click()`)
      await new Promise((resolve) => setTimeout(resolve, 500))

      const labelIssues = await evalJs(`(() => {
        const rail = document.getElementById('railTab-ai-greeting')?.textContent?.trim() || ''
        const body = document.body.innerText
        const issues = []
        if (!rail.includes('對話功能')) issues.push('railTab-ai-greeting label is: ' + rail)
        if (body.includes('AI 對話與迎賓')) issues.push('page still contains AI 對話與迎賓')
        return issues
      })()`)
      for (const issue of labelIssues) allFailures.push(`[${theme} ${vp.width}x${vp.height} labels] ${issue}`)

      for (const [pillar, sub] of tabs) {
        await evalJs(`document.getElementById('railTab-${pillar}')?.click()`)
        await new Promise((resolve) => setTimeout(resolve, 60))
        await evalJs(`document.getElementById('subTab-${pillar}-${sub}')?.click()`)
        await new Promise((resolve) => setTimeout(resolve, 120))

        const issues = await evalJs(`(() => {
          const issues = []
          const W = innerWidth, H = innerHeight
          const root = document.documentElement
          if (root.scrollWidth > W + 1) issues.push('root scrollWidth ' + root.scrollWidth + ' > ' + W)
          if (root.scrollHeight > H + 1) issues.push('root scrollHeight ' + root.scrollHeight + ' > ' + H)
          const rail = document.querySelector('.settings-sidebar-rail')?.getBoundingClientRect()
          const main = document.querySelector('.settings-main-container')?.getBoundingClientRect()
          const header = document.querySelector('.settings-subtabs-header')?.getBoundingClientRect()
          const scroller = document.querySelector('.settings-content-scroll')
          const scrollR = scroller?.getBoundingClientRect()
          const footer = document.querySelector('.settings-fixed-footer')?.getBoundingClientRect()
          if (rail && main && rail.right > main.left + 1) issues.push('rail overlaps main')
          if (header && scrollR && header.bottom > scrollR.top + 1) issues.push('subtabs-header overlaps scroller')
          if (scrollR && footer && scrollR.bottom > footer.top + 1) issues.push('scroller overlaps footer')
          if (footer && footer.bottom > H + 1) issues.push('footer bottom ' + Math.round(footer.bottom) + ' > ' + H)
          if (scroller && scroller.scrollWidth > scroller.clientWidth + 2) issues.push('scroller horiz overflow ' + scroller.scrollWidth + ' > ' + scroller.clientWidth)
          if (scroller && scroller.scrollHeight > scroller.clientHeight + 2) issues.push('scroller vert overflow ' + scroller.scrollHeight + ' > ' + scroller.clientHeight)

          const activePillar = document.querySelector('#catPanel-${pillar}')
          if (activePillar) {
            if ([...activePillar.querySelectorAll('footer')].some((el) => el.offsetParent !== null)) {
              issues.push('nested <footer> inside settings panel')
            }
            for (const grid of activePillar.querySelectorAll('.settings-category-panel, .greeting-layout-a, .weather-layout, .rag-studio-columns, .kw-studio-columns')) {
              if (grid.offsetParent === null) continue
              const kids = [...grid.children].filter((el) => el.offsetParent !== null && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0)
              for (let i = 0; i < kids.length; i++) {
                const a = kids[i].getBoundingClientRect()
                for (let j = i + 1; j < kids.length; j++) {
                  const b = kids[j].getBoundingClientRect()
                  const ow = Math.min(a.right, b.right) - Math.max(a.left, b.left)
                  const oh = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
                  if (ow > 2 && oh > 2) issues.push('grid overlap: ' + kids[i].className + ' <-> ' + kids[j].className)
                }
              }
            }
            for (const card of activePillar.querySelectorAll('.setting-card, .weather-card, .kw-card')) {
              if (card.offsetParent === null) continue
              const cr = card.getBoundingClientRect()
              for (const ctrl of card.querySelectorAll('input, select, textarea, button')) {
                if (ctrl.offsetParent === null) continue
                const br = ctrl.getBoundingClientRect()
                if (!br.width || !br.height) continue
                if (br.right > cr.right + 2 || br.left < cr.left - 2) {
                  issues.push('control overflows card: ' + ctrl.tagName + '#' + ctrl.id)
                }
              }
            }
          }
          return issues
        })()`)
        for (const issue of issues) allFailures.push(`[${theme} ${vp.width}x${vp.height} ${pillar}/${sub}] ${issue}`)
      }
    }
  }

  assert.deepEqual(allFailures, [])
})

test('無頭 Chromium 驗證零文字獨立舞台 stage.html：1-Tap 四語軌、零可見文字按鈕、桌面與手機不重疊', { timeout: 60_000 }, async (t) => {
  const chromeBin = findChromium()
  const distDir = path.join(webRoot, 'dist')
  if (!chromeBin) {
    t.skip('No local Chromium binary found')
    return
  }
  if (!existsSync(path.join(distDir, 'stage.html'))) {
    t.skip('web/dist/stage.html not built yet')
    return
  }

  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1')
    if (url.pathname === '/api/settings') {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ code: 0, data: { vad: { enabled: true }, stage: { board_preview: false }, speech: { default_locale: 'zh-TW' } } }))
      return
    }
    if (url.pathname === '/api/proximity') {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ code: 0, data: { enabled: false } }))
      return
    }
    if (url.pathname.startsWith('/api/') || url.pathname === '/offer') {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify({ code: 0, data: {} }))
      return
    }
    const rel = url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\/+/, '')
    const filePath = path.join(distDir, rel)
    if (existsSync(filePath) && statSync(filePath).isFile()) {
      res.writeHead(200, { 'Content-Type': MIME[path.extname(filePath)] || 'application/octet-stream' })
      createReadStream(filePath).pipe(res)
    } else {
      res.writeHead(404)
      res.end('not found')
    }
  })

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const origin = `http://127.0.0.1:${server.address().port}`
  const debugPort = 22300 + Math.floor(Math.random() * 600)
  const chrome = spawn(chromeBin, [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
    `--remote-debugging-port=${debugPort}`, 'about:blank'
  ], { stdio: 'ignore' })

  let ws
  t.after(() => {
    try { ws?.close() } catch {}
    try { chrome.kill() } catch {}
    server.close()
  })

  let wsUrl = ''
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${debugPort}/json`)
      const list = await res.json()
      const page = list.find((item) => item.type === 'page')
      if (page?.webSocketDebuggerUrl) { wsUrl = page.webSocketDebuggerUrl; break }
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 150))
  }
  assert.ok(wsUrl, 'Failed to connect to headless Chromium DevTools')

  ws = new WebSocket(wsUrl)
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject })
  let id = 0
  const pending = new Map()
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id)
      pending.delete(msg.id)
      if (msg.error) reject(new Error(msg.error.message))
      else resolve(msg.result)
    }
  }
  const cdp = (method, params = {}) => new Promise((resolve, reject) => {
    const mid = ++id
    pending.set(mid, { resolve, reject })
    ws.send(JSON.stringify({ id: mid, method, params }))
  })
  const evalJs = async (expression) => {
    const result = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails))
    return result.result.value
  }

  await cdp('Page.enable')
  await cdp('Runtime.enable')

  for (const vp of [{ width: 1280, height: 720 }, { width: 375, height: 812 }]) {
    await cdp('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.width < 500 })
    await cdp('Page.navigate', { url: `${origin}/stage.html` })
    await new Promise((resolve) => setTimeout(resolve, 650))

    const report = await evalJs(`(() => {
      const visibleTextOfButton = (btn) => {
        const clone = btn.cloneNode(true)
        clone.querySelectorAll('.sr-only, .composer-sr-only, svg').forEach((n) => n.remove())
        return clone.textContent.trim()
      }
      const rail = document.getElementById('stageLanguageRail')
      const veil = document.getElementById('veil')
      const board = document.getElementById('board')
      const mode = document.getElementById('mode')
      const mic = document.getElementById('mic')

      // 1. Even with veil visible, 1-Tap rail chips must be hit-testable
      veil.hidden = false
      const enChip = rail.querySelector('[data-locale="en-US"]')
      const r1 = enChip.getBoundingClientRect()
      const hitWithVeil = document.elementFromPoint(r1.left + r1.width / 2, r1.top + r1.height / 2)
      const hitVeilOk = Boolean(hitWithVeil && (hitWithVeil === enChip || enChip.contains(hitWithVeil)))

      // 2. With veil hidden and board open, rail stays hit-testable and mode/rail don't overlap
      veil.hidden = true
      board.hidden = false
      board.style.top = '64px'
      board.style.right = '12px'
      board.style.left = 'auto'
      board.style.width = '240px'
      board.style.height = '240px'
      const r2 = enChip.getBoundingClientRect()
      const hitWithBoard = document.elementFromPoint(r2.left + r2.width / 2, r2.top + r2.height / 2)
      const hitBoardOk = Boolean(hitWithBoard && (hitWithBoard === enChip || enChip.contains(hitWithBoard)))

      const modeR = mode.getBoundingClientRect()
      const railR = rail.getBoundingClientRect()
      const topOverlap = modeR.right > railR.left + 1 && modeR.bottom > railR.top + 1

      // 3. Zero-text check on all visible non-prompt, non-lang-chip buttons
      const textButtons = [...document.querySelectorAll('button')]
        .filter((btn) => btn.offsetParent !== null && !btn.classList.contains('stage-lang-chip') && !btn.classList.contains('recommended-prompt-pill'))
        .map((btn) => ({ id: btn.id || btn.className, text: visibleTextOfButton(btn) }))
        .filter((item) => item.text.length > 0)

      // 4. Touch target check (rail >= 44px high, mic >= 68px)
      const railH = Math.round(railR.height)
      const micR = mic.getBoundingClientRect()

      // 5. 1-Tap switch to English without opening any dropdown or modal
      const chipLabels = [...rail.querySelectorAll('.stage-lang-chip')].map((el) => el.textContent.trim())
      enChip.click()
      const enSelected = enChip.getAttribute('aria-checked') === 'true'

      return {
        hasModal: Boolean(document.getElementById('proximityLangModal')),
        hitVeilOk, hitBoardOk, topOverlap, textButtons, railH,
        micW: Math.round(micR.width), micH: Math.round(micR.height),
        chipLabels, enSelected,
      }
    })()`)

    assert.equal(report.hasModal, false, 'blocking #proximityLangModal must be removed')
    assert.equal(report.hitVeilOk, true, `[${vp.width}x${vp.height}] EN chip blocked by .veil`)
    assert.equal(report.hitBoardOk, true, `[${vp.width}x${vp.height}] EN chip blocked by .float-board`)
    assert.equal(report.topOverlap, false, `[${vp.width}x${vp.height}] #mode overlaps #stageLanguageRail`)
    assert.deepEqual(report.textButtons, [], `[${vp.width}x${vp.height}] visible buttons must be icon-only`)
    assert.ok(report.railH >= 44, `[${vp.width}x${vp.height}] rail height ${report.railH}px < 44px`)
    assert.ok(report.micW >= 68 && report.micH >= 68, `[${vp.width}x${vp.height}] mic target < 68px`)
    assert.deepEqual(report.chipLabels, ['中', 'EN', '日', '한'])
    assert.equal(report.enSelected, true, `[${vp.width}x${vp.height}] 1-Tap EN switch failed`)
  }
})
