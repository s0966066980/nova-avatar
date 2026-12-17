# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Seam tests for the decomposed src.server.voice collaborators."""
from __future__ import annotations

import unittest
from types import SimpleNamespace


class VoicePackageSeamTests(unittest.TestCase):
    def test_voice_package_exports_cohesive_collaborators(self):
        from src.server import voice
        from src.server.voice import audio_capture, events, turn_runner

        self.assertIs(voice.audio_capture, audio_capture)
        self.assertIs(voice.turn_runner, turn_runner)
        self.assertIs(voice.events, events)

    def test_speech_input_rejection_reason_reexported_on_voice_session(self):
        from src.server.voice.turn_runner import speech_input_rejection_reason as runner_fn
        from src.server.voice_session import speech_input_rejection_reason as session_fn

        self.assertIs(runner_fn, session_fn)
        settings = SimpleNamespace(min_speech_ms=300, min_audio_rms=0.0, min_confidence=0.0)
        self.assertEqual(runner_fn([], 16000, 120, None, settings), "speech_too_short")
