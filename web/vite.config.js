import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import fs from 'node:fs'
import path from 'node:path'
import yaml from 'js-yaml'

const fromHere = (...parts) => path.resolve(__dirname, ...parts)

// The dev server follows the backend's own configuration file. CONFIG_FILE is an
// absolute path (from the start scripts) or a name under config/. Production is the
// built web/dist served by the backend; this server is for development only.
function appSettings() {
  const file = fromHere('../config', process.env.CONFIG_FILE || 'config.yaml')
  try {
    return yaml.load(fs.readFileSync(file, 'utf8'))?.app ?? {}
  } catch (error) {
    console.warn(`⚠️  無法讀取設定檔，使用預設值：${error.message}`)
    return {}
  }
}

function certificate() {
  const read = (name) => fs.readFileSync(fromHere('../ssl_certs', name))
  return { key: read('localhost.key'), cert: read('localhost.crt') }
}

export default defineConfig(({ command }) => {
  const app = appSettings()
  const secure = app.ssl === true
  const server = {
    host: app.web?.host || '127.0.0.1',
    port: app.web?.port || 3000,
    proxy: {
      // Every aiohttp route; a missing one would reach Vite itself and answer 404.
      '^/(health|human|record|offer|interrupt_talk|download|clear_history|api)(/|$)': {
        target: `${secure ? 'https' : 'http'}://localhost:${app.listenport || 8010}`,
        // Keep the browser's Host so the backend's Origin check sees one origin.
        changeOrigin: false,
        secure: false
      }
    }
  }
  if (command === 'serve' && secure) server.https = certificate()

  return {
    plugins: [vue()],
    server,
    build: {
      rollupOptions: {
        input: { console: fromHere('index.html'), stage: fromHere('stage.html') },
        output: {
          // Split third-party JS out of the console entry so it stays under the
          // 500 kB warning. CSS is left alone to keep the stylesheet cascade order unchanged.
          manualChunks(id) {
            if (!id.includes('/node_modules/') || !/\.[cm]?js$/.test(id)) return
            if (/\/node_modules\/(@vue|vue)\//.test(id)) return 'vendor'
            if (/\/node_modules\/(dompurify|marked)\//.test(id)) return 'markdown'
          }
        }
      }
    }
  }
})
