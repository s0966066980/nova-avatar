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

    avatar: {
      emptyCharacters: 'Select Create new material to import a front-facing video.'
    },

    stage: {
      posTl: 'Top left',
      posTc: 'Top center',
      posTr: 'Top right',
      posMl: 'Middle left',
      posMc: 'Center',
      posMr: 'Middle right',
      posBl: 'Bottom left',
      posBc: 'Bottom center',
      posBr: 'Bottom right'
    },

    quality: {
      bboxShift: 'Face-box vertical shift',
      extraMargin: 'Chin padding'
    },

    speech: {
      prewarming: 'Validating and prewarming...',
      prewarmProgressLabel: 'STT model prewarm progress',
      prewarmProgressHint: 'Downloading or loading the model. The first prewarm may take several minutes depending on your network and device.',
      sttApplied: 'STT applied; reconnect when ready'
    }
  },

  notifications: {
    settingsReset: 'Reset to default settings',
    vadSwitched: 'VAD updated',
    avatarImported: 'Avatar created. Select it in a profile',
    stageSettingsUpdated: 'Stage settings updated. The board window applies now; caption limit applies on the next turn',
    backendReady: 'Backend is ready, you can start connecting',
    backendTimeout: 'Backend startup timeout, please check service status',
    connectSuccess: 'Connected successfully! You can now start chatting with me.',
    connectFailed: 'Connection failed, please try again later',
    disconnected: 'Connection closed',
    recordStart: 'Recording started',
    recordStartFailed: 'Recording failed',
    recordStop: 'Recording saved, click download button to get the video',
    recordSaveFailed: 'Recording was not saved. Please try again.',
    recordStopFailed: 'Recording stopped with an error. Check whether the video was saved',
    recordInterrupted: 'The connection ended; the unfinished recording was discarded',
    noRecordFile: 'No recording file available',
    downloading: 'Starting download...',
    ttsFailed: 'Failed to send TTS request',
    connectFirst: 'Please connect first',
    backendNotReady: 'Backend is not fully started, please wait...',
    llmPartialGpu: 'The local LLM is not fully on the GPU, so replies will be much slower; see the llama-server startup messages in logs',
    selectAvatarFirst: 'Choose and apply a digital human engine and character in Settings first',
    historyCleared: 'Chat history cleared',
    historyClearFailed: 'Failed to clear history',
    ttsErrorBeforeCommit: 'Reply speech failed before any audio; unspoken text was removed',
    ttsErrorAfterCommit: 'Reply speech failed mid-turn; only spoken text was kept',
    playbackErrorBeforeCommit: 'Playback stopped before any audio; unspoken text was removed',
    playbackErrorAfterCommit: 'Playback stopped mid-turn; only spoken text was kept',
    pipelineError: 'This reply turn failed',
    googleCredentialsNotReady: 'Google Cloud TTS server-side credentials are not ready. Configure server credentials first.'
  },

  tooltips: {
    connectDisabled: 'Backend is starting, please wait...',
    selectAvatarFirst: 'Apply a digital human in Settings first'
  }
}
