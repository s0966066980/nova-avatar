# Portions derived from MuseTalk.
# Copyright (c) 2024 Tencent Music Entertainment Group.
# Licensed under the MIT License.
# Modified by HongXian0903 for integration with Nova Avatar, 2026.
# See third_party/licenses/MuseTalk-LICENSE.txt.

"""MuseTalk 音訊流處理器 - 使用 Whisper 提取音訊特徵"""
import time
import numpy as np
from collections import deque
from dataclasses import dataclass
from threading import Lock
from typing import Any

import queue
from queue import Queue
from src.avatars.audio_stream_handler import BaseAudioStreamHandler
from src.avatars.musetalk.whisper.audio2feature import Audio2Feature


@dataclass(frozen=True)
class MuseInferenceBatch:
    """One atomic MuseTalk feature batch and its paired 20 ms audio frames."""

    features: Any
    audio_frames: tuple[tuple[np.ndarray, int, dict | None], ...]
    batch_size: int | None = None


class MuseAudioStreamHandler(BaseAudioStreamHandler):
    """Whisper 音訊特徵提取器
    
    用於 MuseTalk Avatar 模型，提取 Whisper 音訊特徵。
    """
    def __init__(self, config, parent, audio_processor: Audio2Feature):
        super().__init__(config, parent, use_mp_queues=False)
        self.audio_processor = audio_processor
        self.queue = Queue(maxsize=max(1, round(self.fps * 2.0)))
        self._paired_audio_frames = deque()
        self._paired_audio_lock = Lock()
        # A short first batch gets the first mouth/audio frame onto WebRTC
        # without waiting for the steady-state model batch to fill.
        self.startup_batch_size = max(1, min(self.batch_size, 4))
        self._startup_batch_emitted = False
        self._speech_batch_emitted = False

    @property
    def startup_batch_emitted(self) -> bool:
        return self._startup_batch_emitted

    def warm_up(self):
        """Prime feature context and paired audio without an intermediate queue."""
        offset = self.av_offset_frames()
        primed = []
        for _ in range(self.stride_left_size + self.stride_right_size):
            audio_frame, frame_type, eventpoint = self.get_audio_frame()
            self.frames.append(audio_frame)
            primed.append((audio_frame, frame_type, eventpoint))

        paired = [
            (np.zeros(self.chunk, dtype=np.float32), 1, None)
            for _ in range(max(0, -offset))
        ]
        paired.extend(
            primed[self.stride_left_size + max(0, offset):]
        )
        with self._paired_audio_lock:
            self._paired_audio_frames.extend(paired)

    def flush_talk(self):
        super().flush_talk()
        with self._paired_audio_lock:
            self._paired_audio_frames.clear()
        self._startup_batch_emitted = False
        self._speech_batch_emitted = False

    def _refresh_idle_lookahead(self, effective_batch_size):
        """Replace idle lookahead with ready PCM before the first speech batch.

        Retaining ten idle context frames leaves only six spoken PCM frames
        in a steady-state batch. That 120 ms runway cannot cover the next
        model call. Re-prime only untagged idle context, preserving the left
        history and every spoken frame's feature alignment and order.
        """
        right = self.stride_right_size
        if right <= 0 or self.av_offset_frames() != 0:
            return True
        with self._paired_audio_lock:
            idle_context = (
                len(self._paired_audio_frames) == right
                and all(kind == 1 and event is None
                        for _frame, kind, event in self._paired_audio_frames)
            )
        if not idle_context or len(self.frames) < right:
            return True
        with self.queue.mutex:
            if not self.queue.queue:
                return True
            queued = len(self.queue.queue)
            first_frame, first_event = self.queue.queue[0]
            starts_speech = (
                isinstance(first_event, dict)
                and (first_event.get("status") == "start" or first_event.get("fragment_start"))
            ) or (first_frame.size > 0 and float(np.max(np.abs(first_frame))) > 1e-4)
            complete_short_fragment = any(
                isinstance(event, dict)
                and (event.get("fragment_end") or event.get("status") == "end")
                for _frame, event in self.queue.queue
            )
        if not starts_speech:
            return True
        if queued < right + effective_batch_size * 2:
            tts = getattr(self.parent, "tts", None)
            pending = getattr(tts, "has_pending_work", None)
            # A streaming first packet may be smaller than the lookahead.
            # Keep it untouched until a full runway is ready. Short completed
            # utterances and later speech batches must still drain promptly.
            return (self._speech_batch_emitted or complete_short_fragment
                    or not callable(pending) or not pending())
        with self._paired_audio_lock:
            self._paired_audio_frames.clear()
        self.frames = self.frames[:-right]
        for audio_frame, kind, event in self.get_audio_frames(right):
            self.frames.append(audio_frame)
            with self._paired_audio_lock:
                self._paired_audio_frames.append((audio_frame, kind, event))
        return True

    def run_step(self):
        """執行一步音訊特徵提取"""
        start_time = time.time()
        effective_batch_size = (
            self.batch_size
            if self._startup_batch_emitted
            else self.startup_batch_size
        )
        if not self._refresh_idle_lookahead(effective_batch_size):
            return False
        for audio_frame, type, eventpoint in self.get_audio_frames(effective_batch_size * 2):
            self.frames.append(audio_frame)
            item = (audio_frame, type, eventpoint)
            with self._paired_audio_lock:
                self._paired_audio_frames.append(item)
        
        if len(self.frames) <= self.stride_left_size + self.stride_right_size:
            return
        
        with self._paired_audio_lock:
            if len(self._paired_audio_frames) < effective_batch_size * 2:
                return
            paired_audio_frames = tuple(
                self._paired_audio_frames.popleft()
                for _ in range(effective_batch_size * 2)
            )

        # Static/custom audio does not drive a mouth pose.  Preserve the
        # paired timeline but bypass Whisper feature extraction entirely.
        all_idle = all(
            frame_type != 0
            or frame.size == 0
            or float(np.max(np.abs(frame))) <= 1e-4
            for frame, frame_type, _event in paired_audio_frames
        )
        if all_idle:
            whisper_chunks = ()
        else:
            inputs = np.concatenate(self.frames)  # [N * chunk]
            feat_tensor_fn = getattr(self.audio_processor, "audio2feat_tensor", None)
            chunk_tensor_fn = getattr(self.audio_processor, "feature2chunks_tensor", None)
            if callable(feat_tensor_fn) and callable(chunk_tensor_fn):
                whisper_feature = feat_tensor_fn(inputs)
                whisper_chunks = chunk_tensor_fn(
                    feature_tensor=whisper_feature,
                    fps=self.fps / 2,
                    batch_size=effective_batch_size,
                    start=self.stride_left_size / 2,
                )
            else:
                whisper_feature = self.audio_processor.audio2feat(inputs)
                whisper_chunks = self.audio_processor.feature2chunks(
                    feature_array=whisper_feature,
                    fps=self.fps / 2,
                    batch_size=effective_batch_size,
                    start=self.stride_left_size / 2
                )
        #print(f"whisper_chunks len:{len(whisper_chunks)},self.audio_feats len:{len(self.audio_feats)},self.output_queue len:{self.output_queue.qsize()}")
        #self.audio_feats = self.audio_feats[-(self.stride_left_size + self.stride_right_size):]
        batch = MuseInferenceBatch(
            features=whisper_chunks,
            audio_frames=paired_audio_frames,
            batch_size=effective_batch_size,
        )
        quit_event = getattr(self, "quit_event", None)
        while quit_event is None or not quit_event.is_set():
            try:
                self.feat_queue.put(batch, timeout=0.1)
                break
            except queue.Full:
                continue
        else:
            return
        self._startup_batch_emitted = True
        if any(kind == 0 for _frame, kind, _event in paired_audio_frames):
            self._speech_batch_emitted = True
        mark_stage = getattr(self.parent, "mark_stage_end", None)
        if callable(mark_stage) and any(
            isinstance(eventpoint, dict) and eventpoint.get("turn_id")
            for _frame, _frame_type, eventpoint in paired_audio_frames
        ):
            mark_stage("musetalk_first_batch")
        # discard the old part to save memory
        self.frames = self.frames[-(self.stride_left_size + self.stride_right_size):]
