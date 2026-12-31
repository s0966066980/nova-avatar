# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""What every avatar engine shares: the reply-PCM entry and the picture output loop.

An engine produces results on its own threads into ``res_frame_queue`` as
``(prediction, index, audio_frames[, asset_epoch])``: one picture and the two
20 ms audio frames that belong to it. ``process_frames`` turns each result into
WebRTC media. The core owns TTS and turn state (ADR 0027); the engine asks it
through the media fence whether a frame still belongs to the current reply.
"""
from __future__ import annotations

import queue
import time
from contextlib import nullcontext
from threading import Event, RLock
from typing import Any, NamedTuple, Optional

import cv2
import numpy as np
from av import VideoFrame

from nova_core.utils.logging import logger
from nova_render.media_queue import (
    SAMPLE_RATE,
    audio_frame,
    drain_media_queue,
    enqueue_media_frame,
    to_pcm16,
    wait_media_coroutine,
)
from nova_render.recording import SessionRecorder
from nova_render.video_output import limit_video_height

SPEECH = 0
WATERMARK = "Nova Avatar"
# Turns whose media numbering is remembered; only the current one is accepted.
REMEMBERED_TURNS = 8


def is_reply_event(eventpoint: Any) -> bool:
    return isinstance(eventpoint, dict) and bool(eventpoint.get("turn_id"))


def mirror_index(size: int, index: int) -> int:
    """Play ``size`` pictures forwards, then backwards, and so on without a jump."""
    lap, position = divmod(index, size)
    return position if lap % 2 == 0 else size - 1 - position


class _Picture(NamedTuple):
    """One engine result and its paired audio."""

    prediction: Any
    index: int
    audio: list
    epoch: Optional[int] = None

    @property
    def reply_events(self) -> list[dict]:
        return [event for _samples, _kind, event in self.audio if is_reply_event(event)]

    @property
    def speaks(self) -> bool:
        return any(kind == SPEECH for _samples, kind, _event in self.audio)

    @property
    def starts_speech(self) -> bool:
        return any(isinstance(event, dict) and event.get("status") == "start"
                   for _samples, _kind, event in self.audio)


class _Outputs(NamedTuple):
    """Where one render run sends its media."""

    quit_event: Any
    loop: Any
    audio: Any
    video: Any

    def send(self, track, frame, eventpoint) -> bool:
        return enqueue_media_frame(track, frame, eventpoint, self.loop, self.quit_event)


class BaseAvatar:
    """One conversation's renderer; engines add inference and the mouth paste."""

    # How long the output loop waits for a result before it checks for quit.
    result_poll_seconds = 1.0

    # Optional collaborators. ``None`` means the feature is off.
    recorder: Optional[SessionRecorder] = None
    _pending_audio = None
    _media_guard = None
    _on_stale_drop = None
    _on_stage_end = None
    _media_sequences: Optional[dict] = None
    _direct_audio_track = None
    _direct_audio_loop = None
    # Visual-only seams installed by the engine; neither touches media timing.
    _mouth_continuity = None
    _avatar_transition = None
    # The stage canvas of role composition; the core turns it on or off.
    _role_presentation = None
    _green_screen = False
    _asset_epoch = 0
    _assets_lock: Any = nullcontext()

    def __init__(self, config):
        from nova_render.catalog import avatar_uses_green_screen

        self.config = config
        self.sessionid = config.sessionid
        self.sample_rate = SAMPLE_RATE
        self.chunk = SAMPLE_RATE // config.audio.fps
        self.speaking = False
        self.recorder = SessionRecorder(self.sessionid)
        # The asset's own flag decides, whatever engine renders it.
        self._green_screen = avatar_uses_green_screen(getattr(config.model, "avatar_id", ""))
        self._direct_audio_quit = Event()
        self._media_sequence_lock = RLock()
        self._media_sequences = {}

    # What an engine implements.

    def render(self, quit_event, loop=None, audio_track=None, video_track=None):
        """Render into the tracks until ``quit_event`` is set."""
        raise NotImplementedError

    def bind_profile(self, config, avatar):
        """Swap to another avatar's assets in place."""
        raise NotImplementedError

    def paste_back_frame(self, prediction, index: int) -> np.ndarray:
        """The full picture ``index`` with the generated mouth in it."""
        raise NotImplementedError

    # What the core connects.

    def configure_media_fence(self, *, media_guard, on_stale_drop, on_stage_end=None):
        """Attach the voice session's generation authority to media boundaries."""
        self._media_guard = media_guard
        self._on_stale_drop = on_stale_drop
        self._on_stage_end = on_stage_end
        if self._media_sequences is None:
            self._media_sequence_lock = RLock()
            self._media_sequences = {}

    def configure_pending_audio(self, probe) -> None:
        """Let the core report whether more reply PCM is on the way."""
        self._pending_audio = probe

    def configure_audio_output(self, audio_track, loop) -> None:
        """Send reply PCM straight to WebRTC instead of behind inference.

        The renderer still gets the same frames, for the mouth pose only.
        """
        self._direct_audio_track = audio_track
        self._direct_audio_loop = loop
        self._direct_audio_quit = Event()

    def has_pending_audio(self) -> bool:
        return self._pending_audio is not None and bool(self._pending_audio())

    def is_speaking(self) -> bool:
        return self.speaking

    @property
    def direct_audio_enabled(self) -> bool:
        return self._direct_audio_track is not None and self._direct_audio_loop is not None

    @property
    def asset_epoch(self) -> int:
        return self._asset_epoch

    def mark_stage_end(self, stage: str) -> None:
        if self._on_stage_end is not None:
            self._on_stage_end(stage)

    def record_stale_drop(self, stage: str, reason: str) -> None:
        if self._on_stale_drop is not None:
            self._on_stale_drop(stage, reason)

    def accepts_media(self, eventpoint, stage: str) -> bool:
        """Whether a frame still belongs to the shown avatar and the current reply."""
        if isinstance(eventpoint, dict) and eventpoint.get("avatar_epoch", self._asset_epoch) != self._asset_epoch:
            return False
        if self._media_guard is None or not is_reply_event(eventpoint):
            return True
        return bool(self._media_guard(eventpoint, stage))

    # Reply PCM in.

    def put_audio_frame(self, audio_chunk, datainfo: Optional[dict] = None) -> bool:
        """Take one 20 ms frame of 16 kHz reply PCM from the TTS."""
        eventpoint = dict(datainfo or {})
        if not self.accepts_media(eventpoint, "avatar_audio_enqueue"):
            self.record_stale_drop("avatar_audio_enqueue", "stale_generation")
            return False
        self._number_media(eventpoint)
        if not self.audio_stream.put_audio_frame(audio_chunk, eventpoint):
            return False
        return not self.direct_audio_enabled or self._send_direct_audio(audio_chunk, eventpoint)

    def _number_media(self, eventpoint: dict) -> None:
        """Number a reply's frames across fragments; each fragment counts from zero itself."""
        if not is_reply_event(eventpoint) or None in (
                eventpoint.get("generation"), eventpoint.get("fragment_sequence")):
            return
        key = (eventpoint["turn_id"], int(eventpoint["generation"]))
        with self._media_sequence_lock:
            sequence = self._media_sequences.get(key, 0)
            if key not in self._media_sequences:
                while len(self._media_sequences) >= REMEMBERED_TURNS:
                    del self._media_sequences[next(iter(self._media_sequences))]
            self._media_sequences[key] = sequence + 1
        eventpoint["fragment_media_sequence"] = int(eventpoint.get("media_sequence", 0))
        eventpoint["media_sequence"] = sequence

    def _send_direct_audio(self, audio_chunk, eventpoint: dict) -> bool:
        track = self._direct_audio_track
        outputs = _Outputs(self._direct_audio_quit, self._direct_audio_loop, track, None)
        if eventpoint.get("status") == "start" and not self._prepare_speech_start(outputs):
            return False
        pcm = to_pcm16(audio_chunk)
        if not outputs.send(track, audio_frame(pcm), eventpoint):
            return False
        self.record_audio_data(pcm)
        if is_reply_event(eventpoint):
            self.mark_stage_end("webrtc_audio_enqueue")
        if not eventpoint.get("fragment_end"):
            return True
        # The last PCM of a fragment may be audible. One tagged silent frame
        # lets the playback clock end the turn without waiting for idle output.
        return outputs.send(track, audio_frame(np.zeros(self.chunk, np.int16)), eventpoint)

    def flush_talk(self):
        """Barge-in: drop queued audio and rendered pictures (the core stops TTS first)."""
        self.audio_stream.flush_talk()
        results = getattr(self, "res_frame_queue", None)
        if results is not None:
            drain_media_queue(results)
        with self._media_sequence_lock:
            self._media_sequences.clear()
        for controller in (self._mouth_continuity, self._avatar_transition):
            if controller is not None:
                controller.reset()

    # Pictures out.

    def process_frames(self, quit_event, loop=None, audio_track=None, video_track=None):
        """Turn engine results into WebRTC media until ``quit_event`` is set (blocking)."""
        logger.info("[幀處理] 執行緒啟動, sessionid=%s", self.config.sessionid)
        try:
            while not quit_event.is_set():
                try:
                    self._process_frames_loop(quit_event, loop, audio_track, video_track)
                    break
                except Exception:
                    # One bad picture must not leave the avatar stuck in the
                    # speaking state or silently end the session's video.
                    logger.exception("[幀處理] 幀處理失敗，結束說話狀態")
                    self.speaking = False
                    time.sleep(0.04)
        finally:
            self.speaking = False
            logger.info("[幀處理] 執行緒結束, sessionid=%s", self.config.sessionid)

    def _process_frames_loop(self, quit_event, loop, audio_track, video_track):
        outputs = _Outputs(quit_event, loop, audio_track, video_track)
        while not quit_event.is_set():
            try:
                picture = _Picture(*self.res_frame_queue.get(timeout=self.result_poll_seconds))
            except queue.Empty:
                continue
            if not self._show(picture, outputs):
                return

    def _show(self, picture: _Picture, outputs: _Outputs) -> bool:
        """Send one picture and its audio; False once the tracks take no more media."""
        if picture.epoch is not None:
            if picture.epoch != self._asset_epoch:
                return True
            picture = picture._replace(audio=[
                (samples, kind, {**(event or {}), "avatar_epoch": picture.epoch})
                for samples, kind, event in picture.audio])
        replies = picture.reply_events
        if not all(self.accepts_media(event, "musetalk_result_consume") for event in replies):
            self.record_stale_drop("musetalk_result_consume", "stale_generation")
            return True

        # Audio is the clock the visitor hears: queue it before the paste and
        # the encoder, so the first PCM never waits behind a picture.
        if picture.starts_speech and not self._prepare_speech_start(outputs):
            return False
        if not (self.direct_audio_enabled and picture.speaks):
            refused = self._send_audio(picture, outputs)
            if refused is not None:
                return not self.accepts_media(refused[0], "renderer_audio_retry")
        if self.direct_audio_enabled and getattr(outputs.audio, "queued_frames", 1) == 0:
            # Do not advance the visual transition for a picture that cannot
            # follow directly played audio yet.
            return True

        eventpoint = dict(replies[0]) if replies else (
            None if picture.epoch is None else {"avatar_epoch": picture.epoch})
        composed = self._compose(picture, eventpoint)
        if composed is None:
            return True
        image, eventpoint = composed
        if not outputs.send(outputs.video, VideoFrame.from_ndarray(image, format="bgr24"), eventpoint):
            return not self.accepts_media(eventpoint, "renderer_video_retry")
        # Idle pictures carry only an avatar_epoch; they complete no reply's video stage.
        if replies:
            self.mark_stage_end("webrtc_video_enqueue")
        self.record_video_data(image)
        return True

    @staticmethod
    def _prepare_speech_start(outputs: _Outputs) -> bool:
        """Let the player trim idle media that a new reply would wait behind."""
        prepare = getattr(outputs.audio, "prepare_speech_start", None)
        if prepare is None:
            return True
        return wait_media_coroutine(prepare(), outputs.loop, outputs.quit_event)

    def _send_audio(self, picture: _Picture, outputs: _Outputs) -> Optional[tuple]:
        """Queue the picture's audio; the refused frame's event in a tuple, or None."""
        for samples, kind, event in picture.audio:
            pcm = to_pcm16(samples)
            if not outputs.send(outputs.audio, audio_frame(pcm), event):
                return (event,)
            self.record_audio_data(pcm)
            if kind == SPEECH:
                self.mark_stage_end("webrtc_audio_enqueue")
        return None

    def _compose(self, picture: _Picture, eventpoint: Optional[dict]) -> Optional[tuple]:
        """The finished picture and its event, or None when it cannot be shown."""
        with self._assets_lock:
            if picture.epoch is not None and picture.epoch != self._asset_epoch:
                return None
            self.speaking = picture.speaks
            if self.speaking:
                try:
                    image = self.paste_back_frame(picture.prediction, picture.index)
                except Exception as exc:
                    logger.warning("paste_back_frame error: %s", exc)
                    return None
                self.mark_stage_end("avatar_pasteback_done")
            else:
                image = self.frame_list_cycle[picture.index]
            image = self._smooth(image, picture.index, eventpoint)
            image, eventpoint = self._present_frame(image, eventpoint)
        cv2.putText(image, WATERMARK, (10, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.3, (128, 128, 128), 1)
        return image, eventpoint

    def _smooth(self, image, index: int, eventpoint: Optional[dict]):
        """Blend across speech and idle; a failing controller is dropped, never the picture."""
        for name in ("_avatar_transition", "_mouth_continuity"):
            controller = getattr(self, name)
            if controller is None:
                continue
            try:
                return controller.compose(image, index=index, is_speech=self.speaking, eventpoint=eventpoint)
            except Exception as exc:
                logger.warning("%s fallback: %s", name.strip("_").replace("_", " "), exc)
                setattr(self, name, None)
        return image

    def _present_frame(self, frame, eventpoint):
        """Put the picture on the stage: role canvas or green-screen scene."""
        presentation = self._role_presentation
        if presentation is not None:
            frame = presentation.compose(frame, green_screen=self._green_screen)
            return frame, {**(eventpoint or {}), **presentation.marker}
        frame = limit_video_height(frame, getattr(getattr(self.config, "video", None), "max_height", 0))
        if self._green_screen:
            from nova_render.scene.service import scene_service

            frame = scene_service.compose(frame, green_screen=True)
        return frame, eventpoint

    # Role presentation: the core directs it, every picture passes it.

    def reset_role_presentation(self, enabled: bool) -> None:
        from nova_render.scene.role_presentation import RolePresentation

        self._role_presentation = RolePresentation() if enabled else None

    def ensure_role_presentation(self) -> None:
        if self._role_presentation is None:
            self.reset_role_presentation(True)

    def begin_role_transition(self, transition_id, edge, *, clip, started_at) -> None:
        self._role_presentation.begin(transition_id, edge, reader=clip, started_at=started_at)

    def start_role_transition(self, started_at: float) -> None:
        presentation = self._role_presentation
        with presentation.lock:
            presentation.transition["started"] = started_at

    def close_role_transition(self) -> None:
        if self._role_presentation is not None:
            self._role_presentation.close()

    # Playback events.

    def notify(self, eventpoint) -> None:
        """Log a played boundary: speech start or end, fragment start or end."""
        if not isinstance(eventpoint, dict):
            return
        if not any(eventpoint.get(name) for name in ("status", "fragment_start", "fragment_end")):
            return
        logger.info(
            "media boundary status=%s generation=%s fragment=%s media=%s start=%s end=%s",
            eventpoint.get("status"), eventpoint.get("generation"),
            eventpoint.get("fragment_sequence"), eventpoint.get("media_sequence"),
            bool(eventpoint.get("fragment_start")), bool(eventpoint.get("fragment_end")),
        )

    # Recording.

    @property
    def recording(self) -> bool:
        return self.recorder.recording

    @property
    def width(self) -> int:
        return self.recorder.width

    @property
    def height(self) -> int:
        return self.recorder.height

    @property
    def current_record_file(self) -> Optional[str]:
        return self.recorder.current_file

    def start_recording(self) -> None:
        self.recorder.start()

    async def stop_recording(self) -> Optional[str]:
        return await self.recorder.stop()

    async def discard_recording(self) -> None:
        await self.recorder.discard()

    def record_video_data(self, image) -> None:
        self.recorder.write_video(image)

    def record_audio_data(self, pcm) -> None:
        self.recorder.write_audio(pcm)
