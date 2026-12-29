// Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// English language pack
export default {
  chat: {
    inputPlaceholderDisconnected: 'Please connect first...',
    voiceButton: 'Hold to Talk',
    voiceButtonContinuous: 'Resume listening',
    voiceButtonRecording: 'Release to Send',
    voiceButtonRecordingContinuous: 'Listening (auto-send)',
    voiceButtonInterrupt: 'Interrupt reply',
    ttsInputPlaceholder: 'Enter text for the digital human to read aloud...',
    ttsButton: 'Start Reading',
    ttsTitle: 'Input Text to Read',
    clearHistory: 'Clear history'
  },
  video: {
    enableSound: 'Enable sound',
    enableSoundHint: 'The browser paused voice playback. Click to enable sound.',
    connect: 'Start Connection',
    recording: 'Recording',
    backendStarting: 'Backend Starting...',
    selectAvatarFirst: 'Choose a digital human first'
  },
  settings: {
    systemSettings: 'System Settings',
    cancel: 'Cancel',
    confirm: 'OK',
    confirmTitle: 'Confirm',
    confirmMessage: 'Are you sure you want to reset to default settings? This will clear all custom configurations.',
    tabs: {
      label: 'Settings categories'
    },
    llm: {
      title: 'Chat model',
      provider: 'Chat backend',
      providerDesc: 'Choose Ollama or local llama.cpp (GGUF). The change applies immediately.',
      model: 'Current model',
      manualPlaceholder: 'e.g. qwen3.5:4b',
      ggufPlaceholder: 'e.g. LFM2.5-2.6B-Q4_K_M',
      responseLength: 'Response length',
      responseLengthDesc: 'Each reply must finish a complete answer within this many characters, not generate extra text and then cut it off. Enter 20–2000 characters.',
      boardMaxItems: 'Maximum board items'
    },
    avatar: {
      emptyCharacters: 'No characters for this engine yet. Import a silent front-facing video below to create one.'
    },
    videoOutput: {
      title: 'Avatar output resolution',
      hint: 'Choose the output height; width follows the source aspect ratio. Lower resolution reduces playback load. Save and reconnect to apply.',
      original: 'Original resolution',
      dimensions: 'Output size:',
      keepRatio: 'Preserves source aspect ratio without upscaling.',
      apply: 'Save resolution',
      saved: 'Resolution saved for the next connection.',
      savedReconnect: 'Resolution saved. Disconnect and start the connection again to apply.'
    },
    stage: {
      title: 'Stage captions',
      desc: 'Keep a rolling window of the latest reply fragments on the digital human stage. This does not change model output length.',
      captionMaxChars: 'Caption display limit',
      captionMaxCharsDesc: 'Counts user-perceived characters. The oldest complete fragment is removed when the limit is exceeded; applies from the next turn.',
      captionMaxCharsRange: 'Enter a whole number from 20 to 2000.',
      unit: 'characters',
      apply: 'Apply stage settings',
      applying: 'Saving stage settings...',
      boardTitle: 'Floating answer board',
      boardDesc: 'The board overlays the digital-human image. Style, size, opacity, and position apply to the live stage immediately.',
      boardPreview: 'Preview board on stage',
      boardPreviewDesc: 'After apply, the stage shows a sample window for position, size, and opacity. Sample only appears when there is no live board.',
      boardStyle: 'Window style',
      boardStyleDesc: 'Choose one of three window looks for the current stage.',
      styleGlass: 'Frosted glass',
      styleGlassDesc: 'Same frosted panel as the captions.',
      styleSlate: 'Call sheet',
      styleSlateDesc: 'Square corners, gold edge, high-contrast numbers.',
      styleCue: 'Broadcast cards',
      styleCueDesc: 'Soft frame with one card per item.',
      boardWidth: 'Width',
      boardHeight: 'Height',
      boardTransparency: 'Background transparency',
      boardTransparencyDesc: '0% solid, 100% text only. The text itself stays opaque.',
      boardPosition: 'Position',
      boardPositionDesc: 'Nine-cell alignment inside the image, above the caption band.',
      boardX: 'Horizontal',
      boardY: 'Vertical',
      posTl: 'Top left',
      posTc: 'Top center',
      posTr: 'Top right',
      posMl: 'Middle left',
      posMc: 'Center',
      posMr: 'Middle right',
      posBl: 'Bottom left',
      posBc: 'Bottom center',
      posBr: 'Bottom right',
      micTitle: 'Stage microphone',
      micDesc: 'The capture button overlays the digital-human image. Console settings apply to the live stage, same as the board.',
      micPosition: 'Microphone position',
      micPositionDesc: 'Nine-cell alignment on the stage. Default sits below the mouth so it does not cover lip-sync.',
      micX: 'Microphone horizontal',
      micY: 'Microphone vertical',
      layoutPreview: 'Stage preview',
      layoutPreviewDesc: 'Relative board and microphone placement on the 9:16 stage. Apply to match the live stage.'
    },
    quality: {
      mouthSharpen: 'Mouth edge sharpening',
      pasteInterpolation: 'Paste interpolation method',
      bboxShift: 'Face-box vertical shift',
      extraMargin: 'Chin padding',
      rebuildHint: 'Box shift, chin padding and the mask are written when you create a character. Rebuild from video to apply them to an existing one.'
    },
    speech: {
      prewarming: 'Validating and prewarming...',
      prewarmProgressLabel: 'STT model prewarm progress',
      prewarmProgressHint: 'Downloading or loading the model. The first prewarm may take several minutes depending on your network and device.'
    }
  },
  notifications: {
    settingsSaved: 'Settings saved',
    settingsReset: 'Reset to default settings',
    backendReady: 'Backend is ready, you can start connecting',
    backendTimeout: 'Backend startup timeout, please check service status',
    connectSuccess: 'Connected successfully! You can now start chatting with me.',
    connectFailed: 'Connection failed, please try again later',
    disconnected: 'Connection closed',
    recordStart: 'Recording started',
    recordStartFailed: 'Recording failed',
    recordStop: 'Recording saved, click download button to get the video',
    recordStopSimple: 'Recording saved',
    recordStopFailed: 'Failed to stop recording',
    noRecordFile: 'No recording file available',
    downloading: 'Starting download...',
    ttsFailed: 'Failed to send TTS request',
    connectFirst: 'Please connect first',
    backendNotReady: 'Backend is not fully started, please wait...',
    selectAvatarFirst: 'Choose and apply a digital human engine and character in Settings first',
    historyCleared: 'Chat history cleared',
    historyClearFailed: 'Failed to clear history',
    ttsErrorBeforeCommit: 'Reply speech failed before any audio; unspoken text was removed',
    ttsErrorAfterCommit: 'Reply speech failed mid-turn; only spoken text was kept',
    playbackErrorBeforeCommit: 'Playback stopped before any audio; unspoken text was removed',
    playbackErrorAfterCommit: 'Playback stopped mid-turn; only spoken text was kept',
    pipelineError: 'This reply turn failed',
    llmRateLimit: 'Cloud LLM rate limit or free-tier quota reached (429). Retry shortly or switch back to a local model.',
    llmAuthError: 'Cloud LLM API key is invalid or unauthorized (401/403). Check server-side config/llm.env.',
    llmModelNotFound: 'Configured cloud LLM model or endpoint was not found (404). Verify the model ID in Settings.'
  },
  tooltips: {
    connectDisabled: 'Backend is starting, please wait...',
    selectAvatarFirst: 'Apply a digital human in Settings first'
  }
}
