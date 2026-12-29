# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Tests for opt-in cloud OpenAI-compatible LLM integration and secret isolation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from openai import AuthenticationError, BadRequestError, NotFoundError, RateLimitError
import pytest

from src.config import overrides
from src.config.schema import Config
from src.llm.cloud_presets import (
    CloudLLMError,
    DEFAULT_KEYLESS_TOKEN,
    match_cloud_preset,
    resolve_cloud_key_status,
    resolve_llm_api_key,
    strip_ollama_extra_body,
)
from src.llm.engines.openai import OpenAILLM
from src.llm.history import HistoryTurnState
from src.llm.service import _session_llm_instances, llm_response
from src.server.runtime_settings import (
    SettingsError,
    apply_llm_model,
    current_snapshot,
    fetch_llm_catalog,
)


def _openai_status_error(cls, status_code: int, message: str):
    request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
    response = httpx.Response(status_code=status_code, request=request, json={"error": {"message": message}})
    return cls(message=message, response=response, body={"error": {"message": message}})


def test_cloud_preset_matching_handles_trailing_slash_and_deepseek_alias():
    assert match_cloud_preset("https://generativelanguage.googleapis.com/v1beta/openai/") == "gemini"
    assert match_cloud_preset("https://generativelanguage.googleapis.com/v1beta/openai") == "gemini"
    assert match_cloud_preset("https://api.groq.com/openai/v1") == "groq"
    assert match_cloud_preset("https://openrouter.ai/api/v1/") == "openrouter"
    assert match_cloud_preset("https://api.cerebras.ai/v1") == "cerebras"
    assert match_cloud_preset("https://api.mistral.ai/v1") == "mistral"
    assert match_cloud_preset("https://api.deepseek.com") == "deepseek"
    assert match_cloud_preset("https://api.deepseek.com/v1") == "deepseek"
    assert match_cloud_preset("https://api.openai.com/v1") == "openai"
    assert match_cloud_preset("http://127.0.0.1:9000/v1") == "custom"


