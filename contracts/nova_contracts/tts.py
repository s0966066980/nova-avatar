# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Speech-synthesis (TTS) layer contract.

Loopback shape (spec decision 7): ``POST /synthesize`` is one request per
playable fragment; the PCM comes back chunked as 16 kHz s16le and the core
cancels it by closing the connection.

In-process (spec decision 21) the real-time path does not go through
``synthesize``: the core opens one ``SpeechChannel`` per session from the
``TtsRuntime``, and the engine hands each 20 ms frame straight to the core's
``AudioSink`` on its own thread, as before the split (ADR 0007, 0008).
"""
from __future__ import annotations

import re
from collections.abc import Collection, Iterator
from typing import TYPE_CHECKING, Any, Literal, Optional, Protocol, runtime_checkable

from pydantic import ConfigDict, Field, field_validator

from nova_contracts.common import ContractModel, ServiceError, ServiceHealth
from nova_contracts.http import (
    BinaryBody,
    HttpApi,
    HttpOperation,
    JsonBody,
    engine_operation,
    health_operation,
)

if TYPE_CHECKING:  # numpy is the caller's dependency, never this package's.
    import numpy as np

# "fake" speaks silence of a known length (spec decision 15): a configuration may
# name it for tests and rehearsals, but no console lists it.
TtsEngine = Literal["edgetts", "googletts", "magpietts", "fake"]

PCM_MEDIA_TYPE = "audio/L16;rate=16000"


class TtsError(ServiceError):
    """A TTS refusal or failure: the operator-facing message and its HTTP status.

    ``extra`` holds JSON fields a console route adds next to the message (the
    credential status of a Google refusal ...).
    """

    def __init__(self, message: str, *, status: int = 400, extra: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = dict(extra or {})


# ------------------------------------------------------------------ text

_EMOJI_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0F"
    "\U0000200D"
    "]+"
)


def strip_visual_markup(text: str) -> str:
    """The text a TTS engine speaks: Markdown and emoji removed, lines joined.

    Not an HTML escape. The core uses it to tell whether a fragment has
    anything to say; the TTS layer applies it again before synthesis.
    """
    value = str(text or "")
    value = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|>|[-+*])\s+", "", value)
    value = re.sub(r"```(?:\w+)?|`", "", value)
    value = re.sub(r"[*_~]+", "", value)
    value = _EMOJI_RE.sub("", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r" *\n+ *", "，", value)
    return value.strip(" ，")


# ------------------------------------------------------------------ fragments


class FragmentEnvelope(ContractModel):
    """The turn identity a fragment carries; built from the core's TurnEnvelope."""

    model_config = ConfigDict(from_attributes=True)

    turn_id: str
    generation: int
    sequence: int


