# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for TTS locale override schema, compatibility rules, and LocaleRoutingTTS."""

from __future__ import annotations

from threading import Event
from unittest.mock import Mock

import pytest

from src.config import overrides
from src.config.locale import (
    FOUR_LOCALE_MAIN_TTS_ENGINES,
    resolve_effective_tts_for_locale,
    validate_tts_locale_overrides,
)
from src.config.loader import dict_to_config
from src.config.schema import Config, TTSConfig
from src.tts.base import BaseTTS, State
from src.tts.engines import GoogleCloudTTS
from src.tts.factory import _ENGINE_MAP, create_tts_engine
from src.tts.router import LocaleRoutingTTS


def test_tts_config_variant_and_locale_overrides_defaults_and_round_trip(tmp_path, monkeypatch) -> None:
    default_tts = TTSConfig()
    assert default_tts.variant == ""
    assert default_tts.locale_overrides == {}

    overrides_path = tmp_path / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", overrides_path)

    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "edgetts"},
    }
    overrides.persist_runtime_overrides(cfg)

    loaded_dict = overrides.load_runtime_overrides()
    assert loaded_dict["tts"]["variant"] == ""
    assert loaded_dict["tts"]["locale_overrides"] == {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "edgetts"},
    }

    reloaded = dict_to_config(loaded_dict)
    assert reloaded.tts.type == "melotts"
    assert reloaded.tts.variant == ""
    assert reloaded.tts.locale_overrides == {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "edgetts"},
    }

    null_reloaded = dict_to_config({"tts": {"variant": None, "locale_overrides": None}})
    assert null_reloaded.tts.variant == ""
    assert null_reloaded.tts.locale_overrides == {}


def test_validate_tts_locale_overrides_enforces_engine_and_locale_compatibility() -> None:
    assert FOUR_LOCALE_MAIN_TTS_ENGINES == (
        "edgetts",
        "googletts",
        "melotts",
        "magpietts",
    )

    for main_engine in FOUR_LOCALE_MAIN_TTS_ENGINES:
        assert validate_tts_locale_overrides(main_engine, {}) == {}

    validated = validate_tts_locale_overrides(
        "edgetts",
        {
            "zh_tw": {"type": "magpietts"},
            "en_us": {"type": "googletts"},
            "ja-JP": {"type": "melotts"},
            "ko-KR": {"type": "edgetts"},
        },
    )
    assert validated == {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "googletts"},
        "ja-JP": {"type": "melotts"},
        "ko-KR": {"type": "edgetts"},
    }

    assert validate_tts_locale_overrides(
        "magpietts",
        {"zh-TW": {"type": "melotts"}},
    ) == {"zh-TW": {"type": "melotts"}}

    # Removed engines cannot be global main engine or override
    for removed in ("bluemagpie", "chatterbox"):
        with pytest.raises(ValueError):
            validate_tts_locale_overrides(removed, {})
        with pytest.raises(ValueError):
            validate_tts_locale_overrides("edgetts", {"zh-TW": {"type": removed}})

    # Invalid variant, unknown engine, or unsupported locale
    with pytest.raises(ValueError):
        validate_tts_locale_overrides(
            "edgetts",
            {"zh-TW": {"type": "magpietts", "variant": "v3"}},
        )
    with pytest.raises(ValueError):
        validate_tts_locale_overrides(
            "edgetts",
            {"fr-FR": {"type": "edgetts"}},
        )
    with pytest.raises(ValueError):
        validate_tts_locale_overrides(
            "edgetts",
            {"zh-TW": {"type": "unknown"}},
        )


def test_resolve_effective_tts_for_locale_applies_overrides_and_main_fallback() -> None:
    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "edgetts", "ref_file": "en-US-JennyNeural"},
    }
    cfg.conversation.locale = "ja-JP"

    zh_eff = resolve_effective_tts_for_locale(cfg, "zh-TW")
    assert zh_eff.locale == "zh-TW"
    assert zh_eff.type == "magpietts"
    assert zh_eff.variant == ""
    assert zh_eff.overridden is True

    en_eff = resolve_effective_tts_for_locale(cfg, "en_us")
    assert en_eff.locale == "en-US"
    assert en_eff.type == "edgetts"
    assert en_eff.overridden is True
    assert en_eff.ref_file == "en-US-JennyNeural"

    ja_eff = resolve_effective_tts_for_locale(cfg, None)
    assert ja_eff.locale == "ja-JP"
    assert ja_eff.type == "melotts"
    assert ja_eff.overridden is False

    ko_eff = resolve_effective_tts_for_locale(cfg, "ko-KR")
    assert ko_eff.locale == "ko-KR"
    assert ko_eff.type == "melotts"
    assert ko_eff.overridden is False

    cfg.tts.locale_overrides = {"zh-TW": {"type": "chatterbox", "variant": "turbo"}}
    with pytest.raises(ValueError):
        resolve_effective_tts_for_locale(cfg, "zh-TW")