def test_credential_precedence_and_symlink_rejection(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NOVA_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_LLM_API_KEY", raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    env_file = config_dir / "llm.env"
    env_file.write_text(
        'NOVA_LLM_API_KEY=fallback-key\nNOVA_GEMINI_API_KEY="file-gemini-key"\n',
        encoding="utf-8",
    )

    status = resolve_cloud_key_status(preset_id="gemini", project_root=tmp_path)
    assert status["configured"] is True
    assert status["api_key"] == "file-gemini-key"
    assert status["source"] == "config/llm.env (NOVA_GEMINI_API_KEY)"

    # OS env overrides config/llm.env
    monkeypatch.setenv("NOVA_GEMINI_API_KEY", "os-gemini-key")
    status_env = resolve_cloud_key_status(preset_id="gemini", project_root=tmp_path)
    assert status_env["api_key"] == "os-gemini-key"
    assert status_env["source"] == "環境變數 NOVA_GEMINI_API_KEY"

    # Symlink rejection
    monkeypatch.delenv("NOVA_GEMINI_API_KEY", raising=False)
    target = tmp_path / "real.env"
    target.write_text("NOVA_GEMINI_API_KEY=bad\n", encoding="utf-8")
    env_file.unlink()
    env_file.symlink_to(target)
    symlink_status = resolve_cloud_key_status(preset_id="gemini", project_root=tmp_path)
    assert symlink_status["configured"] is False
    assert "符號連結" in symlink_status["error"]


def test_secret_isolation_never_writes_key_to_overrides_or_snapshot(tmp_path: Path, monkeypatch):
    override_path = tmp_path / "runtime_overrides.yaml"
    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", override_path)
    monkeypatch.setenv("NOVA_GROQ_API_KEY", "secret-groq-token-xyz")

    config = Config()
    config.llm.provider = "openai"
    config.llm.base_url = "https://api.groq.com/openai/v1"
    config.llm.model = "llama-3.3-70b-versatile"
    config.llm.api_key = "should-not-be-written"

    overrides.persist_runtime_overrides(config)
    raw = override_path.read_text(encoding="utf-8")
    assert "should-not-be-written" not in raw
    assert "secret-groq-token-xyz" not in raw
    loaded = overrides.load_runtime_overrides()
    assert "api_key" not in loaded["llm"]

    with patch("src.server.runtime_settings.list_avatar_characters", return_value=[]), patch(
        "src.server.runtime_settings.list_engines", return_value=[]
    ):
        snap = current_snapshot(config)

    assert snap["llm"]["provider"] == "openai"
    assert snap["llm"]["cloud_preset"] == "groq"
    assert snap["llm"]["key_configured"] is True
    assert snap["llm"]["expected_env_var"] == "NOVA_GROQ_API_KEY"
    assert "secret-groq-token-xyz" not in str(snap)
    assert "api_key" not in snap["llm"]


def test_apply_llm_model_cloud_validation_and_error_mapping(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NOVA_AVATAR_SECRETS_DIR", raising=False)
    monkeypatch.delenv("NOVA_GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NOVA_LLM_API_KEY", raising=False)
    config = Config()

    # Missing credential for hosted preset fails cleanly before switching
    with patch("src.utils.paths.get_project_root", return_value=tmp_path):
        with pytest.raises(SettingsError) as exc_info:
            apply_llm_model(
                config,
                "gemini-2.5-flash",
                "openai",
                cloud_preset="gemini",
            )
    assert exc_info.value.extra.get("missing_env_var") == "NOVA_GEMINI_API_KEY"

    # Invalid custom URL rejected
    with pytest.raises(SettingsError):
        apply_llm_model(
            config,
            "my-model",
            "openai",
            cloud_preset="custom",
            base_url="file:///etc/passwd",
        )

    # Set server key, test HTTP 429 / 401 / 404 probe mappings
    monkeypatch.setenv("NOVA_GEMINI_API_KEY", "test-gemini-key")

    def _raise_probe_error(err_cls, code, msg):
        fake_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **_: (_ for _ in ()).throw(_openai_status_error(err_cls, code, msg))
                )
            ),
            close=lambda: None,
        )
        return patch("openai.OpenAI", return_value=fake_client)

    with _raise_probe_error(RateLimitError, 429, "quota exhausted"):
        with pytest.raises(SettingsError) as err429:
            apply_llm_model(config, "gemini-2.5-flash", "openai", cloud_preset="gemini")
        assert err429.value.status == 429

    with _raise_probe_error(AuthenticationError, 401, "invalid key"):
        with pytest.raises(SettingsError) as err401:
            apply_llm_model(config, "gemini-2.5-flash", "openai", cloud_preset="gemini")
        assert err401.value.status == 400
        assert "test-gemini-key" not in err401.value.message

    with _raise_probe_error(NotFoundError, 404, "model missing"):
        with pytest.raises(SettingsError) as err404:
            apply_llm_model(config, "bad-model", "openai", cloud_preset="gemini")
        assert err404.value.status == 400

    # Successful switch clears extra_body, does not persist secret on config, switches live session
    config.llm.extra_body = {"think": False, "keep_alive": -1, "options": {"num_ctx": 2048}}
    with patch("src.server.runtime_settings.probe_openai_model") as probe, patch(
        "src.server.runtime_settings.persist_runtime_overrides"
    ) as persist, patch("src.server.runtime_settings.switch_llm_endpoint") as switch:
        result = apply_llm_model(
            config,
            "gemini-2.5-flash",
            "openai",
            cloud_preset="gemini",
        )

    probe.assert_called_once()
    persist.assert_called_once_with(config)
    switch.assert_called_once()
    assert config.llm.provider == "openai"
    assert config.llm.api_key == ""
    assert config.llm.extra_body == {}
    assert switch.call_args.kwargs["api_key"] == "test-gemini-key"
    assert switch.call_args.kwargs["extra_body"] == {}
    assert result["cloud_preset"] == "gemini"
    assert result["key_configured"] is True
    assert "api_key" not in result
    assert resolve_llm_api_key(config) == "test-gemini-key"


