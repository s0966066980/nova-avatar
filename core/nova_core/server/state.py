# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""What the running server shares: its services, configuration and open sessions."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any, Optional

from nova_core.server.voice_test_history import VoiceTestHistory

if TYPE_CHECKING:
    from aiortc import RTCPeerConnection
    from nova_contracts.avatar import AvatarService
    from nova_contracts.llm import LlmService
    from nova_contracts.stt import SttService
    from nova_contracts.tts import TtsRuntime, TtsService
    from nova_core.server.speaking_avatar import SpeakingAvatar


class ServerState:
    def __init__(self) -> None:
        self.config: Any = None
        self.config_path: Optional[str] = None

        # The processing layers, started by app.py.
        self.stt: Optional[SttService] = None
        self.llm: Optional[LlmService] = None
        # One adapter is both: the service, and this process's speech channels.
        self.tts: Optional[TtsService] = None
        self.tts_runtime: Optional[TtsRuntime] = None
        self.avatar_service: Optional[AvatarService] = None
        # The loaded avatar engine and the assets new sessions start with.
        self.model: Any = None
        self.avatar: Any = None
        self.roles: Any = None

        # Open sessions, by session id. A session is reserved in the first two
        # before its avatar exists, so ``avatar_streams`` may hold None.
        self.avatar_streams: dict[int, Optional[SpeakingAvatar]] = {}
        self.session_roles: dict[int, str] = {}
        self.voice_sessions: dict[int, Any] = {}
        self.pcs: set[RTCPeerConnection] = set()
        self.presentation: Any = None
        self.voice_test_history = VoiceTestHistory()

        self.server_ready = False
        self.model_ready = False
        self.prewarm_status: dict[str, Any] = {}
        self.switching = False
        self.settings_applying = False
        self.shutting_down = False
        self.removing_llm_keys: set[str] = set()

    def add_session(self, sessionid: int, avatar_stream: Optional[SpeakingAvatar] = None,
                    role: str = "console") -> None:
        self.avatar_streams[sessionid] = avatar_stream
        self.session_roles[sessionid] = role

    def remove_session(self, sessionid: int) -> None:
        for sessions in (self.avatar_streams, self.voice_sessions, self.session_roles):
            sessions.pop(sessionid, None)

    def count_sessions(self, role: str) -> int:
        """Open sessions of one page; a session without a role is a console."""
        return Counter(self.session_roles.get(sessionid, "console") for sessionid in self.avatar_streams)[role]


state = ServerState()
