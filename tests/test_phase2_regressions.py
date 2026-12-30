# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for Phase 2 live bug fixes and previously under-tested seams."""
from __future__ import annotations

import asyncio
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from docx import Document as DocxDocument

from src.config.schema import Config
from src.knowledge.parsers import _parse_docx
from src.llm.router import ReplyMode
from src.llm.response_protocol import ResponseProtocolParser
from src.server.reply_streaming.circuit_breaker import circuit_open_reply
from src.server.settings.llm import validate_assistant_profile
from src.server.voice import playback


def _feed_chunked(parser: ResponseProtocolParser, text: str, step: int) -> list[str]:
    out: list[str] = []
    if step <= 0:
        out.extend(parser.feed(text))
    else:
        for i in range(0, len(text), step):
            out.extend(parser.feed(text[i : i + step]))
    tail, _ = parser.flush()
    out.extend(tail)
    return out


@pytest.mark.parametrize("step", [1, 2, 3, 0])
def test_response_protocol_preserves_citations_and_chinese_words(step):
    samples = [
        ("[[MODE:SIMPLE]]\n[[SPEECH]]\n根據官網 [1]，票價 200 元。\n[[END]]", "根據官網 [1]，票價 200 元。"),
        ("[[MODE:SIMPLE]]\n[[SPEECH]]\n[1] 官網寫著票價 200 元。\n[[END]]", "[1] 官網寫著票價 200 元。"),
        (
            "[[MODE:SIMPLE]]\n[[SPEECH]]\n依照公開資料：票價 200 元。[2] 另見看板：售票口。\n[[END]]",
            "依照公開資料：票價 200 元。[2] 另見看板：售票口。",
        ),
    ]
    for raw, expected in samples:
        parser = ResponseProtocolParser(mode=ReplyMode.AUTO)
        out = "".join(_feed_chunked(parser, raw, step))
        assert expected.replace("\n", "") in out.replace("\n", "")


@pytest.mark.parametrize("step", [1, 2, 3, 0])
def test_response_protocol_still_suppresses_raw_json_arrays_and_objects(step):
    raw = '[[MODE:SIMPLE]]\n[[SPEECH]]\n這裡有結論。[{"title":"項目","body":"說明"}]\n[[END]]'
    parser = ResponseProtocolParser(mode=ReplyMode.AUTO)
    out = "".join(_feed_chunked(parser, raw, step))
    assert "這裡有結論。" in out
    assert "title" not in out


def test_assistant_profile_and_circuit_breaker_support_four_locales():
    for locale in ("zh-TW", "en-US", "ja-JP", "ko-KR"):
        validated = validate_assistant_profile(
            {
                "assistant_name": "Nova",
                "system_prompt": "Helpful assistant.",
                "restriction_prompt": "",
                "output_locale": locale,
                "enforce_output_locale": True,
                "forbidden_self_names": [],
            }
        )
        assert validated["output_locale"] == locale
        reply = circuit_open_reply(locale)
        assert isinstance(reply, str) and reply.strip()
    assert circuit_open_reply("ja-JP") != circuit_open_reply("zh-TW")
    assert circuit_open_reply("ko-KR") != circuit_open_reply("zh-TW")


def test_melotts_background_prewarm_passes_voice_kwarg():
    from src.server.app import _start_melotts_background_locales_prewarm

    cfg = Config()
    cfg.tts.type = "melotts"
    calls = []

    def fake_prewarm(*, voice, config):
        calls.append(voice)

    with patch("src.tts.engines.melo.resolve_melotts_python", return_value=Path("/usr/bin/python3")), patch(
        "src.tts.engines.melo.prewarm_melotts", side_effect=fake_prewarm
    ):
        worker = _start_melotts_background_locales_prewarm(cfg)
        assert worker is not None
        worker.join(timeout=2)

    assert "EN-US" in calls
    assert "JP" in calls
    assert "KR" in calls
    assert "ZH" not in calls


def test_fragment_playback_committed_rejects_stale_generation():
    from threading import RLock

    session = SimpleNamespace(
        _fragment_lock=RLock(),
        _played_fragment_sequences={0},
        accepts_media=lambda ep, _stage: ep.get("turn_id") == "turn-2" and ep.get("generation") == 2,
    )
    assert playback.fragment_playback_committed(
        session, {"turn_id": "turn-2", "generation": 2, "fragment_sequence": 0}
    ) is True
    assert playback.fragment_playback_committed(
        session, {"turn_id": "turn-1", "generation": 1, "fragment_sequence": 0}
    ) is False