class _FakeParent:
    def __init__(self) -> None:
        self.frames: list[tuple[object, dict]] = []
        self.failures: list[tuple[dict, str]] = []

    def put_audio_frame(self, frame, datainfo=None) -> bool:
        self.frames.append((frame, dict(datainfo or {})))
        return True

    def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
        self.failures.append((dict(eventpoint), str(reason)))

    def fragment_playback_ended(self, _eventpoint: dict) -> bool:
        return True


def test_factory_returns_direct_engine_when_overrides_empty_and_router_when_non_empty() -> None:
    parent = _FakeParent()
    direct_cfg = Config()
    direct_cfg.tts.type = "googletts"
    direct_cfg.tts.locale_overrides = {}

    direct_engine = create_tts_engine("googletts", direct_cfg, parent)
    assert isinstance(direct_engine, GoogleCloudTTS)
    assert not isinstance(direct_engine, LocaleRoutingTTS)

    routed_cfg = Config()
    routed_cfg.tts.type = "edgetts"
    routed_cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    routed_engine = create_tts_engine("edgetts", routed_cfg, parent)
    assert isinstance(routed_engine, LocaleRoutingTTS)

    bad_cfg = Config()
    bad_cfg.tts.type = "edgetts"
    bad_cfg.tts.locale_overrides = {"zh-TW": {"type": "chatterbox", "variant": "turbo"}}
    with pytest.raises(ValueError):
        create_tts_engine("edgetts", bad_cfg, parent)


def test_locale_routing_tts_lazy_instantiation_and_signature_reuse(monkeypatch) -> None:
    created: list[tuple[str, str, object]] = []
    calls: list[tuple[str, str, str, dict]] = []

    class _StubChildTTS(BaseTTS):
        def __init__(self, config, parent) -> None:
            super().__init__(config, parent)
            self.engine_type = config.tts.type
            self.variant = config.tts.variant
            self.flushed = False
            self.closed = False
            self.pending = False
            assert config.tts.locale_overrides == {}
            created.append((self.engine_type, self.variant, self))

        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            text, event = msg
            assert self.state == State.RUNNING
            calls.append((self.engine_type, self.variant, text, dict(event)))

        def flush_talk(self) -> None:
            super().flush_talk()
            self.flushed = True

        def has_pending_work(self) -> bool:
            return self.pending or super().has_pending_work()

        def close(self) -> None:
            self.closed = True

    monkeypatch.setitem(_ENGINE_MAP, "melotts", _StubChildTTS)
    monkeypatch.setitem(_ENGINE_MAP, "edgetts", _StubChildTTS)
    monkeypatch.setitem(_ENGINE_MAP, "magpietts", _StubChildTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "edgetts"},
    }
    cfg.conversation.locale = "ja-JP"

    router = create_tts_engine("melotts", cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)
    # Must be lazy: no child engines instantiated yet
    assert created == []

    router.txt_to_audio(("你好台灣", {"locale": "zh-TW", "turn_id": "t1"}))
    assert [(t, v) for t, v, _ in created] == [("magpietts", "")]

    router.txt_to_audio(("Hello US", {"locale": "en-US", "turn_id": "t2"}))
    assert [(t, v) for t, v, _ in created] == [
        ("magpietts", ""),
        ("edgetts", ""),
    ]

    # Missing locale falls back to config.conversation.locale ("ja-JP" -> main melotts)
    router.txt_to_audio(("こんにちは", {"turn_id": "t3"}))
    assert [(t, v) for t, v, _ in created] == [
        ("magpietts", ""),
        ("edgetts", ""),
        ("melotts", ""),
    ]

    # ko-KR gets its own child instance so child_config.conversation.locale stays accurate
    router.txt_to_audio(("안녕하세요", {"locale": "ko-KR", "turn_id": "t4"}))
    assert len(created) == 4

    assert [(t, v, txt, ev.get("locale")) for t, v, txt, ev in calls] == [
        ("magpietts", "", "你好台灣", "zh-TW"),
        ("edgetts", "", "Hello US", "en-US"),
        ("melotts", "", "こんにちは", "ja-JP"),
        ("melotts", "", "안녕하세요", "ko-KR"),
    ]