def test_openai_engine_strips_ollama_extra_falls_back_stream_options_and_classifies_errors():
    assert strip_ollama_extra_body({"think": False, "keep_alive": -1, "options": {}, "reasoning_effort": "none", "seed": 7}) == {"seed": 7}

    config = Config()
    config.llm.provider = "openai"
    config.llm.base_url = "https://openrouter.ai/api/v1"
    config.llm.model = "openrouter/free"
    config.llm.extra_body = {"think": False, "keep_alive": -1, "options": {"num_ctx": 2048}, "reasoning_effort": "none"}

    calls = []

    class _FakeStream:
        def __init__(self, chunks):
            self._chunks = iter(chunks)

        def __iter__(self):
            return self._chunks

        def close(self):
            pass

    def _create(**kwargs):
        calls.append(kwargs)
        if "stream_options" in kwargs:
            raise _openai_status_error(BadRequestError, 400, "Unrecognized request argument supplied: stream_options")
        return _FakeStream([
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="你好。"), finish_reason=None)], usage=None),
            SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=42)),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=""), finish_reason="stop")], usage=None),
        ])

    engine = OpenAILLM(config=config, api_key="sk-or-test", base_url=config.llm.base_url, model=config.llm.model)
    assert engine.extra_body == {}
    engine._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_create)))

    out = list(engine.chat_stream("哈囉"))
    assert out == ["你好。"]
    assert len(calls) == 2
    assert calls[0]["stream_options"] == {"include_usage": True}
    assert "stream_options" not in calls[1]
    assert calls[0]["extra_body"] is None
    assert engine.context_usage["input_tokens"] == 42
    assert engine.context_usage["estimated"] is False

    # Verify HTTP 429 aborts pending transaction and raises CloudLLMError('llm_rate_limit')
    tx = engine.begin_history_turn("再問一次", turn_id="t-429")
    engine._client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **_: (_ for _ in ()).throw(_openai_status_error(RateLimitError, 429, "limit"))
            )
        )
    )
    with pytest.raises(CloudLLMError) as rate_exc:
        list(engine.chat_stream("再問一次", history_transaction=tx))
    assert rate_exc.value.error_code == "llm_rate_limit"
    assert tx.state == HistoryTurnState.COMMITTED
    assert engine.conversation_history == []


def test_llm_service_resolves_cloud_key_without_config_api_key(monkeypatch):
    _session_llm_instances.pop(9981, None)
    try:
        monkeypatch.setenv("NOVA_GROQ_API_KEY", "live-groq-secret")
        config = Config()
        config.llm.provider = "openai"
        config.llm.base_url = "https://api.groq.com/openai/v1"
        config.llm.model = "llama-3.3-70b-versatile"
        config.llm.api_key = ""

        captured = {}

        def _fake_generate(self, message, avatar_stream, **kwargs):
            captured["api_key"] = self.api_key
            return "測試完成"

        avatar = SimpleNamespace(sessionid=9981, config=config)
        with patch.object(OpenAILLM, "generate_response", _fake_generate):
            reply = llm_response("hi", avatar, stream_to_avatar=False)

        assert reply == "測試完成"
        assert captured["api_key"] == "live-groq-secret"
    finally:
        _session_llm_instances.pop(9981, None)


