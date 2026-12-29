// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createReadStream, existsSync, statSync } from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const webRoot = path.resolve(__dirname, '..')

const findChromium = () => {
  for (const bin of [
    process.env.CHROME_PATH,
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/snap/bin/chromium'
  ].filter(Boolean)) {
    if (existsSync(bin)) return bin
  }
  return null
}

const mockApi = (urlPath) => {
  if (urlPath === '/api/settings') {
    return {
      code: 0,
      data: {
        llm: {
          provider: 'llamacpp',
          model: 'gemma-4-E2B_q4_0-it',
          base_url: 'http://127.0.0.1:8080/v1',
          response_max_chars: 120,
          board_max_items: 8,
          reply_rules: {
            revision: 1,
            activation: '依問題決定是否使用看板。',
            speech: '先說結論。',
            board: '每項簡短清楚。'
          },
          assistant_profile: {
            assistant_name: '小嵐',
            system_prompt: '你是展場導覽助理。',
            restriction_prompt: '只回答展場相關問題。',
            output_locale: 'zh-TW',
            enforce_output_locale: true,
            forbidden_self_names: []
          },
          providers: {
            llamacpp: { available: true, base_url: 'http://127.0.0.1:8080/v1', models: [{ name: 'gemma-4-E2B_q4_0-it', installed: true }] },
            ollama: { available: false, base_url: 'http://127.0.0.1:11434/v1', models: [] },
            openai: { available: false, base_url: '', models: [], key_configured: false, presets: [] }
          }
        },
        avatar: {
          type: 'musetalk',
          avatar_id: 'musetalk_anime_girl',
          face_detectors: [{ id: 's3fd', label: 'S3FD', available: true }],
          musetalk_weights: {
            active: '',
            items: [{ id: '', label: '官方預設權重', installed: true, engine_ready: true }],
            archived: []
          }
        },
        avatar_quality: {
          mouth_sharpen: 0.5,
          paste_interpolation: 'lanczos',
          musetalk: { bbox_shift: 0, extra_margin: 10, parsing_mode: 'jaw', left_cheek_width: 90, right_cheek_width: 90 }
        },
        video: { max_height: 720, height_options: [450, 540, 720, 960, 1280, 1920, 0], source_width: 1080, source_height: 1920, output_width: 406, output_height: 720 },
        engines: [{ id: 'musetalk', label: 'MuseTalk v1.5', available: true, characters: ['musetalk_anime_girl'] }],
        characters: [{ id: 'musetalk_anime_girl', name: '動漫導覽員', engine: 'musetalk', ready: true }],
        stage: {
          background_id: '', board_style: 'glass', board_width: 280, board_height: 320, board_transparency: 28,
          board_x: 100, board_y: 0, board_preset: 'tr', board_preview: true, board_open_x: 50, board_open_y: 8,
          mic_x: 50, mic_y: 88, mic_preset: 'bc', caption_x: 50, caption_y: 78, caption_width: 84,
          caption_max_chars: 180, idle_reset_seconds: 20,
          composer_enabled: true, composer_x: 50, composer_y: 94, composer_width: 82, composer_height: 150, composer_font_size: 16, composer_opacity: 72,
          composer_placeholder_zh: '輸入問題', composer_placeholder_en: 'Ask a question',
          welcome_text: '歡迎來到展示現場！', welcome_speak: true,
          recommended_prompts: ['這裡有哪些展區？', '今天的活動時間？']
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
  }
  if (urlPath === '/api/llm/models') return { code: 0, data: { active: { provider: 'llamacpp', model: 'gemma-4-E2B_q4_0-it', base_url: 'http://127.0.0.1:8080/v1' }, providers: { llamacpp: { available: true, models: [{ name: 'gemma-4-E2B_q4_0-it', installed: true }] }, ollama: { available: false, models: [] }, openai: { available: false, models: [], key_configured: false, presets: [] } } } }
  if (urlPath === '/api/backgrounds') return { code: 0, data: { items: [], archived: [], background_id: '' } }
  if (urlPath === '/api/avatar/musetalk/weights') return { code: 0, data: { active: '', items: [{ id: '', label: '官方預設權重', installed: true, engine_ready: true }], archived: [] } }
  if (urlPath.startsWith('/api/avatars/archived')) return { code: 0, data: { items: [] } }
  if (urlPath.startsWith('/api/rag/datasets') || urlPath.startsWith('/api/knowledge/datasets')) return { code: 0, data: { datasets: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28, status: 'ready', source: 'local' }], items: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28, status: 'ready' }] } }
  if (urlPath.startsWith('/api/rag/avatars') || urlPath.startsWith('/api/rag/settings')) return { code: 0, data: { enabled: true, dataset_ids: ['ds1'], top_k: 4, similarity_threshold: 0.35, strict_mode: false, strict_refusal_text: '', datasets: [{ id: 'ds1', name: '展場導覽手冊', document_count: 3, chunk_count: 28 }] } }
  if (urlPath.startsWith('/api/knowledge/status') || urlPath.startsWith('/api/knowledge/models')) return { code: 0, data: { ready: true, storage_path: '/data/knowledge', embedding_model: 'bge-m3', models: [{ id: 'bge-m3', name: 'BGE-M3', installed: true, active: true, kind: 'embedding' }] } }
  if (urlPath.startsWith('/api/weather')) return { code: 0, data: { enabled: true, configured: true, county: '臺北市', town: '信義區', counties: ['臺北市', '新北市'], source_name: '中央氣象署', source_url: 'https://www.cwa.gov.tw' } }
  if (urlPath.startsWith('/api/proximity')) return { code: 0, data: { enabled: false, trigger_distance_m: 0.5, leave_distance_m: 0.8, dwell_seconds: 0.8, absent_reset_seconds: 5, cooldown_seconds: 30, poll_fps: 3, confidence: 0.5, camera_source: '0', status: { available: true, running: false, state: 'disabled', error: '' } } }
  return { code: 0, data: {} }
}

