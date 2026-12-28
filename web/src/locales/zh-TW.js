// Copyright (c) 2026 HongXian0903
// SPDX-License-Identifier: Apache-2.0

// 繁體中文語言包

export default {
  chat: {
    inputPlaceholderDisconnected: '請先啟動連線...',
    voiceButton: '按住說話',
    voiceButtonContinuous: '繼續聆聽',
    voiceButtonRecording: '鬆開送出',
    voiceButtonRecordingContinuous: '聆聽中（自動送出）',
    voiceButtonInterrupt: '中斷回覆',
    ttsInputPlaceholder: '在這裡輸入想讓數位人朗讀的文字內容...',
    ttsButton: '開始朗讀',
    ttsTitle: '輸入朗讀文字',
    clearHistory: '清空歷史'
  },

  video: {
    connect: '啟動連線',
    recording: '錄製中',
    backendStarting: '後端啟動中...',
    selectAvatarFirst: '請先選擇數位人'
  },

  settings: {
    systemSettings: '系統設定',
    cancel: '取消',
    confirm: '確定',
    confirmTitle: '確認操作',
    confirmMessage: '確定要恢復預設設定嗎？這會清除所有自訂設定。',

    tabs: {
      label: '設定分類'
    },

    avatar: {
      emptyCharacters: '請按「製作新素材」匯入正面短影片。'
    },

    stage: {
      posTl: '左上',
      posTc: '上方中央',
      posTr: '右上',
      posMl: '左側中央',
      posMc: '正中央',
      posMr: '右側中央',
      posBl: '左下',
      posBc: '下方中央',
      posBr: '右下'
    },

    quality: {
      bboxShift: '臉框垂直位移',
      extraMargin: '下巴留白'
    },

    speech: {
      prewarming: '正在驗證並預熱...',
      prewarmProgressLabel: 'STT 模型預熱進度',
      prewarmProgressHint: '正在下載或載入模型；首次預熱依網路與裝置速度可能需要數分鐘。',
      sttApplied: 'STT 已套用，請重新連線'
    }
  },

  notifications: {
    settingsReset: '已恢復預設設定',
    vadSwitched: 'VAD 已更新',
    avatarImported: '人物素材已建立，請到數位人設定檔選用',
    stageSettingsUpdated: '舞台設定已更新。看板視窗立即套用，字幕上限下一輪生效',
    backendReady: '後端已就緒，可以開始連線',
    backendTimeout: '後端啟動逾時，請檢查服務狀態',
    connectSuccess: '連線成功！現在你可以開始和我對話了。',
    connectFailed: '連線失敗，請稍後再試',
    disconnected: '連線已中斷',
    recordStart: '開始錄製',
    recordStartFailed: '錄製失敗',
    recordStop: '錄製已儲存，點下載按鈕取得影片',
    recordSaveFailed: '錄影未儲存，請重新錄製',
    recordStopFailed: '停止錄製時發生錯誤，請確認影片是否已儲存',
    recordInterrupted: '連線已結束，尚未停止的錄製不會保留',
    noRecordFile: '沒有可下載的錄製檔',
    downloading: '開始下載...',
    ttsFailed: '朗讀請求送出失敗',
    connectFirst: '請先啟動連線',
    backendNotReady: '後端尚未完全啟動，請稍候...',
    llmPartialGpu: '本機 LLM 未全部載入 GPU，回覆會明顯變慢；原因見 logs 中 llama-server 啟動訊息',
    selectAvatarFirst: '請先在設定中選擇並套用數位人引擎與角色',
    historyCleared: '對話歷史已清空',
    historyClearFailed: '清空歷史失敗',
    ttsErrorBeforeCommit: '回覆語音還沒開始就失敗，未出聲的文字已移除',
    ttsErrorAfterCommit: '回覆語音中途失敗，只保留已唸出的內容',
    playbackErrorBeforeCommit: '回覆還沒出聲就中斷，未出聲的文字已移除',
    playbackErrorAfterCommit: '回覆播放中途中斷，只保留已唸出的內容',
    pipelineError: '這一輪回覆處理失敗',
    googleCredentialsNotReady: 'Google Cloud TTS 伺服器端憑證尚未就緒，請先完成伺服器憑證設定'
  },

  tooltips: {
    connectDisabled: '後端正在啟動，請稍候...',
    selectAvatarFirst: '請先在設定中套用數位人'
  }
}