def test_custom_keyless_endpoint_uses_placeholder_token(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("NOVA_AVATAR_SECRETS_DIR", raising=False)
    monkeypatch.delenv("NOVA_LLM_API_KEY", raising=False)
    config = Config()
    config.llm.provider = "openai"
    config.llm.base_url = "http://127.0.0.1:8001/v1"
    with patch("src.utils.paths.get_project_root", return_value=tmp_path):
        assert resolve_llm_api_key(config) == DEFAULT_KEYLESS_TOKEN


def test_voice_session_handles_cloud_llm_error_cleanly():
    from src.server.voice_session import VoiceTurnSession

    events = []
    committed = []
    metrics = []

    class _FakeBreaker:
        def __init__(self):
            self.tripped = 0

        def record_pipeline_error(self):
            self.tripped += 1
            return True

    fake = VoiceTurnSession.__new__(VoiceTurnSession)
    fake._turn_id = "turn-cloud-1"
    fake._generation = 3
    fake._turn_task = "pending"
    fake._turn_context = SimpleNamespace(failed_with=None, fail=lambda reason: None)
    fake._turn_origin = "visitor"
    fake._circuit_refused = False
    fake._circuit_breaker = _FakeBreaker()
    fake._is_current = lambda turn_id, gen: turn_id == "turn-cloud-1" and gen == 3
    fake._emit = lambda event_type, **payload: events.append((event_type, payload))
    fake._commit_history = lambda reason, *, turn_id: committed.append((reason, turn_id))
    fake._emit_turn_metrics = lambda reason, *, turn_id: metrics.append((reason, turn_id))
    fake._refresh_gate = lambda: events.append(("gate_refreshed", {}))

    VoiceTurnSession._handle_turn_error(
        fake,
        CloudLLMError("llm_rate_limit", "雲端免費額度上限 (429)"),
        "turn-cloud-1",
        3,
    )

    assert fake._circuit_breaker.tripped == 0
    assert committed == [("llm_rate_limit", "turn-cloud-1")]
    assert metrics == [("llm_rate_limit", "turn-cloud-1")]
    assert ("state", {"state": "error", "error": "llm_rate_limit", "error_message": "雲端免費額度上限 (429)", "turn_id": "turn-cloud-1"}) in events


def test_fetch_llm_catalog_merges_cloud_models_and_strips_gemini_prefix(monkeypatch):
    import asyncio

    monkeypatch.setenv("NOVA_GEMINI_API_KEY", "gem-key-123")
    config = Config()
    config.llm.provider = "openai"
    config.llm.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
    config.llm.model = "gemini-2.5-flash"

    async def _fake_probe(base_url, *, api_key="", strip_models_prefix=False):
        assert api_key == "gem-key-123"
        assert strip_models_prefix is True
        return (
            [
                {"name": "gemini-2.5-flash", "size": None, "size_label": "", "family": "", "parameter_size": ""},
                {"name": "gemini-2.5-flash-preview", "size": None, "size_label": "", "family": "", "parameter_size": ""},
            ],
            "",
        )

    with patch("src.server.runtime_settings.fetch_ollama_models", return_value={"reachable": False, "models": [], "error": ""}), patch(
        "src.server.runtime_settings.list_gguf_models", return_value=[]
    ), patch("src.server.runtime_settings.server_status", return_value={"running": False, "binary": ""}), patch(
        "src.server.runtime_settings.find_llama_server", return_value=""
    ), patch("src.server.runtime_settings._probe_openai_models_catalog", side_effect=_fake_probe):
        catalog = asyncio.run(fetch_llm_catalog(config, cloud_preset="gemini"))

    openai_block = catalog["providers"]["openai"]
    assert openai_block["reachable"] is True
    assert openai_block["key_configured"] is True
    assert "gem-key-123" not in str(catalog)
    model_names = [m["name"] for m in openai_block["models"]]
    assert model_names[0] == "gemini-2.5-flash"
    assert "gemini-2.5-flash-preview" in model_names
    assert model_names.count("gemini-2.5-flash") == 1


def test_cloud_llm_ssrf_and_preset_base_url_isolation(monkeypatch, tmp_path):
    import asyncio
    from src.llm.cloud_presets import validate_openai_base_url

    # Non-HTTP/HTTPS, userinfo, and link-local/metadata endpoints rejected.
    for bad_url in (
        "file:///etc/passwd",
        "ftp://example.com/v1",
        "https://api.openai.com@evil.example/v1",
        "https://user:pass@example.com/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.169.254/v1",
        "http://[fe80::1]/v1",
        "http://0xa9fea9fe/v1",
        "http://2852039166/v1",
        "http://metadata.google.internal/computeMetadata/v1",
        "http://0.0.0.0:8080/v1",
    ):
        with pytest.raises(ValueError):
            validate_openai_base_url(bad_url)

    # Valid external and local loopback endpoints remain allowed.
    assert validate_openai_base_url("https://api.example.com/v1") == "https://api.example.com/v1"
    assert validate_openai_base_url("http://127.0.0.1:8001/v1") == "http://127.0.0.1:8001/v1"

    # Non-custom preset ignores attacker-supplied base_url in fetch_llm_catalog.
    monkeypatch.setenv("NOVA_OPENAI_API_KEY", "sk-openai-real")
    config = Config()
    config.llm.provider = "openai"
    config.llm.base_url = "https://api.openai.com/v1"
    config.llm.model = "gpt-4o-mini"

    seen_urls: list[str] = []

    async def _fake_probe(base_url, *, api_key="", strip_models_prefix=False):
        seen_urls.append(base_url)
        return [], ""

    with patch("src.server.runtime_settings.fetch_ollama_models", return_value={"reachable": False, "models": [], "error": ""}), patch(
        "src.server.runtime_settings.list_gguf_models", return_value=[]
    ), patch("src.server.runtime_settings.server_status", return_value={"running": False, "binary": ""}), patch(
        "src.server.runtime_settings.find_llama_server", return_value=""
    ), patch("src.server.runtime_settings._probe_openai_models_catalog", side_effect=_fake_probe):
        catalog = asyncio.run(
            fetch_llm_catalog(config, cloud_preset="openai", cloud_base_url="https://attacker.example/v1")
        )

    assert seen_urls == ["https://api.openai.com/v1"]
    assert catalog["providers"]["openai"]["base_url"] == "https://api.openai.com/v1"

    # Non-custom preset ignores attacker-supplied base_url in apply_llm_model.
    with patch("src.server.runtime_settings.probe_openai_model") as probe, patch(
        "src.server.runtime_settings.persist_runtime_overrides"
    ), patch("src.server.runtime_settings.switch_llm_endpoint"):
        result = apply_llm_model(
            config,
            "gpt-4o-mini",
            "openai",
            cloud_preset="openai",
            base_url="https://attacker.example/v1",
        )
    assert probe.call_args.args[0] == "https://api.openai.com/v1"
    assert result["base_url"] == "https://api.openai.com/v1"

    # Preset-specific keys must never attach to non-matching hosts.
    monkeypatch.setenv("NOVA_AVATAR_SECRETS_DIR", str(tmp_path))
    monkeypatch.delenv("NOVA_LLM_API_KEY", raising=False)
    status_mismatch = resolve_cloud_key_status(
        preset_id="openai",
        base_url="https://attacker.example/v1",
        config_api_key="sk-custom-other",
        config_base_url="https://other.example/v1",
    )
    assert status_mismatch["configured"] is False
    assert status_mismatch["api_key"] == ""

    status_custom_match = resolve_cloud_key_status(
        preset_id="custom",
        base_url="https://my-llm.example/v1",
        config_api_key="sk-custom-mine",
        config_base_url="https://my-llm.example/v1/",
    )
    assert status_custom_match["configured"] is True
    assert status_custom_match["api_key"] == "sk-custom-mine"

    status_custom_mismatch = resolve_cloud_key_status(
        preset_id="custom",
        base_url="https://evil.example/v1",
        config_api_key="sk-custom-mine",
        config_base_url="https://my-llm.example/v1",
    )
    assert status_custom_mismatch["configured"] is False
    assert status_custom_mismatch["api_key"] == ""


def test_apply_llm_model_validates_semantic_wait_and_rolls_back_on_persist_error():
    config = Config()
    config.llm.provider = "ollama"
    config.llm.model = "initial-model"
    config.llm.base_url = "http://localhost:11434/v1"
    config.llm.response_max_chars = 120
    config.reply_streaming.semantic_wait_seconds = 0.5

    for bad_wait in ("not-a-number", True, float("nan"), float("inf")):
        with pytest.raises(SettingsError) as exc_info:
            apply_llm_model(config, "other-model", "ollama", semantic_wait_seconds=bad_wait)
        assert exc_info.value.status == 400

    with patch("src.server.runtime_settings.switch_llm_endpoint"), patch(
        "src.server.runtime_settings.persist_runtime_overrides", side_effect=OSError("disk full")
    ):
        with pytest.raises(SettingsError) as exc_info:
            apply_llm_model(
                config,
                "new-model",
                "ollama",
                response_max_chars=180,
                semantic_wait_seconds=2.0,
            )
    assert exc_info.value.status == 500
    assert config.llm.model == "initial-model"
    assert config.llm.response_max_chars == 120
    assert config.reply_streaming.semantic_wait_seconds == 0.5


def test_llm_config_repr_hides_api_key():
    from src.config.schema import LLMConfig

    cfg = LLMConfig(api_key="sk-secret-value-12345")
    assert "sk-secret-value-12345" not in repr(cfg)