def test_push_to_talk_works_with_vad_disabled():
    from src.server.voice_session import VoiceTurnSession
    from src.vad.segmenter import VADSegmenter

    cfg = Config()
    cfg.vad.enabled = False
    avatar = SimpleNamespace(
        config=cfg,
        sessionid=1,
        configure_media_fence=lambda **_kw: None,
        put_audio_frame=lambda *_a, **_kw: None,
        flush_talk=lambda: None,
    )
    session = VoiceTurnSession(1, cfg, avatar, presenter="console")
    emitted = []
    session.attach_event_sink(lambda msg: emitted.append(msg))
    assert session._hands_free() is False

    # Console talk-button down opens gate even when VAD is disabled.
    session._segmenter = Mock(spec=VADSegmenter)
    session._segmenter.is_speaking = True
    session._segmenter.process.return_value = []
    session._asr = Mock()
    session.handle_control('{"type":"capture","enabled":true}')
    assert session._talk_held is True
    assert session._gate_open is True

    # Verify VADSegmenter honours ends_on_silence=False while held.
    fake_vad = SimpleNamespace(frame_ms=20, frame_samples=320, is_speech=lambda _frame: False)
    seg = VADSegmenter(fake_vad, speech_start_ms=20, min_speech_ms=20, min_silence_ms=40, speech_pad_ms=0)
    seg.ends_on_silence = False
    seg._triggered = True
    seg._segment = [b"\x01\x00" * 320]
    seg._seg_speech_frames = 2
    assert list(seg.process(seg._segment[0])) == []
    session.handle_control('{"type":"capture","enabled":false,"finalize":false}')
    assert session._talk_held is False
    assert session._gate_open is False


def test_docx_preserves_paragraph_and_table_reading_order():
    doc = DocxDocument()
    doc.add_paragraph("第一段")
    tbl = doc.add_table(rows=1, cols=2)
    tbl.cell(0, 0).text = "欄位A"
    tbl.cell(0, 1).text = "數值1"
    doc.add_paragraph("第二段")
    buf = io.BytesIO()
    doc.save(buf)

    parsed = _parse_docx(buf.getvalue())
    i1 = parsed.index("第一段")
    it = parsed.index("欄位A | 數值1")
    i2 = parsed.index("第二段")
    assert i1 < it < i2


def test_weather_stage3_validation_strips_hallucinated_town_and_rejects_huge_output():
    from src.weather.routing import WeatherRouteError, route_question

    cfg = Config()
    fake_client = Mock()
    fake_clients = SimpleNamespace(get=lambda *_a: fake_client, close=lambda: None)
    fake_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content='<think>ok</think>\n```json\n{"route":"specialist","county":"臺北市","town":"虛構鎮","kind":"forecast","start_date":"","end_date":"","clarification":"","context":""}\n```'
                )
            )
        ]
    )
    decision = route_question(
        cfg,
        None,
        "main",
        "台北這幾天需要注意什麼穿搭？",
        [],
        {},
        clients=fake_clients,
    )
    assert decision["county"] == "臺北市"
    assert decision["town"] == ""

    fake_client.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="x" * 6500))]
    )
    with pytest.raises(WeatherRouteError):
        route_question(
            cfg,
            None,
            "main",
            "這週末適合出門嗎？",
            [],
            {},
            clients=fake_clients,
        )


def test_process_frames_handles_single_audio_frame():
    """Confirm BaseAvatar.process_frames does not index audio_frames[1] blindly."""
    from src.avatars.base import BaseAvatar
    import inspect

    src = inspect.getsource(BaseAvatar.process_frames)
    assert "audio_frames[1]" not in src


def test_llamacpp_oom_step_down_retry(tmp_path):
    from src.llm import llamacpp

    fake_gguf = tmp_path / "model.gguf"
    fake_gguf.write_bytes(b"GGUF")
    attempts = []

    def fake_popen(cmd, **_kw):
        if "-ngl" in cmd:
            attempts.append(cmd[cmd.index("-ngl") + 1])
        proc = Mock()
        proc.poll.return_value = None
        proc.pid = 12345
        return proc

    wait_calls = 0

    def fake_wait(*_args, **_kwargs):
        nonlocal wait_calls
        wait_calls += 1
        if wait_calls == 1:
            raise RuntimeError("cuda malloc failed")

    old_proc = llamacpp._server_proc
    try:
        llamacpp._server_proc = None
        with patch.object(llamacpp, "server_status", return_value={"running": False}), patch.object(
            llamacpp, "find_llama_server", return_value=Path("/usr/bin/llama-server")
        ), patch.object(llamacpp, "resolve_gguf", return_value=fake_gguf), patch.object(
            llamacpp, "suggest_gpu_layers", return_value=20
        ), patch.object(llamacpp, "has_cuda_backend", return_value=True), patch.object(
            llamacpp, "_wait_until_ready", side_effect=fake_wait
        ), patch.object(llamacpp, "subprocess") as fake_sub, patch.object(
            llamacpp, "_tail_log", return_value="cuda malloc failed"
        ), patch.object(llamacpp, "_stop_owned_server"):
            fake_sub.Popen.side_effect = fake_popen
            fake_sub.DEVNULL = -3
            llamacpp.ensure_server("model.gguf")
    finally:
        llamacpp._server_proc = old_proc

    assert attempts == ["20", "10"]