const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff': 'font/woff', '.woff2': 'font/woff2', '.json': 'application/json' }

async function withSharedBrowser(t, fn) {
  const chromeBin = findChromium()
  const distDir = path.join(webRoot, 'dist')
  if (!chromeBin) { t.skip('No local Chromium binary found'); return }
  if (!existsSync(path.join(distDir, 'index.html'))) { t.skip('web/dist/index.html not built yet'); return }

  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1')
    if (url.pathname.startsWith('/api/') || url.pathname === '/offer') {
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(url.pathname === '/api/proximity' ? { code: 0, data: { enabled: false } } : mockApi(url.pathname)))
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
  const debugPort = 21200 + Math.floor(Math.random() * 1400)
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
  for (let i = 0; i < 60; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${debugPort}/json`)
      const list = await res.json()
      const page = list.find((item) => item.type === 'page')
      if (page?.webSocketDebuggerUrl) { wsUrl = page.webSocketDebuggerUrl; break }
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 50))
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
  const waitFrames = (n = 2) => evalJs(
    `new Promise(resolve => { let c = ${n}; const tick = () => (--c <= 0 ? resolve(true) : requestAnimationFrame(tick)); requestAnimationFrame(tick); })`
  )
  const waitForSelector = (selector, timeoutMs = 4000) => evalJs(
    `new Promise((resolve, reject) => {
      const end = performance.now() + ${timeoutMs};
      const check = () => {
        const el = document.querySelector(${JSON.stringify(selector)});
        if (el) return resolve(true);
        if (performance.now() > end) return reject(new Error('timeout waiting for ' + ${JSON.stringify(selector)}));
        requestAnimationFrame(check);
      };
      check();
    })`
  )

  await cdp('Page.enable')
  await cdp('Runtime.enable')
  await fn({ origin, cdp, evalJs, waitFrames, waitForSelector })
}

test('無頭 Chromium 驗證控制台 16 個子分頁（1280×720 / 1920×1080，淺／深色）與零文字獨立舞台 stage.html', { timeout: 120_000 }, async (t) => {
  await withSharedBrowser(t, async ({ origin, cdp, evalJs, waitFrames, waitForSelector }) => {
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
    for (const vp of [{ width: 1280, height: 720 }, { width: 1920, height: 1080 }]) {
      await cdp('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: false })
      await cdp('Page.navigate', { url: origin })
      await waitForSelector('.app-viewport')
      await waitFrames(3)

      for (const theme of ['light', 'dark']) {
        await evalJs(`document.documentElement.setAttribute('data-theme', '${theme}')`)
        await waitFrames(2)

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
        await waitForSelector('.tools-dropdown-menu button')
        await evalJs(`document.querySelector('.tools-dropdown-menu button')?.click()`)
        await waitFrames(2)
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

        // Open Settings Center once per theme toggle
        if (!await evalJs(`Boolean(document.getElementById('railTab-ai-greeting'))`)) {
          await evalJs(`document.getElementById('btnViewSettings')?.click()`)
          await waitForSelector('#railTab-ai-greeting')
          await waitFrames(2)
        }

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
          await evalJs(`document.getElementById('railTab-${pillar}')?.click(); document.getElementById('subTab-${pillar}-${sub}')?.click()`)
          await waitFrames(2)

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
        // Return to studio view for next theme check
        await evalJs(`document.getElementById('btnViewStudio')?.click()`)
        await waitFrames(2)
      }
    }
    assert.deepEqual(allFailures, [])

    // Reuse the SAME Chromium instance for stage.html checks
    for (const vp of [{ width: 1280, height: 720 }, { width: 375, height: 812 }]) {
      await cdp('Emulation.setDeviceMetricsOverride', { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.width < 500 })
      await cdp('Page.navigate', { url: `${origin}/stage.html` })
      await waitForSelector('#stageLanguageRail')
      await waitFrames(2)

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

        veil.hidden = false
        const enChip = rail.querySelector('[data-locale="en-US"]')
        const r1 = enChip.getBoundingClientRect()
        const hitWithVeil = document.elementFromPoint(r1.left + r1.width / 2, r1.top + r1.height / 2)
        const hitVeilOk = Boolean(hitWithVeil && (hitWithVeil === enChip || enChip.contains(hitWithVeil)))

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

        const textButtons = [...document.querySelectorAll('button')]
          .filter((btn) => btn.offsetParent !== null && !btn.classList.contains('stage-lang-chip') && !btn.classList.contains('recommended-prompt-pill'))
          .map((btn) => ({ id: btn.id || btn.className, text: visibleTextOfButton(btn) }))
          .filter((item) => item.text.length > 0)

        const railH = Math.round(railR.height)
        const micR = mic.getBoundingClientRect()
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
})
