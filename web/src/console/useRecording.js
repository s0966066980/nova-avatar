// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0
// Derived from Kedreamix/Linly-Talker-Stream (Apache-2.0); split out of web/src/App.vue.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.
import { ref, watch } from 'vue'
import { downloadMedia } from '../mediaDownload.js'

// Server-side recording of the current session plus download of the last file.
export function useRecording({ sessionId, showNotification, t }) {
  const isRecording = ref(false)
  const lastRecordFile = ref(null)  // 最後一次錄製的檔案資訊

  // The server discards an unfinished recording when its session ends.
  watch(sessionId, () => {
    if (!isRecording.value) return
    isRecording.value = false
    showNotification(t('notifications.recordInterrupted'), 'warning')
  })

  const startRecord = async () => {
    if (!sessionId.value) {
      console.error('無法錄製：sessionId 為空')
      showNotification(t('notifications.connectFirst'), 'warning')
      return
    }

    console.log('🔴 開始錄製，sessionId:', sessionId.value)

    try {
      const response = await fetch('/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          type: 'start_record',
          sessionid: sessionId.value
        })
      })

      console.log('錄製請求響應狀態:', response.status)

      if (response.ok) {
        const data = await response.json()
        console.log('錄製開始成功:', data)
        isRecording.value = true
        showNotification(t('notifications.recordStart'), 'success')
      } else {
        const errorText = await response.text()
        console.error('錄製開始失敗:', response.status, errorText)
        showNotification(`${t('notifications.recordStartFailed')}: ${response.status}`, 'error')
      }
    } catch (error) {
      console.error('Failed to start recording:', error)
      showNotification(`${t('notifications.recordStartFailed')}: ${error.message}`, 'error')
    }
  }

  const stopRecord = async () => {
    if (!sessionId.value) {
      console.error('無法停止錄製：sessionId 為空')
      return
    }

    console.log('⏹️ 停止錄製，sessionId:', sessionId.value)

    try {
      const response = await fetch('/record', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          type: 'end_record',
          sessionid: sessionId.value
        })
      })

      console.log('停止錄製響應狀態:', response.status)

      if (response.ok) {
        const data = await response.json()
        console.log('錄製停止成功:', data)
        isRecording.value = false

        // 儲存檔案資訊
        if (data.filename) {
          lastRecordFile.value = {
            filename: data.filename,
            filepath: data.filepath
          }
          showNotification(t('notifications.recordStop'), 'success')
        } else {
          showNotification(t('notifications.recordStopSimple'), 'success')
        }
      } else {
        const errorText = await response.text()
        console.error('停止錄製失敗:', response.status, errorText)
        showNotification(`${t('notifications.recordStopFailed')}: ${response.status}`, 'error')
      }
    } catch (error) {
      console.error('Failed to stop recording:', error)
      showNotification(`${t('notifications.recordStopFailed')}: ${error.message}`, 'error')
    }
  }

  const downloadRecord = async () => {
    if (!lastRecordFile.value) {
      showNotification(t('notifications.noRecordFile'), 'warning')
      return
    }

    const downloadUrl = lastRecordFile.value.url || `/download/${lastRecordFile.value.filename}`
    try {
      showNotification(t('notifications.downloading'), 'info')
      await downloadMedia(downloadUrl, lastRecordFile.value.filename)
    } catch (error) { showNotification(error.message, 'error') }
  }

  return { isRecording, lastRecordFile, startRecord, stopRecord, downloadRecord }
}
