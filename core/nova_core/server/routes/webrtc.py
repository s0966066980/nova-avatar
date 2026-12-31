# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""Open one page's WebRTC session, and release everything it holds when it ends."""
from __future__ import annotations

import asyncio
import secrets
from typing import Any, Optional

from aiohttp import web
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from aiortc.rtcrtpsender import RTCRtpSender

from nova_contracts.avatar import AvatarService
from nova_contracts.llm import SessionRef
from nova_core.server.presentation import SessionPresentation
from nova_core.server.speaking_avatar import SpeakingAvatar
from nova_core.server.state import state
from nova_core.server.voice_session import VoiceTurnSession
from nova_core.server.webrtc_player import HumanPlayer
from nova_core.utils.logging import logger

# A page that vanishes before ICE completes never reaches "failed": aioice keeps
# waiting for more candidates. Longer than the stage page's own 25 s watchdog.
CONNECT_TIMEOUT_SECONDS = 30.0
CLIENT_ROLES = ("console", "stage")
VIDEO_CODECS = ("H264", "VP8", "rtx")


def build_speaking_avatar(config, model, avatar_data, sessionid, *, avatars: AvatarService):
    """Build the session's renderer, then the TTS channel that feeds it (ADR 0027)."""
    return SpeakingAvatar(avatars.create_renderer(config, model, avatar_data, sessionid), speech=state.tts_runtime)


