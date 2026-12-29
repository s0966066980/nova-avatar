# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Central pytest classification for Nova Avatar's product-area suites."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pytest


AREA_BY_FILE = {
    "test_conversation_settings.py": "conversation",
    "test_conversation_attachments.py": "conversation",
    "test_answer_board.py": "conversation",
    "test_assistant_profile.py": "llm",
    "test_auto_response_protocol.py": "conversation",
    "test_avatar_builder.py": "avatar",
    "test_avatar_import_detector_api.py": "avatar",
    "test_avatar_safe_loading.py": "avatar",
    "test_avatar_transition.py": "avatar",
    "test_avatar_performance.py": "avatar",
    "test_avatar_speech_vad_webrtc_fixes.py": "avatar",
    "test_branding_compliance.py": "governance",
    "test_cloud_llm.py": "llm",
    "test_concurrent_preparation.py": "conversation",
    "test_cwa_weather.py": "conversation",
    "test_daily_log.py": "runtime",
    "test_deferred_settings.py": "runtime",
    "test_docker_deployment_contract.py": "governance",
    "test_dockerfile_and_entrypoint.py": "governance",
    "test_edge_connection.py": "speech",
    "test_edge_tts_worker.py": "speech",
    "test_editable_llm_rules.py": "llm",
    "test_embedding_supervisor.py": "llm",
    "test_face_detectors.py": "avatar",
    "test_file_utils.py": "runtime",
    "test_first_fragment_exception.py": "conversation",
    "test_first_sentence_rule.py": "llm",
    "test_google_tts_auth.py": "speech",
    "test_google_tts_engine.py": "speech",
    "test_google_tts_settings.py": "runtime",
    "test_health_route.py": "runtime",
    "test_integration_check.py": "governance",
    "test_jetson_weather_integration.py": "conversation",
    "test_knowledge_chunking.py": "llm",
    "test_knowledge_routes.py": "llm",
    "test_knowledge_scope.py": "llm",
    "test_knowledge_service.py": "llm",
    "test_knowledge_turn_integration.py": "conversation",
    "test_legacy_engine_removal.py": "runtime",
    "test_live_llm_board_contract.py": "conversation",
    "test_llamacpp.py": "llm",
    "test_lfm_protocol.py": "llm",
    "test_llm_router.py": "llm",
    "test_llm_text_normalizer.py": "llm",
    "test_magpie_tts.py": "speech",
    "test_media_fencing.py": "conversation",
    "test_mouth_continuity.py": "avatar",
    "test_mouth_quality.py": "avatar",
    "test_multilingual_llm_stt.py": "llm",
    "test_multilingual_tts.py": "speech",
    "test_musetalk_preprocessing.py": "avatar",
    "test_musetalk_weights_api.py": "avatar",
    "test_musetalk_weights_core.py": "avatar",
    "test_neural_tts_settings.py": "speech",
    "test_neural_tts_setup.py": "speech",
    "test_optional_runtime_extras.py": "runtime",
    "test_playback_commit.py": "conversation",
    "test_proximity.py": "runtime",
    "test_prune_trash.py": "governance",
    "test_realtime_avatar.py": "avatar",
    "test_remove_prerecorded.py": "avatar",
    "test_reply_streaming.py": "conversation",
    "test_reply_latency.py": "conversation",
    "test_response_protocol.py": "conversation",
    "test_runtime_path_separation.py": "runtime",
    "test_runtime_settings.py": "runtime",
    "test_scene_background.py": "avatar",
    "test_settings_split.py": "runtime",
    "test_single_origin_server.py": "runtime",
    "test_skill_update.py": "governance",
    "test_speech_timing.py": "conversation",
    "test_ssl_certs.py": "runtime",
    "test_stage_greeting_ai.py": "conversation",
    "test_stage_greeting_runtime.py": "conversation",
    "test_stage_idle_reset.py": "conversation",
    "test_stage_takeover.py": "runtime",
    "test_tts_locale_router.py": "speech",
    "test_vad.py": "speech",
    "test_voice_package.py": "conversation",
    "test_voice_session.py": "conversation",
    "test_voice_soak.py": "conversation",
    "test_weather_context.py": "conversation",
    "test_weather_keywords.py": "conversation",
    "test_webrtc_lifecycle.py": "runtime",
    "test_video_settings.py": "runtime",
    "test_voice_test_history.py": "conversation",
    "test_whisper_asr.py": "speech",
}

LIVE_FILES = frozenset({"test_live_llm_board_contract.py"})

SLOW_TESTS = frozenset(
    {
        "tests/test_edge_tts_worker.py::EdgeTTSWorkerTests::test_all_queued_fragments_begin_synthesis_before_first_finishes",
        "tests/test_edge_tts_worker.py::EdgeTTSWorkerTests::test_first_fragment_pcm_does_not_wait_for_the_next_edge_request",
        "tests/test_edge_tts_worker.py::EdgeTTSWorkerTests::test_flush_talk_drops_prefetched_fragment_audio",
        "tests/test_media_fencing.py::MuseTalkEnvelopePropagationTests::test_batch_cancelled_during_gpu_inference_cannot_publish_results",
        "tests/test_reply_streaming.py::BaselineReplayHarnessTests::test_fake_replay_is_reproducible_content_free_and_judges_slos",
    }
)


def _matching_markers(item: pytest.Item) -> Iterable[str]:
    file_name = item.path.name
    area = AREA_BY_FILE.get(file_name)
    if area:
        yield area
    if file_name in LIVE_FILES:
        yield "live"
    if item.nodeid.replace("\\", "/") in SLOW_TESTS:
        yield "slow"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    unclassified = set()
    for item in items:
        if item.path.name.startswith("test_") and item.path.name not in AREA_BY_FILE:
            unclassified.add(item.path.name)
            continue
        for marker in _matching_markers(item):
            item.add_marker(marker)

    if unclassified:
        names = ", ".join(sorted(unclassified))
        raise pytest.UsageError(
            f"Unclassified test modules: {names}. Add them to tests/conftest.py."
        )


@pytest.fixture(autouse=True)
def _voice_test_history_in_tmp(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Keep tests from reading, moving or writing the venue's real voice-test history."""
    monkeypatch.setenv(
        "NOVA_AVATAR_VOICE_TEST_HISTORY",
        str(tmp_path_factory.mktemp("voice-history") / "history.json"),
    )


@pytest.fixture(autouse=True)
def _isolate_runtime_state_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Isolate runtime state writes so unpatched tests never touch real config/runtime_overrides.yaml."""
    monkeypatch.setenv("NOVA_AVATAR_STATE_DIR", str(tmp_path / "state"))
