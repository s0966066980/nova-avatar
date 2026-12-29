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
    enableSound: '啟用聲音',
    enableSoundHint: '瀏覽器已暫停語音播放，點擊以啟用聲音',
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
    llm: {
      title: '對話模型',
      provider: '對話後端',
      providerDesc: '選擇 Ollama 或本機 llama.cpp（GGUF）。套用後立即用於對話。',
      model: '目前模型',
      manualPlaceholder: '例如 qwen3.5:4b',
      ggufPlaceholder: '例如 LFM2.5-2.6B-Q4_K_M',
      responseLength: '回覆字數',
      responseLengthDesc: '每次回答必須在這個字數內把話說完，而不是寫到上限再切斷。可設定 20–2000 字。',
      boardMaxItems: '看板項目上限'
    },
    avatar: {
      emptyCharacters: '這個引擎還沒有可用角色。可在下方匯入閉嘴正面短影片來製作。'
    },
    videoOutput: {
      title: '數字人輸出解析度',
      hint: '選擇輸出高度，寬度依素材比例計算。較低解析度可減少影音卡頓；儲存後重新連線生效。',
      original: '原始解析度',
      dimensions: '輸出尺寸：',
      keepRatio: '保持素材比例，不放大原始影像。',
      apply: '儲存解析度',
      saved: '解析度已儲存，下一次連線生效。',
      savedReconnect: '解析度已儲存，請中斷並重新啟動連線以套用。'
    },
    stage: {
      title: '舞台字幕',
      desc: '設定數字人舞台保留的最新回覆片段。這不會改變模型生成的回覆長度。',
      captionMaxChars: '字幕顯示上限',
      captionMaxCharsDesc: '以使用者感知的字元計算，超過時移除最早的完整片段；設定從下一輪對話生效。',
      captionMaxCharsRange: '請輸入 20 到 2000 之間的整數。',
      unit: '字',
      apply: '套用舞台設定',
      applying: '正在儲存舞台設定...',
      boardTitle: '浮動看板視窗',
      boardDesc: '看板疊在數字人影像上。樣式、大小、透明度與位置按下套用後立即出現在舞台。',
      boardPreview: '在舞台預覽看板',
      boardPreviewDesc: '套用後在舞台顯示範例窗，用來對位置、大小與透明度。沒有本輪看板時才顯示範例。',
      boardStyle: '視窗樣式',
      boardStyleDesc: '三種視窗外觀套用在目前舞台。',
      styleGlass: '毛玻璃視窗',
      styleGlassDesc: '與舞台字幕相同的霧面玻璃。',
      styleSlate: '場記板',
      styleSlateDesc: '直角、左側色條、對比編號。',
      styleCue: '廣播字卡',
      styleCueDesc: '弱外框，每一項獨立卡片。',
      boardWidth: '寬度',
      boardHeight: '高度',
      boardTransparency: '背景透明度',
      boardTransparencyDesc: '0% 不透明，100% 只留文字。文字本身不變淡。',
      boardPosition: '顯示位置',
      boardPositionDesc: '九宮格對齊影像內位置，不含底部字幕帶。',
      boardX: '左右',
      boardY: '上下',
      posTl: '左上',
      posTc: '上方中央',
      posTr: '右上',
      posMl: '左側中央',
      posMc: '正中央',
      posMr: '右側中央',
      posBl: '左下',
      posBc: '下方中央',
      posBr: '右下',
      micTitle: '舞台麥克風',
      micDesc: '收音按鈕疊在數字人影像上，位置與看板一樣由控制台套用到舞台。',
      micPosition: '麥克風位置',
      micPositionDesc: '九宮格對齊舞台畫面。預設在嘴巴下方，避免擋住對嘴。',
      micX: '麥克風左右',
      micY: '麥克風上下',
      layoutPreview: '舞台對照',
      layoutPreviewDesc: '看板與麥克風在 9:16 舞台上的相對位置，套用後與獨立舞台一致。'
    },
    quality: {
      mouthSharpen: '嘴型邊緣銳化',
      pasteInterpolation: '貼回插值演算法',
      bboxShift: '臉框垂直位移',
      extraMargin: '下巴留白',
      rebuildHint: '臉框位移、下巴留白與遮罩只在「開始製作角色」時寫入素材。已有角色請重新匯入影片。'
    },
    speech: {
      prewarming: '正在驗證並預熱...',
      prewarmProgressLabel: 'STT 模型預熱進度',
      prewarmProgressHint: '正在下載或載入模型；首次預熱依網路與裝置速度可能需要數分鐘。'
    }
  },
  notifications: {
    settingsSaved: '設定已儲存',
    settingsReset: '已恢復預設設定',
    backendReady: '後端已就緒，可以開始連線',
    backendTimeout: '後端啟動逾時，請檢查服務狀態',
    connectSuccess: '連線成功！現在你可以開始和我對話了。',
    connectFailed: '連線失敗，請稍後再試',
    disconnected: '連線已中斷',
    recordStart: '開始錄製',
    recordStartFailed: '錄製失敗',
    recordStop: '錄製已儲存，點下載按鈕取得影片',
    recordStopSimple: '錄製已儲存',
    recordStopFailed: '停止錄製失敗',
    noRecordFile: '沒有可下載的錄製檔',
    downloading: '開始下載...',
    ttsFailed: '朗讀請求送出失敗',
    connectFirst: '請先啟動連線',
    backendNotReady: '後端尚未完全啟動，請稍候...',
    selectAvatarFirst: '請先在設定中選擇並套用數位人引擎與角色',
    historyCleared: '對話歷史已清空',
    historyClearFailed: '清空歷史失敗',
    ttsErrorBeforeCommit: '回覆語音還沒開始就失敗，未出聲的文字已移除',
    ttsErrorAfterCommit: '回覆語音中途失敗，只保留已唸出的內容',
    playbackErrorBeforeCommit: '回覆還沒出聲就中斷，未出聲的文字已移除',
    playbackErrorAfterCommit: '回覆播放中途中斷，只保留已唸出的內容',
    pipelineError: '這一輪回覆處理失敗',
    llmRateLimit: '雲端 LLM 免費額度或請求頻率已達上限（429），請稍候再試或切換至本機模型',
    llmAuthError: '雲端 LLM API 金鑰無效或無權限（401/403），請檢查伺服器端 config/llm.env',
    llmModelNotFound: '找不到指定的雲端 LLM 模型或端點路徑（404），請於控制台重新確認模型 ID'
  },
  tooltips: {
    connectDisabled: '後端正在啟動，請稍候...',
    selectAvatarFirst: '請先在設定中套用數位人'
  }
}