class _Refused(Exception):
    """The page may not connect now; it is shown the reason."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.status = status


def _check_available(roles: Any, client_role: str) -> None:
    """Refuse while nothing can answer, something is being switched, or every place is taken."""
    if not getattr(state, "model_ready", False) or state.model is None or state.avatar is None:
        raise _Refused("請先在設定中選擇並套用數字人引擎與角色", 409)
    if state.switching or state.settings_applying:
        raise _Refused("設定正在套用，請稍後連線", 409)
    if roles is not None and (roles.phase == "transition" or roles._apply_waiting):
        raise _Refused("角色正在切換，請稍後連線", 409)
    places = 1 if roles is not None and roles.enabled else max(1, int(getattr(state.config.app, "max_session", 1)))
    if state.count_sessions(client_role) >= places:
        raise _Refused(f"{client_role} WebRTC 會話數已達上限，請先關閉同類頁面", 429)


def _new_session_id() -> int:
    while True:
        sessionid = 100_000 + secrets.randbelow(900_000)
        if sessionid not in state.avatar_streams:
            return sessionid


class _Connection:
    """One page's session: its avatar, voice, player and peer connection.

    ``close`` may be called at any point, by the peer, a lost microphone, the
    connection deadline or a failed ``open``; only the first call acts.
    """

    def __init__(self, sessionid: int, client_role: str, roles: Any, params: dict) -> None:
        self.sessionid = sessionid
        self.client_role = client_role
        self.roles = roles
        self.params = params
        self.has_microphone = bool(params.get("has_microphone", True))
        self.peer: Optional[RTCPeerConnection] = None
        self.voice: Any = None
        self.player: Optional[HumanPlayer] = None
        self._presentation: Any = None
        self._prepare: Optional[asyncio.Task] = None
        self._deadline: Optional[asyncio.TimerHandle] = None
        # The loop keeps only weak references to tasks.
        self._closing_task: Optional[asyncio.Task] = None
        self._closing = False

    # Opening.

    async def open(self, description: RTCSessionDescription) -> dict:
        """Build the session and answer the page's offer."""
        avatar = await self._build_avatar()
        self._open_voice(avatar)
        self.peer = RTCPeerConnection(configuration=RTCConfiguration(iceServers=[]))
        state.pcs.add(self.peer)
        self._listen(self.peer)
        self._add_output(self.peer, avatar)
        await self.peer.setRemoteDescription(description)
        await self.peer.setLocalDescription(await self.peer.createAnswer())
        self._deadline = asyncio.get_running_loop().call_later(CONNECT_TIMEOUT_SECONDS, self._check_connected)
        answer = self.peer.localDescription
        return {"sdp": answer.sdp, "type": answer.type, "sessionid": self.sessionid,
                "conversation": dict(self.voice._conversation)}

    async def _build_avatar(self) -> SpeakingAvatar:
        roles = self.roles
        build = asyncio.create_task(asyncio.to_thread(
            build_speaking_avatar,
            roles.config_for_session() if roles else state.config, state.model,
            roles.data_for_session() if roles else state.avatar, self.sessionid,
            avatars=state.avatar_service,
        ))
        try:
            # Shield the worker so a cancelled HTTP request can settle its
            # resources before releasing the role reservation.
            avatar = await asyncio.shield(build)
        except asyncio.CancelledError:
            await build
            raise
        state.add_session(self.sessionid, avatar, role=self.client_role)
        return avatar

    def _open_voice(self, avatar: SpeakingAvatar) -> None:
        roles = self.roles
        own_config = roles and (roles.enabled or getattr(roles, "profiles_applied", False))
        voice = self.voice = VoiceTurnSession(
            self.sessionid, avatar.config if own_config else state.config, avatar,
            presenter=self.client_role, test_result_sink=state.voice_test_history.complete,
            stt=state.stt, llm=state.llm, tts=state.tts,
        )
        if "locale" in self.params:
            self._choose_language(self.params["locale"])
        # No capture may start before an actual microphone track is prepared.
        voice._preparing = self.has_microphone
        state.voice_sessions[self.sessionid] = voice
        if roles is not None:
            roles.register(voice)

    def _choose_language(self, locale: Any) -> None:
        from nova_core.server.conversations import check_language_support, configure_avatar, validate

        voice = self.voice
        try:
            values = validate({"locale": locale}, voice._conversation, voice.config.tts.type)
            check_language_support(voice.config, values["locale"])
        except ValueError as exc:
            # The page asked for a language this role cannot speak: a refusal, not a server fault.
            raise _Refused(str(exc), 400) from exc
        voice._conversation = values
        configure_avatar(voice.avatar, values)

    def _add_output(self, peer: RTCPeerConnection, avatar: SpeakingAvatar) -> None:
        voice = self.voice
        self.player = HumanPlayer(
            avatar,
            on_audio_activity=voice.on_output_audio,
            on_audio_frame=voice.on_output_audio_frame,
            on_video_frame=voice.on_output_video_frame,
            on_media_timing=voice.observe_media_timing,
            on_audio_pacing=voice.observe_audio_pacing,
            media_guard=voice.accepts_media,
            on_stale_drop=voice.record_stale_drop,
        )
        voice.attach_media_player(self.player)
        if state.presentation is None:
            state.presentation = SessionPresentation(state)
        self._presentation = state.presentation
        for track in self._presentation.register(voice, self.player):
            peer.addTrack(track)
        available = RTCRtpSender.getCapabilities("video").codecs
        preferred = [codec for name in VIDEO_CODECS for codec in available if codec.name == name]
        for transceiver in peer.getTransceivers():
            if transceiver.kind == "video":
                transceiver.setCodecPreferences(preferred)
                break

    # While connected.

    def _listen(self, peer: RTCPeerConnection) -> None:
        @peer.on("connectionstatechange")
        async def on_connectionstatechange():
            logger.info("WebRTC session %d: %s", self.sessionid, peer.connectionState)
            if peer.connectionState in {"failed", "closed"}:
                await self.close()

        peer.on("datachannel")(self._on_datachannel)
        peer.on("track")(self._on_track)

    def _on_datachannel(self, channel: Any) -> None:
        if channel.label != "voice-events":
            return
        voice = self.voice

        def attach() -> None:
            voice.attach_event_sink(channel.send)

        def receive(message: Any) -> None:
            if isinstance(message, str):
                voice.handle_control(message)

        channel.on("open")(attach)
        channel.on("message")(receive)
        channel.on("close")(voice.detach_event_sink)
        if channel.readyState == "open":
            attach()

    def _on_track(self, track: Any) -> None:
        if track.kind != "audio" or self._closing:
            return
        if self._prepare is None and self.has_microphone:
            self.voice._preparing = True
            self._prepare = asyncio.create_task(self.voice.prepare())
        # A failed microphone track leaves aiortc buffering RTP without
        # bound; drop the whole connection so the page reconnects.
        self.voice.start_track(track, on_lost=lambda: self._close_soon("microphone track lost"))

    def _check_connected(self) -> None:
        if self.peer is not None and self.peer.connectionState in {"new", "connecting"}:
            self._close_soon("never connected")

    def _close_soon(self, reason: str) -> None:
        if self._closing_task is None and not self._closing:
            logger.warning("WebRTC session %d: %s, closing", self.sessionid, reason)
            self._closing_task = asyncio.ensure_future(self.close())

    # Closing.

    async def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self._deadline is not None:
            self._deadline.cancel()
        try:
            await self._release()
        finally:
            await self._forget()

    async def _release(self) -> None:
        if self._prepare is not None:
            self._prepare.cancel()
            await asyncio.gather(self._prepare, return_exceptions=True)
        if self._presentation is not None:
            await self._presentation.unregister(self.sessionid)
        operations = []
        avatar = state.avatar_streams.get(self.sessionid)
        if avatar is not None:
            # Stop an unfinished recording's ffmpeg and remove its temporary files.
            operations.append(avatar.renderer.discard_recording())
        operations += [part.close() for part in (self.voice, self.peer) if part is not None]
        for result in await asyncio.gather(*operations, return_exceptions=True):
            if isinstance(result, BaseException):
                logger.warning("WebRTC cleanup failed type=%s", type(result).__name__)
        if self.player is not None:
            for track in (self.player.audio, self.player.video):
                if callable(stop := getattr(track, "stop", None)):
                    stop()

    async def _forget(self) -> None:
        """Give the place back; settings that waited for the last page are applied now."""
        if self.peer is not None:
            state.pcs.discard(self.peer)
        state.remove_session(self.sessionid)
        if state.llm is not None:
            state.llm.remove_session(SessionRef(session_id=self.sessionid))
        if self.roles is not None:
            self.roles.unregister(self.sessionid)
        if state.avatar_streams or state.shutting_down:
            return
        from nova_core.server.deferred_settings import apply_pending

        await apply_pending()
        if self.roles is not None:
            await self.roles.apply_pending()


async def offer(request: web.Request) -> web.Response:
    """Negotiate media, preparing speech input only for an incoming audio track."""
    params = await request.json()
    client_role = str(params.get("client_role", "console")).strip().lower()
    if client_role not in CLIENT_ROLES:
        client_role = "console"
    connection = None
    try:
        # The body can arrive while a resource update starts. Check availability
        # after reading it, and reserve the place before the next await so that
        # concurrent requests cannot overbook.
        roles = getattr(state, "roles", None)
        _check_available(roles, client_role)
        description = RTCSessionDescription(sdp=params["sdp"], type=params["type"])
        sessionid = _new_session_id()
        state.add_session(sessionid, None, role=client_role)
        logger.info("WebRTC session %d (%s) reserved", sessionid, client_role)
        connection = _Connection(sessionid, client_role, roles, params)
        return web.json_response(await connection.open(description))
    except BaseException as exc:
        if connection is not None:
            await connection.close()
        if isinstance(exc, _Refused):
            return web.json_response({"code": -1, "msg": str(exc)}, status=exc.status)
        raise
