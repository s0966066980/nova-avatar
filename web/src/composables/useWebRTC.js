// Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
// Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

// One peer connection carries avatar A/V, the microphone uplink and voice events.
import { t } from './useI18n.js'
import { canRoleInput } from '../roles/roleState.js'
import { postJson } from '../api.js'

const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000, 8000, 15000]
const MICROPHONE = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }

const videoElement = () => document.getElementById('video')
const noop = () => {}

export function useWebRTC({
  onNotification = noop,
  onVoiceEvent = noop,
  onConnectionState = noop,
  onSessionId = noop,
  onPlaybackState = noop
} = {}) {
  let pc = null
  let eventChannel = null
  let microphoneStream = null
  let lastEventSequence = 0
  // A connection must never begin transmitting microphone audio by default.
  // The console's microphone control is the explicit user consent boundary.
  let captureRequested = false
  let roleCaptureAllowed = true
  let reconnectTimer = null
  let reconnectAttempt = 0
  let shouldReconnect = false
  let startPromise = null
  const boardDisplayReceipts = new Set()

  const scheduleReconnect = () => {
    if (!shouldReconnect || reconnectTimer) return
    const resumeCapture = captureRequested
    setCaptureEnabled(false)
    captureRequested = resumeCapture
    onConnectionState('reconnecting')
    const attempt = reconnectAttempt++
    reconnectTimer = setTimeout(async () => {
      reconnectTimer = null
      if (!shouldReconnect) return
      try {
        await shareStart(() => startPlayOnce(captureRequested))
      } catch (error) {
        // One notice per outage; the status chip keeps showing the retries.
        if (attempt === 0 && shouldReconnect) {
          onNotification(t('語音通道重連失敗，將持續重試：{0}', error.message), 'error')
        }
        scheduleReconnect()
      }
    }, RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)])
  }

  const openMicrophone = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error(t('此瀏覽器不支援麥克風存取'))
    }
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: MICROPHONE })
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
    const video = videoElement()
    if (!video?.play) return
    try {
      await video.play()
      onPlaybackState('playing')
    } catch (error) {
      if (error.name === 'NotAllowedError') onPlaybackState('blocked')
    }
  }

  const gateMicrophone = () => {
    microphoneStream?.getAudioTracks().forEach((track) => {
      track.enabled = captureRequested && roleCaptureAllowed
    })
  }

  const setCaptureEnabled = (enabled, { finalize = false } = {}) => {
    captureRequested = Boolean(enabled)
    gateMicrophone()
    return sendControl({ type: 'capture', enabled: captureRequested, finalize })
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

  const listenForVoiceEvents = (channel) => {
    channel.onopen = () => {
      sendControl({ type: 'capture', enabled: Boolean(microphoneStream) && captureRequested })
    }
    channel.onmessage = ({ data }) => {
      try {
        const message = JSON.parse(data)
        if (!Number.isFinite(message.seq) || message.seq <= lastEventSequence) return
        lastEventSequence = message.seq
        if (message.type === 'role_state') {
          roleCaptureAllowed = canRoleInput(message, 'console')
          gateMicrophone()
        }
        onVoiceEvent(message)
      } catch (error) {
        console.warn('Ignored invalid voice event', error)
      }
    }
    channel.onclose = scheduleReconnect
    channel.onerror = scheduleReconnect
  }

  const playIncomingMedia = (peer) => {
    const incoming = new MediaStream()
    const video = videoElement()
    if (video) video.srcObject = incoming
    peer.ontrack = ({ track }) => {
      if (!incoming.getTracks().some(({ id }) => id === track.id)) incoming.addTrack(track)
      resumePlayback()
    }
  }

  // Without a microphone the page still hears the avatar and can type.
  const addMicrophone = async (peer) => {
    try {
      microphoneStream = await openMicrophone()
      const [track] = microphoneStream.getAudioTracks()
      peer.addTrack(track, microphoneStream)
      gateMicrophone()
    } catch (error) {
      microphoneStream = null
      peer.addTransceiver('audio', { direction: 'recvonly' })
      onNotification(t('麥克風無法使用，已切換為文字對話：{0}', error.message), 'warning')
      onConnectionState('text_only')
    }
  }

  // Send this page's offer and apply the backend's answer; resolves the session id.
  const negotiate = async (peer) => {
    await peer.setLocalDescription(await peer.createOffer())
    const { sdp, type } = peer.localDescription
    const answer = await postJson('/offer', { client_role: 'console', sdp, type })
    onSessionId(answer.sessionid)
    const field = document.getElementById('sessionid')
    if (field) field.value = answer.sessionid
    await peer.setRemoteDescription(new RTCSessionDescription({ sdp: answer.sdp, type: answer.type }))
    return answer.sessionid
  }

  const startPlayOnce = async (initialCapture = false) => {
    disposeConnection(false)
    captureRequested = Boolean(initialCapture)
    onConnectionState('preparing')
    lastEventSequence = 0
    roleCaptureAllowed = true

    const peer = pc = new RTCPeerConnection({ iceServers: [] })
    playIncomingMedia(peer)
    peer.onconnectionstatechange = () => {
      const state = pc?.connectionState || 'closed'
      if (state === 'connected') reconnectAttempt = 0
      onConnectionState(state)
      if (state === 'failed' || state === 'disconnected') scheduleReconnect()
    }
    peer.oniceconnectionstatechange = () => {
      if (pc?.iceConnectionState === 'failed') scheduleReconnect()
    }
    eventChannel = peer.createDataChannel('voice-events', { ordered: true })
    listenForVoiceEvents(eventChannel)
    await addMicrophone(peer)
    try {
      peer.addTransceiver('video', { direction: 'recvonly' })
      return await negotiate(peer)
    } catch (error) {
      disposeConnection(false)
      throw error
    }
  }

  // The user's own connect: it replaces a scheduled retry, and its failure ends retrying.
  const startPlay = () => shareStart(async () => {
    clearReconnect()
    shouldReconnect = true
    try {
      return await startPlayOnce()
    } catch (error) {
      if (shouldReconnect) onNotification(t('WebRTC 連線失敗：{0}', error.message), 'error')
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
    const video = videoElement()
    if (video) video.srcObject = null
    onPlaybackState('idle')
    onConnectionState('closed')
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