def test_locale_routing_tts_forwards_lifecycle_and_render_queue(monkeypatch) -> None:
    instances: dict[tuple[str, str], object] = {}

    class _StubLifecycleTTS(BaseTTS):
        def __init__(self, config, parent) -> None:
            super().__init__(config, parent)
            self.sig = (config.tts.type, config.tts.variant)
            self.flush_calls = 0
            self.close_calls = 0
            self.pending_override = False
            self.texts: list[str] = []
            instances[self.sig] = self

        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            self.texts.append(msg[0])

        def flush_talk(self) -> None:
            super().flush_talk()
            self.flush_calls += 1

        def has_pending_work(self) -> bool:
            return self.pending_override or super().has_pending_work()

        def close(self) -> None:
            self.close_calls += 1

    monkeypatch.setitem(_ENGINE_MAP, "melotts", _StubLifecycleTTS)
    monkeypatch.setitem(_ENGINE_MAP, "magpietts", _StubLifecycleTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    cfg.conversation.locale = "zh-TW"

    router = create_tts_engine("melotts", cfg, parent)
    assert router.has_pending_work() is False

    router.put_msg_txt("早安", {"turn_id": "t1", "generation": 1, "fragment_sequence": 0})
    assert router.has_pending_work() is True

    quit_event = Event()
    router.render(quit_event)
    # Wait briefly for worker thread to drain the queued item
    import time
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and (
        ("magpietts", "") not in instances or router.has_pending_work()
    ):
        time.sleep(0.01)

    child = instances[("magpietts", "")]
    assert child.texts == ["早安"]

    child.pending_override = True
    assert router.has_pending_work() is True
    child.pending_override = False
    assert router.has_pending_work() is False

    router.flush_talk()
    assert child.flush_calls == 1
    assert router.state == State.PAUSE

    # Subsequent turn works after flush_talk()
    router.put_msg_txt("晚安", {"turn_id": "t2", "generation": 2, "fragment_sequence": 0})
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and len(child.texts) < 2:
        time.sleep(0.01)
    assert child.texts == ["早安", "晚安"]

    quit_event.set()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and child.close_calls == 0:
        time.sleep(0.01)
    assert child.close_calls >= 1


def test_locale_routing_tts_never_falls_back_on_override_failure(monkeypatch) -> None:
    main_calls: list[str] = []

    class _MainTTS(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            main_calls.append(msg[0])

    class _RaisingOverrideTTS(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            raise RuntimeError("magpie worker crashed")

    monkeypatch.setitem(_ENGINE_MAP, "edgetts", _MainTTS)
    monkeypatch.setitem(_ENGINE_MAP, "magpietts", _RaisingOverrideTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "magpietts"},
        "en-US": {"type": "melotts"},
    }

    router = create_tts_engine("edgetts", cfg, parent)

    # Case 1: override child raises during txt_to_audio -> must notify failure, never fall back to edgetts
    event_zh = {"locale": "zh-TW", "turn_id": "t-zh", "generation": 1, "fragment_sequence": 0}
    router.txt_to_audio(("台灣你好", event_zh))
    assert main_calls == []
    assert len(parent.failures) == 1
    assert parent.failures[0][0]["turn_id"] == "t-zh"

    # Case 2: override child cannot be instantiated (melotts not in _ENGINE_MAP) -> must notify failure, never fall back
    monkeypatch.delitem(_ENGINE_MAP, "melotts", raising=False)
    event_en = {"locale": "en-US", "turn_id": "t-en", "generation": 1, "fragment_sequence": 1}
    router.txt_to_audio(("Hello", event_en))
    assert main_calls == []
    assert len(parent.failures) == 2
    assert parent.failures[1][0]["turn_id"] == "t-en"

    # Non-overridden locale still routes to main engine cleanly
    router.txt_to_audio(("こんにちは", {"locale": "ja-JP", "turn_id": "t-ja"}))
    assert main_calls == ["こんにちは"]


def test_locale_routing_tts_flush_talk_prevents_stale_child_state_overwrite() -> None:
    import threading
    import time

    started_calls: list[str] = []

    class _RaceChildTTS(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            if self.state != State.RUNNING:
                return
            started_calls.append(msg[0])

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    cfg.conversation.locale = "zh-TW"

    in_factory = Event()
    release_factory = Event()

    def _factory(engine_type: str, child_config, child_parent):
        in_factory.set()
        assert release_factory.wait(timeout=2.0)
        return _RaceChildTTS(child_config, child_parent)

    router = LocaleRoutingTTS(cfg, parent, engine_factory=_factory)
    assert hasattr(router, "_state_lock")

    # 1. flush_talk() arriving while txt_to_audio is creating child prevents synthesis
    t = threading.Thread(
        target=router.txt_to_audio,
        args=(("取消的句子", {"locale": "zh-TW", "turn_id": "t-cancelled"}),),
        daemon=True,
    )
    t.start()
    assert in_factory.wait(timeout=2.0)
    t_flush = threading.Thread(target=router.flush_talk, daemon=True)
    t_flush.start()
    time.sleep(0.02)
    release_factory.set()
    t_flush.join(timeout=2.0)
    t.join(timeout=2.0)
    assert started_calls == []
    assert router.state == State.PAUSE

    # 2. If flush_talk() holds _state_lock while txt_to_audio runs, child.state cannot be overwritten to RUNNING
    child = router._list_engines()[0]
    child.state = State.RUNNING
    router.state = State.RUNNING

    entered_child_check = Event()
    lock_acquired = router._state_lock.acquire(timeout=2.0)
    assert lock_acquired
    try:
        t2 = threading.Thread(
            target=lambda: (
                entered_child_check.set(),
                router.txt_to_audio(("競態測試", {"locale": "zh-TW", "turn_id": "t-race"})),
            ),
            daemon=True,
        )
        t2.start()
        assert entered_child_check.wait(timeout=2.0)
        time.sleep(0.02)
        # Simulate flush_talk completing while holding _state_lock
        router.state = State.PAUSE
        child.flush_talk()
    finally:
        router._state_lock.release()
    t2.join(timeout=2.0)
    assert child.state == State.PAUSE
    assert started_calls == []


def test_locale_routing_tts_prefetches_next_fragment_before_playback_end_and_cancels_on_flush(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time
    import numpy as np
    from src.tts.pcm_emitter import DirectFrameSink

    events: list[tuple] = []
    playback_ended_flags: dict[int, bool] = {0: False, 1: True}
    frag0_synth_done = Event()
    frag1_synth_started = Event()
    frag1_synth_done = Event()

    class _PrefetchChildTTS(BaseTTS):
        def __init__(self, config, parent) -> None:
            super().__init__(config, parent)
            self.flush_calls = 0

        def _synthesize_to_sink(self, msg: tuple[str, dict], sink, cancel_event: Event) -> None:
            text, ev = msg
            seq = int(ev.get("fragment_sequence", 0))
            events.append(("synth_start", seq, text))
            if seq == 1:
                frag1_synth_started.set()
            if cancel_event.is_set() or self.state != State.RUNNING:
                return
            sample = np.full(320, float(seq + 1) * 0.1, dtype=np.float32)
            sink.emit(sample, {**ev, "status": "start", "fragment_start": True, "fragment_end": True})
            events.append(("synth_emit", seq))
            if seq == 0:
                frag0_synth_done.set()
            elif seq == 1:
                frag1_synth_done.set()

        def flush_talk(self) -> None:
            super().flush_talk()
            self.flush_calls += 1

    class _BarrierParent:
        def __init__(self) -> None:
            self.frames: list[tuple[np.ndarray, dict]] = []
            self.frame_event = Event()

        def put_audio_frame(self, frame, datainfo=None) -> bool:
            ev = dict(datainfo or {})
            self.frames.append((frame, ev))
            events.append(("parent_emit", int(ev.get("fragment_sequence", -1))))
            if len(self.frames) >= 2:
                self.frame_event.set()
            return True

        def notify_fragment_synthesis_failed(self, eventpoint: dict, reason: str) -> None:
            raise AssertionError(f"Unexpected synthesis failure: {eventpoint} {reason}")

        def fragment_playback_ended(self, eventpoint: dict) -> bool:
            seq = int(eventpoint.get("fragment_sequence", 0))
            return playback_ended_flags.get(seq, True)

    monkeypatch.setitem(_ENGINE_MAP, "magpietts", _PrefetchChildTTS)

    parent = _BarrierParent()
    cfg = Config()
    cfg.tts.type = "melotts"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "magpietts"}}
    cfg.conversation.locale = "zh-TW"

    router = create_tts_engine("melotts", cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)

    quit_event = Event()
    router.render(quit_event)
    try:
        # Queue two fragments in the same turn while fragment 0 playback has NOT ended yet
        router.put_msg_txt("第一句", {"turn_id": "t-pf", "generation": 1, "fragment_sequence": 0})
        router.put_msg_txt("第二句", {"turn_id": "t-pf", "generation": 1, "fragment_sequence": 1})

        # Fragment 1 MUST prefetch and emit into parent FIFO in strict order without waiting
        # for fragment_playback_ended(0) == True
        assert frag0_synth_done.wait(timeout=2.0)
        assert frag1_synth_started.wait(timeout=2.0)
        assert frag1_synth_done.wait(timeout=2.0)
        assert parent.frame_event.wait(timeout=2.0)
        assert [ev["fragment_sequence"] for _f, ev in parent.frames] == [0, 1]

        # Wait briefly for worker loop to settle (once fragment 1 finishes playback_ended=True)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and router.has_pending_work():
            time.sleep(0.01)
        assert router.has_pending_work() is False

        # Flush cancels any buffered prefetch jobs cleanly
        class _SlowCancelChild(_PrefetchChildTTS):
            def _synthesize_to_sink(self, msg: tuple[str, dict], sink, cancel_event: Event) -> None:
                text, ev = msg
                seq = int(ev.get("fragment_sequence", 0))
                if seq == 10:
                    sink.emit(np.full(320, 0.1, dtype=np.float32), dict(ev))
                    cancel_event.wait(timeout=1.0)
                    return
                super()._synthesize_to_sink(msg, sink, cancel_event)

        router._engines.clear()
        monkeypatch.setitem(_ENGINE_MAP, "magpietts", _SlowCancelChild)
        playback_ended_flags[10] = False
        router.put_msg_txt("慢速句", {"turn_id": "t-cancel", "generation": 2, "fragment_sequence": 10})
        router.put_msg_txt("取消預取句", {"turn_id": "t-cancel", "generation": 2, "fragment_sequence": 11})
        time.sleep(0.05)
        router.flush_talk()
        assert router.state == State.PAUSE
        assert list(router.msgqueue.queue) == []
    finally:
        quit_event.set()


def test_locale_routing_tts_serializes_parent_adapter_swap_for_legacy_child() -> None:
    import threading
    import numpy as np

    orig_parent = _FakeParent()
    first_entered = Event()
    release_first = Event()
    second_entered = Event()
    overlapped = Event()
    active_lock = threading.Lock()
    active_count = 0

    class _SlowLegacyChild(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            nonlocal active_count
            text, ev = msg
            with active_lock:
                active_count += 1
                if active_count > 1:
                    overlapped.set()
            try:
                if text == "first":
                    first_entered.set()
                    release_first.wait(timeout=2.0)
                else:
                    second_entered.set()
                self.parent.put_audio_frame(np.zeros(320, dtype=np.float32), dict(ev))
            finally:
                with active_lock:
                    active_count -= 1

    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.conversation.locale = "zh-TW"
    router = LocaleRoutingTTS(
        cfg,
        orig_parent,
        engine_factory=lambda _t, c, p: _SlowLegacyChild(c, p),
    )
    router.state = State.RUNNING

    from src.tts.router import _RouterGatedFrameSink

    sink1 = _RouterGatedFrameSink(orig_parent)
    sink2 = _RouterGatedFrameSink(orig_parent)
    t1 = threading.Thread(
        target=router._synthesize_to_sink,
        args=(("first", {"locale": "zh-TW", "turn_id": "t1"}), sink1, Event()),
    )
    t2 = threading.Thread(
        target=router._synthesize_to_sink,
        args=(("second", {"locale": "zh-TW", "turn_id": "t2"}), sink2, Event()),
    )
    t1.start()
    assert first_entered.wait(timeout=2.0)
    t2.start()
    # Second call must wait for per-signature lock instead of racing on child.parent
    assert not second_entered.wait(timeout=0.1)
    release_first.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)

    assert not overlapped.is_set()
    sink1.release()
    sink2.release()
    assert [ev["turn_id"] for _f, ev in orig_parent.frames] == ["t1", "t2"]
    for engine in router._list_engines():
        assert engine.parent is orig_parent



