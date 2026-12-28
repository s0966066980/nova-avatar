// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { t } from '../composables/useI18n.js'
import { ref, watch } from 'vue'
import { downloadMedia } from '../mediaDownload.js'

// Server-side recording of the current session plus download of the last file.
export function useRecording({ sessionId, showNotification }) {
  const isRecording = ref(false)
  const lastRecordFile = ref(null)  // 最後一次錄製的檔案資訊

  let pending = null

  // Old responses must never change the state of a reconnected console.
  watch(sessionId, () => {
    pending = null
    if (!isRecording.value) return
    isRecording.value = false
    showNotification(t('連線已結束，尚未停止的錄製不會保留'), 'warning')
  }, { flush: 'sync' })

  async function record(start) {
    if (!sessionId.value) {
      showNotification(t('請先啟動連線'), 'warning')
      return
    }
    if (pending) return
    const request = Symbol()
    pending = request
    const failure = start ? '錄製失敗' : '停止錄製時發生錯誤，請確認影片是否已儲存'
    try {
      const response = await fetch('/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: start ? 'start_record' : 'end_record', sessionid: sessionId.value })
      })
      if (!response.ok) {
        if (!start && pending === request) isRecording.value = false
        throw Error(String(response.status))
      }
      const data = await response.json()
      if (pending !== request) return
      if (data.code && data.code !== 0) {
        if (!start) isRecording.value = false
        throw Error(t(data.msg) || String(data.code))
      }
      isRecording.value = start
      if (start) {
        showNotification(t('開始錄製'), 'success')
      } else if (data.filename) {
        lastRecordFile.value = { filename: data.filename, filepath: data.filepath }
        showNotification(t('錄製已儲存，點下載按鈕取得影片'), 'success')
      } else {
        showNotification(t('錄影未儲存，請重新錄製'), 'error')
      }
    } catch (error) {
      if (pending !== request) return
      showNotification(`${t(failure)}: ${error.message}`, 'error')
    } finally {
      if (pending === request) pending = null
    }
  }

  const startRecord = () => record(true)
  const stopRecord = () => record(false)

  const downloadRecord = async () => {
    if (!lastRecordFile.value) {
      showNotification(t('沒有可下載的錄製檔'), 'warning')
      return
    }

    const downloadUrl = lastRecordFile.value.url || `/download/${lastRecordFile.value.filename}`
    try {
      showNotification(t('開始下載...'), 'info')
      await downloadMedia(downloadUrl, lastRecordFile.value.filename)
    } catch (error) { showNotification(error.message, 'error') }
  }

  return { isRecording, lastRecordFile, startRecord, stopRecord, downloadRecord }
}
