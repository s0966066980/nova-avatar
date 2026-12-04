# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Per-answer ledger of TTS fragments: registered, played and ended.

Pure data with no event loop. TTS and renderer threads update it, so every
compound read or write runs under one re-entrant lock; ``llm_finished`` is a
plain flag the session sets without the lock, as it always has.
"""
from __future__ import annotations

from threading import RLock
from typing import Optional

from nova_core.utils.spoken_text import join_spoken_fragments


class FragmentLedger:
    def __init__(self) -> None:
        self.lock = RLock()
        self.texts: dict[int, str] = {}
        self.played_sequences: set[int] = set()
        self.ended_sequences: set[int] = set()
        self.played: list[str] = []
        self.llm_finished = False

    def reset(self) -> None:
        """Forget every fragment registered for the previous answer."""
        with self.lock:
            self.texts.clear()
            self.played_sequences.clear()
            self.ended_sequences.clear()
            self.played.clear()
            self.llm_finished = False

    def register(self, sequence: int, text: str) -> None:
        with self.lock:
            self.texts.setdefault(sequence, str(text))

    def is_empty(self) -> bool:
        with self.lock:
            return not self.texts

    def has_registered(self, sequence: int) -> bool:
        with self.lock:
            return sequence in self.texts

    def is_committed(self, sequence: int) -> bool:
        with self.lock:
            return sequence in self.played_sequences

    def is_ended(self, sequence: int) -> bool:
        with self.lock:
            return sequence in self.ended_sequences

    def mark_played(
        self, sequence: int, *, active: bool, end: bool
    ) -> tuple[Optional[str], bool]:
        """Commit a fragment on its first active frame and end it on request.

        Returns ``(committed_text, ended)``; ``committed_text`` is set only
        on the call that first commits the fragment.
        """
        committed_text = None
        ended = False
        with self.lock:
            if active and sequence not in self.played_sequences:
                text = self.texts.get(sequence)
                if text is not None:
                    self.played_sequences.add(sequence)
                    self.played.append(text)
                    committed_text = text
            if (
                end
                and sequence in self.played_sequences
                and sequence not in self.ended_sequences
            ):
                self.ended_sequences.add(sequence)
                ended = True
        return committed_text, ended

    @property
    def played_text(self) -> str:
        with self.lock:
            return join_spoken_fragments(self.played)

    def all_ended(self) -> bool:
        with self.lock:
            registered = set(self.texts)
            if not registered:
                return True
            return self.llm_finished and registered.issubset(self.ended_sequences)

    def has_unended(self) -> bool:
        with self.lock:
            return (
                self.llm_finished
                and bool(self.texts)
                and not set(self.texts).issubset(self.ended_sequences)
            )
