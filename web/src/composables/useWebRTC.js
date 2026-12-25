// Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
// Modified by HongXian0903, 2026. See LICENSE and NOTICE.

// One peer connection carries avatar A/V, the microphone uplink and voice events.
import { canRoleInput } from '../roles/roleState.js'

const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000, 15000]

export function useWebRTC(options = {}) {
  let pc = null
  let eventChannel = null
  let microphoneStream = null
  let sessionIdValue = 0
  let lastEventSequence = 0
  // A connection must never begin transmitting microphone audio by default.
  // The console's microphone control is the explicit user consent boundary.
  let captureRequested = false
  let roleCaptureAllowed = true
  let reconnectTimer = null
  let reconnectAttempt = 0
  let shouldReconnect = false
  let lastStunServer = null
  let startPromise = null
  const boardDisplayReceipts = new Set()
  const { onNotification, onVoiceEvent, onConnectionState, onSessionId, onPlaybackState } = options

  const notifyConnection = (state) => {
    if (onConnectionState) onConnectionState(state)
  }

  const scheduleReconnect = () => {
    if (!shouldReconnect || reconnectTimer) return
    const resumeCapture = captureRequested
    setCaptureEnabled(false)
    captureRequested = resumeCapture
    notifyConnection('reconnecting')
    const attempt = reconnectAttempt++
    reconnectTimer = setTimeout(async () => {
      reconnectTimer = null
      if (!shouldReconnect) return
      try {
        await shareStart(() => startPlayOnce(lastStunServer, captureRequested))
      } catch (error) {
        // One notice per outage; the status chip keeps showing the retries.
        if (attempt === 0 && shouldReconnect && onNotification) {
          onNotification(`語音通道重連失敗，將持續重試：${error.message}`, 'error')
        }
        scheduleReconnect()
      }
    }, RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)])
  }

  const openMicrophone = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('此瀏覽器不支援麥克風存取')
    }
    try {
      return await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1
        }
      })
    } catch (error) {
      if (error?.name === 'OverconstrainedError' || error?.name === 'TypeError') {
        return navigator.mediaDevices.getUserMedia({ audio: true })
      }
      throw error
    }
  }

  const sendControl = (message) => {
    if (!eventChannel || eventChannel.readyState !== 'open') return false
    eventChannel.send(JSON.stringify(message))
    return true
  }

  const getCaptureRequested = () => captureRequested

  // Browsers may refuse sound before the visitor touches the page; the console then
  // offers a button that plays from that click.
  const resumePlayback = async () => {
    const video = document.getElementById('video')
    if (!video?.play) return
    try {
      await video.play()
      if (onPlaybackState) onPlaybackState('playing')
    } catch (error) {
      if (error.name === 'NotAllowedError' && onPlaybackState) onPlaybackState('blocked')
    }
  }

  const setCaptureEnabled = (enabled, { finalize = false } = {}) => {
    captureRequested = Boolean(enabled)
    microphoneStream?.getAudioTracks().forEach((track) => {
      track.enabled = Boolean(enabled) && roleCaptureAllowed
    })
    return sendControl({ type: 'capture', enabled: Boolean(enabled), finalize })
  }

  const interruptVoice = () => {
    setCaptureEnabled(true)
    return sendControl({ type: 'interrupt' })
  }

  const acknowledgeBoardDisplay = ({ turnId, boardId, itemIndex }) => {
    if (!turnId || boardId !== turnId || !Number.isInteger(itemIndex) || itemIndex < 0) {
      return false
    }
    const receiptKey = `${turnId}:${boardId}:${itemIndex}`
    if (boardDisplayReceipts.has(receiptKey)) return true
    const sent = sendControl({
      type: 'board_displayed',
      turn_id: turnId,
      board_id: boardId,
      item_index: itemIndex,
      presenter: 'console'
    })
    if (sent) boardDisplayReceipts.add(receiptKey)
    return sent
  }

  const startPlayOnce = async (stunServer = null, initialCapture = false) => {
    disposeConnection(false)
    lastStunServer = stunServer
    captureRequested = Boolean(initialCapture)
    notifyConnection('preparing')
    lastEventSequence = 0
    roleCaptureAllowed = true

    const configuration = { iceServers: [] }
    if (stunServer) configuration.iceServers.push({ urls: stunServer })
    pc = new RTCPeerConnection(configuration)

    const remoteStream = new MediaStream()
    const video = document.getElementById('video')
    if (video) video.srcObject = remoteStream
    pc.ontrack = (event) => {
      if (!remoteStream.getTracks().some((track) => track.id === event.track.id)) {
        remoteStream.addTrack(event.track)
      }
      resumePlayback()
    }

    pc.onconnectionstatechange = () => {
      const state = pc?.connectionState || 'closed'
      if (state === 'connected') reconnectAttempt = 0
      notifyConnection(state)
      if (state === 'failed' || state === 'disconnected') scheduleReconnect()
    }
    pc.oniceconnectionstatechange = () => {
      if (pc?.iceConnectionState === 'failed') scheduleReconnect()
    }

    eventChannel = pc.createDataChannel('voice-events', { ordered: true })
    eventChannel.onopen = () => {
      sendControl({
        type: 'capture',
        enabled: Boolean(microphoneStream) && captureRequested
      })
    }
    eventChannel.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data)
        if (!Number.isFinite(message.seq) || message.seq <= lastEventSequence) return
        lastEventSequence = message.seq
        if (message.type === 'role_state') {
          roleCaptureAllowed = canRoleInput(message, 'console')
          microphoneStream?.getAudioTracks().forEach(track => {
            track.enabled = captureRequested && roleCaptureAllowed
          })
        }
        if (onVoiceEvent) onVoiceEvent(message)
      } catch (error) {
        console.warn('Ignored invalid voice event', error)
      }
    }
    eventChannel.onclose = () => {
      scheduleReconnect()
    }
    eventChannel.onerror = () => {
      scheduleReconnect()
    }

    try {
      microphoneStream = await openMicrophone()
      pc.addTrack(microphoneStream.getAudioTracks()[0], microphoneStream)
      microphoneStream.getAudioTracks()[0].enabled = captureRequested
    } catch (error) {
      microphoneStream = null
      pc.addTransceiver('audio', { direction: 'recvonly' })
      if (onNotification) {
        onNotification(`麥克風無法使用，已切換為文字對話：${error.message}`, 'warning')
      }
      notifyConnection('text_only')
    }
    pc.addTransceiver('video', { direction: 'recvonly' })

    try {
      const offer = await pc.createOffer()
      await pc.setLocalDescription(offer)
      const response = await fetch('/offer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          client_role: 'console',
          sdp: pc.localDescription.sdp,
          type: pc.localDescription.type
        })
      })
      if (!response.ok) {
        let message = `HTTP ${response.status}: ${response.statusText}`
        try {
          const payload = await response.json()
          message = payload.msg || message
        } catch (_) {
          // Keep the HTTP fallback.
        }
        throw new Error(message)
      }
      const data = await response.json()
      sessionIdValue = data.sessionid
      if (onSessionId) onSessionId(sessionIdValue)
      const sessionInput = document.getElementById('sessionid')
      if (sessionInput) sessionInput.value = data.sessionid
      await pc.setRemoteDescription(new RTCSessionDescription({
        sdp: data.sdp,
        type: data.type
      }))
      return sessionIdValue
    } catch (error) {
      disposeConnection(false)
      throw error
    }
  }

  // The user's own connect: it replaces a scheduled retry, and its failure ends retrying.
  const startPlay = (stunServer = null, initialCapture = false) => shareStart(async () => {
    clearReconnect()
    shouldReconnect = true
    try {
      return await startPlayOnce(stunServer, initialCapture)
    } catch (error) {
      if (shouldReconnect && onNotification) onNotification(`WebRTC 連線失敗：${error.message}`, 'error')
      stopPlay()
      throw error
    }
  })

  function shareStart(start) {
    if (startPromise) return startPromise
    const pending = start()
    startPromise = pending
    const clearPending = () => {
      if (startPromise === pending) startPromise = null
    }
    pending.then(clearPending, clearPending)
    return pending
  }

  function clearReconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer)
    reconnectTimer = null
    reconnectAttempt = 0
  }

  function disposeConnection(manual = true) {
    if (manual) {
      shouldReconnect = false
      clearReconnect()
    }
    if (eventChannel) {
      eventChannel.onclose = null
      eventChannel.onerror = null
      eventChannel.close()
    }
    eventChannel = null
    if (pc) {
      pc.close()
      pc = null
    }
    microphoneStream?.getTracks().forEach((track) => track.stop())
    microphoneStream = null
    sessionIdValue = 0
    const video = document.getElementById('video')
    if (video) video.srcObject = null
    if (onPlaybackState) onPlaybackState('idle')
    notifyConnection('closed')
  }

  function stopPlay() {
    disposeConnection(true)
  }

  return {
    startPlay,
    stopPlay,
    resumePlayback,
    setCaptureEnabled,
    getCaptureRequested,
    interruptVoice,
    acknowledgeBoardDisplay,
  }
}
