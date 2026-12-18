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
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    overrides.persist_runtime_overrides(cfg)

    loaded_dict = overrides.load_runtime_overrides()
    assert loaded_dict["tts"]["variant"] == "multilingual"
    assert loaded_dict["tts"]["locale_overrides"] == {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }

    reloaded = dict_to_config(loaded_dict)
    assert reloaded.tts.type == "chatterbox"
    assert reloaded.tts.variant == "multilingual"
    assert reloaded.tts.locale_overrides == {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }

    null_reloaded = dict_to_config({"tts": {"variant": None, "locale_overrides": None}})
    assert null_reloaded.tts.variant == ""
    assert null_reloaded.tts.locale_overrides == {}


def test_validate_tts_locale_overrides_enforces_engine_and_locale_compatibility() -> None:
    assert FOUR_LOCALE_MAIN_TTS_ENGINES == (
        "edgetts",
        "googletts",
        "melotts",
        "chatterbox",
    )

    for main_engine in FOUR_LOCALE_MAIN_TTS_ENGINES:
        assert validate_tts_locale_overrides(main_engine, {}) == {}

    validated = validate_tts_locale_overrides(
        "edgetts",
        {
            "zh_tw": {"type": "bluemagpie", "variant": "V1"},
            "en_us": {"type": "chatterbox", "variant": "Turbo"},
            "ja-JP": {"type": "chatterbox", "variant": "multilingual"},
            "ko-KR": {"type": "chatterbox", "variant": ""},
        },
    )
    assert validated == {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
        "ja-JP": {"type": "chatterbox", "variant": "multilingual"},
        "ko-KR": {"type": "chatterbox"},
    }

    assert validate_tts_locale_overrides(
        "chatterbox",
        {"zh-TW": {"type": "bluemagpie", "variant": "v2"}},
        main_variant="multilingual",
    ) == {"zh-TW": {"type": "bluemagpie", "variant": "v2"}}

    # Single-locale engines/variants cannot be global main engine
    with pytest.raises(ValueError):
        validate_tts_locale_overrides("bluemagpie", {})
    with pytest.raises(ValueError):
        validate_tts_locale_overrides("chatterbox", {}, main_variant="turbo")

    # bluemagpie only allowed in zh-TW
    for bad_locale in ("en-US", "ja-JP", "ko-KR"):
        with pytest.raises(ValueError):
            validate_tts_locale_overrides(
                "edgetts",
                {bad_locale: {"type": "bluemagpie", "variant": "v1"}},
            )

    # chatterbox turbo only allowed in en-US
    for bad_locale in ("zh-TW", "ja-JP", "ko-KR"):
        with pytest.raises(ValueError):
            validate_tts_locale_overrides(
                "edgetts",
                {bad_locale: {"type": "chatterbox", "variant": "turbo"}},
            )

    # Invalid variant, unknown engine, or unsupported locale
    with pytest.raises(ValueError):
        validate_tts_locale_overrides(
            "edgetts",
            {"zh-TW": {"type": "bluemagpie", "variant": "v3"}},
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
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo", "ref_file": "custom_en"},
    }
    cfg.conversation.locale = "ja-JP"

    zh_eff = resolve_effective_tts_for_locale(cfg, "zh-TW")
    assert zh_eff.locale == "zh-TW"
    assert zh_eff.type == "bluemagpie"
    assert zh_eff.variant == "v1"
    assert zh_eff.overridden is True

    en_eff = resolve_effective_tts_for_locale(cfg, "en_us")
    assert en_eff.locale == "en-US"
    assert en_eff.type == "chatterbox"
    assert en_eff.variant == "turbo"
    assert en_eff.overridden is True
    assert en_eff.ref_file == "custom_en"

    ja_eff = resolve_effective_tts_for_locale(cfg, None)
    assert ja_eff.locale == "ja-JP"
    assert ja_eff.type == "chatterbox"
    assert ja_eff.variant == "multilingual"
    assert ja_eff.overridden is False

    ko_eff = resolve_effective_tts_for_locale(cfg, "ko-KR")
    assert ko_eff.locale == "ko-KR"
    assert ko_eff.type == "chatterbox"
    assert ko_eff.variant == "multilingual"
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
    routed_cfg.tts.locale_overrides = {"zh-TW": {"type": "bluemagpie", "variant": "v1"}}
    routed_engine = create_tts_engine("edgetts", routed_cfg, parent)
    assert isinstance(routed_engine, LocaleRoutingTTS)

    bad_cfg = Config()
    bad_cfg.tts.type = "edgetts"
    bad_cfg.tts.locale_overrides = {"en-US": {"type": "bluemagpie", "variant": "v1"}}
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

    monkeypatch.setitem(_ENGINE_MAP, "chatterbox", _StubChildTTS)
    monkeypatch.setitem(_ENGINE_MAP, "bluemagpie", _StubChildTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }
    cfg.conversation.locale = "ja-JP"

    router = create_tts_engine("chatterbox", cfg, parent)
    assert isinstance(router, LocaleRoutingTTS)
    # Must be lazy: no child engines instantiated yet
    assert created == []

    router.txt_to_audio(("你好台灣", {"locale": "zh-TW", "turn_id": "t1"}))
    assert [(t, v) for t, v, _ in created] == [("bluemagpie", "v1")]

    router.txt_to_audio(("Hello US", {"locale": "en-US", "turn_id": "t2"}))
    assert [(t, v) for t, v, _ in created] == [
        ("bluemagpie", "v1"),
        ("chatterbox", "turbo"),
    ]

    # Missing locale falls back to config.conversation.locale ("ja-JP" -> main chatterbox multilingual)
    router.txt_to_audio(("こんにちは", {"turn_id": "t3"}))
    assert [(t, v) for t, v, _ in created] == [
        ("bluemagpie", "v1"),
        ("chatterbox", "turbo"),
        ("chatterbox", "multilingual"),
    ]

    # ko-KR shares ("chatterbox", "multilingual") signature -> reuses existing instance
    router.txt_to_audio(("안녕하세요", {"locale": "ko-KR", "turn_id": "t4"}))
    assert len(created) == 3

    assert [(t, v, txt, ev.get("locale")) for t, v, txt, ev in calls] == [
        ("bluemagpie", "v1", "你好台灣", "zh-TW"),
        ("chatterbox", "turbo", "Hello US", "en-US"),
        ("chatterbox", "multilingual", "こんにちは", "ja-JP"),
        ("chatterbox", "multilingual", "안녕하세요", "ko-KR"),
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

    monkeypatch.setitem(_ENGINE_MAP, "chatterbox", _StubLifecycleTTS)
    monkeypatch.setitem(_ENGINE_MAP, "bluemagpie", _StubLifecycleTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "chatterbox"
    cfg.tts.variant = "multilingual"
    cfg.tts.locale_overrides = {"zh-TW": {"type": "bluemagpie", "variant": "v2"}}
    cfg.conversation.locale = "zh-TW"

    router = create_tts_engine("chatterbox", cfg, parent)
    assert router.has_pending_work() is False

    router.put_msg_txt("早安", {"turn_id": "t1", "generation": 1, "fragment_sequence": 0})
    assert router.has_pending_work() is True

    quit_event = Event()
    router.render(quit_event)
    # Wait briefly for worker thread to drain the queued item
    import time
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and (
        ("bluemagpie", "v2") not in instances or router.has_pending_work()
    ):
        time.sleep(0.01)

    bm = instances[("bluemagpie", "v2")]
    assert bm.texts == ["早安"]

    bm.pending_override = True
    assert router.has_pending_work() is True
    bm.pending_override = False
    assert router.has_pending_work() is False

    router.flush_talk()
    assert bm.flush_calls == 1
    assert router.state == State.PAUSE

    # Subsequent turn works after flush_talk()
    router.put_msg_txt("晚安", {"turn_id": "t2", "generation": 2, "fragment_sequence": 0})
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and len(bm.texts) < 2:
        time.sleep(0.01)
    assert bm.texts == ["早安", "晚安"]

    quit_event.set()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and bm.close_calls == 0:
        time.sleep(0.01)
    assert bm.close_calls >= 1


def test_locale_routing_tts_never_falls_back_on_override_failure(monkeypatch) -> None:
    main_calls: list[str] = []

    class _MainTTS(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            main_calls.append(msg[0])

    class _RaisingOverrideTTS(BaseTTS):
        def txt_to_audio(self, msg: tuple[str, dict]) -> None:
            raise RuntimeError("bluemagpie worker crashed")

    monkeypatch.setitem(_ENGINE_MAP, "edgetts", _MainTTS)
    monkeypatch.setitem(_ENGINE_MAP, "bluemagpie", _RaisingOverrideTTS)

    parent = _FakeParent()
    cfg = Config()
    cfg.tts.type = "edgetts"
    cfg.tts.locale_overrides = {
        "zh-TW": {"type": "bluemagpie", "variant": "v1"},
        "en-US": {"type": "chatterbox", "variant": "turbo"},
    }

    router = create_tts_engine("edgetts", cfg, parent)

    # Case 1: override child raises during txt_to_audio -> must notify failure, never fall back to edgetts
    event_zh = {"locale": "zh-TW", "turn_id": "t-zh", "generation": 1, "fragment_sequence": 0}
    router.txt_to_audio(("台灣你好", event_zh))
    assert main_calls == []
    assert len(parent.failures) == 1
    assert parent.failures[0][0]["turn_id"] == "t-zh"

    # Case 2: override child cannot be instantiated (chatterbox not in _ENGINE_MAP) -> must notify failure, never fall back
    monkeypatch.delitem(_ENGINE_MAP, "chatterbox", raising=False)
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
    cfg.tts.locale_overrides = {"zh-TW": {"type": "bluemagpie", "variant": "v1"}}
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