class PlayableFragment(ContractModel):
    """A reply fragment the core cut and the TTS layer synthesizes."""

    envelope: FragmentEnvelope
    text: str
    estimated_seconds: float = Field(ge=0)

    @field_validator("text")
    @classmethod
    def _has_text(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("fragment text cannot be empty")
        return text

    @property
    def fragment_id(self) -> str:
        return f"{self.envelope.turn_id}:{self.envelope.sequence}"


# ------------------------------------------------------------------ voices and engine


class TtsVoice(ContractModel):
    """The voice a role speaks with: its engine and what that engine needs.

    ``voice`` is an Edge, Google Cloud or MagpieTTS voice name, one the core
    validated (AGENTS.md Coding Standards rule 1), never a path.
    """

    engine: TtsEngine
    voice: str = ""
    speaking_rate: float = Field(default=1.0, ge=0.25, le=4.0)
    edge_persistent_worker: bool = True
    edge_prefetch: bool = True
    edge_connection_reuse: bool = True


class PronunciationRule(ContractModel):
    """A word the voice misreads and the spelling it is given instead."""

    source: str = Field(min_length=1, max_length=50)
    spoken: str = Field(min_length=1, max_length=50)


class TtsEngineSettings(ContractModel):
    """What every voice of the process shares (``PUT /engine``)."""

    # The renderer's audio frame rate: one PCM frame is 1/frames_per_second s.
    frames_per_second: int = Field(default=50, ge=1, le=1000)
    # Applied to Chinese voices only, and never to the text the core displays.
    pronunciations: tuple[PronunciationRule, ...] = Field(default=(), max_length=200)


class VoicePreparation(ContractModel):
    """Make a voice ready to speak: warm Edge's connection or load a local model."""

    voice: TtsVoice
    # Edge warm-up limit; ``None`` is the layer's default.
    timeout_seconds: Optional[float] = Field(default=None, gt=0)


class SynthesisRequest(ContractModel):
    """One playable fragment in one voice."""

    fragment: PlayableFragment
    voice: TtsVoice
    # Stop returning audio after this many seconds (a preview's bound).
    max_seconds: Optional[float] = Field(default=None, gt=0)
    # False speaks the text exactly as written (comparing spellings in the console).
    apply_pronunciations: bool = True


# ------------------------------------------------------------------ the service


@runtime_checkable
class TtsService(Protocol):
    """The TTS layer as the core sees it; each method is one HTTP operation."""

    def health(self) -> ServiceHealth:
        """``GET /health``."""
        ...

    def apply_engine(self, settings: TtsEngineSettings) -> TtsEngineSettings:
        """``PUT /engine``: the settings every voice shares."""
        ...

    def prepare_voice(self, request: VoicePreparation) -> TtsVoice:
        """``POST /voices/prepare``: warm what the voice needs.

        Raises ``TtsError`` when the voice cannot speak.
        """
        ...

    def synthesize(self, request: SynthesisRequest) -> Iterator[bytes]:
        """``POST /synthesize``: the fragment as 16 kHz s16le PCM chunks.

        Closing the iterator cancels the synthesis.
        """
        ...


HTTP_API = HttpApi(
    title="Nova Avatar TTS service",
    description=("Loopback speech synthesis. "
                 "The core cancels a request by closing its connection."),
    service=TtsService,
    operations=(
        health_operation(),
        engine_operation(TtsEngineSettings),
        HttpOperation("POST", "/voices/prepare", "prepare_voice",
                      "Warm the voice's connection",
                      request=JsonBody(VoicePreparation), response=JsonBody(TtsVoice)),
        HttpOperation("POST", "/synthesize", "synthesize", "Synthesize one playable fragment",
                      request=JsonBody(SynthesisRequest),
                      response=BinaryBody((PCM_MEDIA_TYPE,),
                                          "Chunked 16 kHz mono s16le PCM of the fragment")),
    ),
)


# ------------------------------------------------------------------ in-process only


class AudioSink(Protocol):
    """Where an in-process TTS engine hands off speech; the core implements it.

    The core forwards PCM to the avatar renderer; the TTS layer never sees the
    renderer or the voice session.
    """

    def put_audio_frame(self, samples: "np.ndarray", eventpoint: dict) -> bool:
        """Accept one 20 ms 16 kHz float32 frame; may block for backpressure."""
        ...

    def accepts_media(self, eventpoint: dict, stage: str) -> bool:
        """Whether media tagged with this envelope still belongs to the turn."""
        ...

    def fragment_playback_committed(self, eventpoint: dict) -> bool:
        """Whether the fragment's audio has started playing to the visitor."""
        ...

    def fragment_playback_ended(self, eventpoint: dict) -> bool:
        """Whether the fragment has finished playing (or no longer matters)."""
        ...

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        """Report a terminal synthesis failure before any of its audio."""
        ...

    def observe_tts_onset_preroll_ms(self, milliseconds: float) -> None: ...

    def observe_tts_retry(self, *, after_commit: bool) -> None: ...

    def mark_stage_end(self, stage: str) -> None:
        """Record a first-audio latency stage (``tts_first_pcm`` and so on)."""
        ...


class SpeechChannel(Protocol):
    """One session's speech channel, feeding the core's ``AudioSink``.

    In-process only. Fragments queue in order; the selected engine's worker
    synthesizes them and hands every frame to the sink. Over loopback HTTP the core would
    implement this itself with one ``synthesize`` request per fragment.
    """

    @property
    def voice(self) -> TtsVoice:
        """The voice the next fragment is spoken with."""
        ...

    def set_voice(self, voice: TtsVoice) -> None:
        """Speak following fragments with this voice and its engine."""
        ...

    def speak(self, text: str, eventpoint: dict) -> None:
        """Queue one fragment; ``eventpoint`` carries its turn envelope."""
        ...

    def flush(self) -> None:
        """Barge-in: drop queued and in-flight fragments of the old turn."""
        ...

    def has_pending_work(self) -> bool:
        """Whether text is queued or being synthesized."""
        ...

    def run(self, quit_event: Any) -> None:
        """Start the worker thread; it stops when ``quit_event`` is set."""
        ...


class TtsRuntime(Protocol):
    """What the core needs from an in-process TTS beyond ``TtsService``."""

    def open_channel(self, voice: TtsVoice, sink: AudioSink) -> SpeechChannel:
        """A new channel speaking ``voice`` into ``sink``."""
        ...

    def keep_engines(self, engines: Collection[str]) -> None:
        """The engines the roles in service speak with.

        A local model among them is loaded in the background; one no longer among
        them is released once no conversation uses it.
        """
        ...

    def close(self, *, force: bool = False) -> None:
        """At server shutdown: stop shared connections.

        ``force``: the process exits right now; skip waiting for anything.
        """
        ...


__all__ = [
    "HTTP_API",
    "PCM_MEDIA_TYPE",
    "AudioSink",
    "FragmentEnvelope",
    "PlayableFragment",
    "PronunciationRule",
    "SpeechChannel",
    "SynthesisRequest",
    "TtsEngine",
    "TtsEngineSettings",
    "TtsError",
    "TtsRuntime",
    "TtsService",
    "TtsVoice",
    "VoicePreparation",
    "strip_visual_markup",
]