def test_scene_animated_gif_advances_and_closes_cleanly(tmp_path):
    from PIL import Image
    from src.scene.service import _BackgroundSource

    gif_path = tmp_path / "anim.gif"
    f1 = Image.new("RGB", (32, 32), (255, 0, 0))
    f2 = Image.new("RGB", (32, 32), (0, 0, 255))
    f1.save(gif_path, save_all=True, append_images=[f2], duration=30, loop=0)

    src = _BackgroundSource(gif_path)
    try:
        frame = src.frame(32, 32)
        assert frame is not None and frame.shape == (32, 32, 3)
    finally:
        src.close()
    assert src._stop.is_set()


def test_legacy_ai_greeting_keys_ignored_on_config_load():
    from src.config.loader import dict_to_config

    cfg = dict_to_config(
        {
            "stage": {
                "welcome_text": "歡迎",
                "welcome_mode": "ai",
                "welcome_prompt": "ignored",
                "recommended_prompts_mode": "ai",
                "recommended_prompts_prompt": "ignored",
            }
        }
    )
    assert cfg.stage.welcome_text == "歡迎"
    assert not hasattr(cfg.stage, "welcome_mode")


def test_whisper_transcribe_pcm_skips_temp_wav_file():
    import numpy as np
    from src.asr.engines.whisper import WhisperASR

    asr = object.__new__(WhisperASR)
    asr.language = "zh"
    asr.ensure_ready = lambda: None
    asr._save_temp_audio = Mock(side_effect=AssertionError("must not write temp wav"))
    captured = {}

    def fake_transcribe(audio_input, **kwargs):
        captured["input"] = audio_input
        captured["kwargs"] = kwargs
        return [SimpleNamespace(start=0.0, end=0.5, text="你好", avg_logprob=-0.1)], SimpleNamespace(language="zh")

    asr.model = SimpleNamespace(transcribe=fake_transcribe)
    out = asr.transcribe_pcm(np.array([0, 16384, -16384], dtype=np.int16), 16000, language="zh-TW")
    assert out["text"] == "你好"
    assert isinstance(captured["input"], np.ndarray)
    assert captured["input"].dtype == np.float32
    assert captured["kwargs"]["condition_on_previous_text"] is False
    asr._save_temp_audio.assert_not_called()


def test_process_frames_handles_single_element_audio_frames_behaviorally():
    import queue
    from threading import Event
    import numpy as np
    from src.avatars.base import BaseAvatar

    for frame_type, expect_paste in ((0, True), (1, False)):
        avatar = BaseAvatar.__new__(BaseAvatar)
        avatar.config = SimpleNamespace(
            sessionid=7,
            video=SimpleNamespace(max_height=0),
            reply_streaming=SimpleNamespace(decoupled_audio_clock=True),
        )
        avatar.res_frame_queue = queue.Queue()
        avatar._green_screen = False
        avatar.custom_index = {}
        avatar.frame_list_cycle = [np.zeros((8, 8, 3), dtype=np.uint8)]
        avatar.accepts_media = lambda *_a, **_kw: True
        avatar.record_stale_drop = lambda *_a, **_kw: None
        avatar.mark_stage_end = lambda *_a, **_kw: None
        avatar.record_audio_data = lambda *_a, **_kw: None
        avatar.record_video_data = lambda *_a, **_kw: None
        avatar._compose_avatar_transition = lambda frame, **_kw: frame
        paste_calls = []

        def fake_paste(res_frame, idx):
            paste_calls.append(idx)
            return np.zeros((8, 8, 3), dtype=np.uint8)

        avatar.paste_back_frame = fake_paste
        quit_event = Event()
        avatar.res_frame_queue.put(
            (
                np.zeros((8, 8, 3), dtype=np.uint8),
                0,
                [(np.zeros(320, dtype=np.float32), frame_type, {"turn_id": "t1", "generation": 1})],
            )
        )

        def fake_enqueue(*_a, **_kw):
            quit_event.set()
            return True

        with patch("src.avatars.base.enqueue_media_frame", side_effect=fake_enqueue):
            avatar.process_frames(quit_event, loop=None, audio_track=None, video_track=None)

        assert (len(paste_calls) == 1) is expect_paste
