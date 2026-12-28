# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for MuseTalk weights management, factory routing, and per-weight TRT cache."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def weights_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from src.avatars import weights

    models_dir = tmp_path / "models"
    project_root = tmp_path / "project"
    monkeypatch.setattr(weights, "get_models_dir", lambda: models_dir)
    monkeypatch.setattr(weights, "PROJECT_ROOT", project_root)
    monkeypatch.delenv("NOVA_AVATAR_CACHE_DIR", raising=False)
    return weights, models_dir, project_root


def _make_weight_set(models_dir: Path, weights_id: str, config: dict | None = None, info: dict | None = None) -> Path:
    from src.avatars import weights

    folder = models_dir / "musetalk" / "weights" / weights_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "unet.pth").write_bytes(b"weights")
    (folder / "musetalk.json").write_text(
        json.dumps(config if config is not None else weights.INTERFACE),
        encoding="utf-8",
    )
    if info is not None:
        (folder / "info.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    return folder


def test_list_weights_reports_original_first_trt_status_and_skips_invalid(weights_env):
    weights, models_dir, project_root = weights_env
    _make_weight_set(models_dir, "anime", info={"label": "動漫", "description": "測試"})
    broken = models_dir / "musetalk" / "weights" / "broken"
    broken.mkdir(parents=True)
    _make_weight_set(
        models_dir,
        "mismatch",
        config={**weights.INTERFACE, "in_channels": 4},
    )

    items = weights.list_weights()
    assert [(item["id"], item["label"], item["trt_engine_ready"]) for item in items] == [
        ("", weights.ORIGINAL["label"], False),
        ("anime", "動漫", False),
    ]
    assert items[1]["description"] == "測試"

    # Default original TRT engine and per-weight custom TRT engine
    default_engine = project_root / ".local" / "jetson" / "musetalk-unet-fp16.engine"
    default_engine.parent.mkdir(parents=True, exist_ok=True)
    default_engine.write_bytes(b"orig-engine")

    custom_engine = weights.weights_trt_engine_path("anime")
    assert custom_engine == project_root / ".local" / "jetson" / "weights" / "anime" / "musetalk-unet-fp16.engine"
    custom_engine.parent.mkdir(parents=True, exist_ok=True)
    custom_engine.write_bytes(b"anime-engine")

    assert weights.has_trt_engine("") is True
    assert weights.has_trt_engine("anime") is True
    assert weights.has_trt_engine("other") is False
    items = weights.list_weights()
    assert [(item["id"], item["trt_engine_ready"]) for item in items] == [
        ("", True),
        ("anime", True),
    ]


def test_config_may_shrink_original_architecture_but_never_grow_it(weights_env):
    weights, models_dir, _ = weights_env
    folder = _make_weight_set(models_dir, "anime")

    def check(**changes):
        (folder / "musetalk.json").write_text(
            json.dumps({**weights.INTERFACE, **changes}), encoding="utf-8"
        )
        weights.weights_files("anime")

    check(
        layers_per_block=[1, 1, 1, 1],
        block_out_channels=[320, 640, 1280, 1280],
        _name_or_path="x",
    )
    for changes in (
        {"in_channels": 4},
        {"out_channels": 8},
        {"cross_attention_dim": 768},
        {"block_out_channels": [320, 640, 1280, 128000]},
        {"block_out_channels": [320] * 5},
        {"layers_per_block": 1000},
        {"layers_per_block": [3, 3, 3, 3]},
        {"layers_per_block": -1},
        {"transformer_layers_per_block": 100},
        {"num_class_embeds": 10**9},
        {"unknown": 1},
    ):
        with pytest.raises(ValueError):
            check(**changes)


@pytest.mark.parametrize("weights_id", ["", "..", "../anime", "/etc", "missing"])
def test_weights_files_only_resolves_inside_managed_folder(weights_env, weights_id):
    weights, models_dir, _ = weights_env
    _make_weight_set(models_dir, "anime")
    with pytest.raises(ValueError):
        weights.weights_files(weights_id)


def test_install_weights_validates_and_never_overwrites(weights_env):
    weights, models_dir, _ = weights_env
    good_cfg = json.dumps(weights.INTERFACE)

    # Valid install with description
    staging = weights.staging_dir()
    (staging / "unet.pth").write_bytes(b"new-weights")
    (staging / "musetalk.json").write_text(good_cfg, encoding="utf-8")
    weights.install_weights(staging, "anime", description="動漫權重")
    installed = models_dir / "musetalk" / "weights" / "anime"
    assert (installed / "unet.pth").read_bytes() == b"new-weights"
    assert json.loads((installed / "info.json").read_text(encoding="utf-8")) == {
        "description": "動漫權重"
    }

    # Refuse overwrite
    dup = weights.staging_dir()
    (dup / "unet.pth").write_bytes(b"other")
    (dup / "musetalk.json").write_text(good_cfg, encoding="utf-8")
    with pytest.raises(ValueError, match="已存在"):
        weights.install_weights(dup, "anime")
    assert (installed / "unet.pth").read_bytes() == b"new-weights"
    weights.discard_staging(dup)

    # Refuse invalid id
    bad_id = weights.staging_dir()
    (bad_id / "unet.pth").write_bytes(b"other")
    (bad_id / "musetalk.json").write_text(good_cfg, encoding="utf-8")
    with pytest.raises(ValueError):
        weights.install_weights(bad_id, "../escape")
    weights.discard_staging(bad_id)

    # Refuse empty unet.pth
    empty_unet = weights.staging_dir()
    (empty_unet / "unet.pth").write_bytes(b"")
    (empty_unet / "musetalk.json").write_text(good_cfg, encoding="utf-8")
    with pytest.raises(ValueError):
        weights.install_weights(empty_unet, "empty")
    weights.discard_staging(empty_unet)

    # Refuse interface mismatch
    bad_cfg = weights.staging_dir()
    (bad_cfg / "unet.pth").write_bytes(b"other")
    (bad_cfg / "musetalk.json").write_text(
        json.dumps({**weights.INTERFACE, "in_channels": 4}), encoding="utf-8"
    )
    with pytest.raises(ValueError):
        weights.install_weights(bad_cfg, "badcfg")
    weights.discard_staging(bad_cfg)

    # Staging folders must never linger after discard
    assert sorted(p.name for p in weights.weights_root().iterdir()) == ["anime"]


def test_delete_restore_and_purge_cleans_trt_cache(weights_env):
    weights, models_dir, _ = weights_env
    folder = _make_weight_set(models_dir, "anime")
    trt_dir = weights.weights_trt_dir("anime")
    trt_dir.mkdir(parents=True)
    engine = weights.weights_trt_engine_path("anime")
    engine.write_bytes(b"trt-engine")

    # Deleting moves to recycle bin, keeps TRT cache intact so restore works cleanly
    weights.delete_weights("anime")
    assert not folder.exists()
    assert trt_dir.is_dir()
    [entry] = weights.list_archived_weights()
    assert entry["id"] == "anime"

    for bad_name in ("anime", "..", "../anime", ""):
        with pytest.raises(ValueError):
            weights.purge_weights(bad_name)

    # Refuse restore when target exists
    folder.mkdir()
    with pytest.raises(ValueError, match="已存在"):
        weights.restore_weights(entry["archive_name"])
    folder.rmdir()

    # Restore succeeds and keeps TRT engine ready
    weights.restore_weights(entry["archive_name"])
    assert (folder / "unet.pth").is_file()
    assert not weights.list_archived_weights()
    assert weights.has_trt_engine("anime") is True

    # Delete and purge removes both archived weights AND TRT cache dir
    weights.delete_weights("anime")
    [entry] = weights.list_archived_weights()
    weights.purge_weights(entry["archive_name"])
    assert not weights.list_archived_weights()
    assert not folder.exists()
    assert not trt_dir.exists()


def test_purge_archived_weights_preserves_trt_cache_when_live_weight_exists(weights_env):
    weights, models_dir, _ = weights_env
    _make_weight_set(models_dir, "anime")
    trt_dir = weights.weights_trt_dir("anime")
    trt_dir.mkdir(parents=True)
    engine = weights.weights_trt_engine_path("anime")
    engine.write_bytes(b"live-trt-engine")

    weights.delete_weights("anime")
    [entry] = weights.list_archived_weights()

    # Re-upload a new live set with the same ID before purging the older archive.
    _make_weight_set(models_dir, "anime")
    weights.purge_weights(entry["archive_name"])

    assert not weights.list_archived_weights()
    assert trt_dir.is_dir()
    assert engine.read_bytes() == b"live-trt-engine"


def test_list_weights_skips_symlinks(weights_env, tmp_path: Path):
    weights, models_dir, _ = weights_env
    external = tmp_path / "external_weight"
    external.mkdir()
    (external / "unet.pth").write_bytes(b"weights")
    (external / "musetalk.json").write_text(json.dumps(weights.INTERFACE), encoding="utf-8")

    root = weights.weights_root()
    root.mkdir(parents=True, exist_ok=True)
    (root / "linked").symlink_to(external, target_is_directory=True)
    _make_weight_set(models_dir, "real")

    assert [item["id"] for item in weights.list_weights()] == ["", "real"]


def test_overrides_persists_musetalk_weights_without_breaking_mouth_quality(tmp_path: Path, monkeypatch):
    from src.avatars.mouth_quality import normalize_quality
    from src.config import overrides
    from src.config.loader import dict_to_config
    from src.config.schema import Config

    monkeypatch.setattr(overrides, "RUNTIME_OVERRIDES_FILE", tmp_path / "runtime.yaml")
    config = Config()
    assert config.model.musetalk.weights == ""
    config.model.musetalk.weights = "anime"
    overrides.persist_runtime_overrides(config)

    loaded = overrides.load_runtime_overrides()
    assert loaded["model"]["musetalk"]["weights"] == "anime"
    restored = dict_to_config(loaded)
    assert restored.model.musetalk.weights == "anime"

    # mouth_quality validation remains unaffected
    normalized = normalize_quality(loaded["model"])
    assert "weights" not in normalized["musetalk"]


def test_prepare_avatar_model_routes_original_vs_custom_weights(weights_env, monkeypatch):
    import src.avatars.musetalk.avatar as avatar_module
    from src.avatars.factory import prepare_avatar_model
    from src.config.schema import Config

    weights, models_dir, _ = weights_env
    folder = _make_weight_set(models_dir, "anime")
    loader = Mock(return_value="loaded-model")
    monkeypatch.setattr(avatar_module, "load_model", loader)
    monkeypatch.setattr(avatar_module, "load_avatar", lambda _: "avatar-data")
    monkeypatch.setattr(avatar_module, "warm_up", Mock())

    def make_config(weights_id: str) -> Config:
        cfg = Config()
        cfg.model.type = "musetalk"
        cfg.model.musetalk.weights = weights_id
        cfg.model.musetalk.unet_engine_path = ".local/jetson/musetalk-unet-fp16.engine"
        cfg.model.musetalk.tiny_vae_engine_path = ".local/jetson/musetalk-taesd-fp16.engine"
        cfg.model.musetalk.tiny_vae_path = ".local/jetson/taesd"
        cfg.model.musetalk.vae_engine_path = "vae.engine"
        return cfg

    # 1. Original weights keep original unet_engine_path and decoder chain, no unet_files
    prepare_avatar_model(make_config(""))
    loader.assert_called_with(
        vae_engine_path="vae.engine",
        tiny_vae_path=".local/jetson/taesd",
        tiny_vae_engine_path=".local/jetson/musetalk-taesd-fp16.engine",
        unet_engine_path=".local/jetson/musetalk-unet-fp16.engine",
    )
    loader.reset_mock()

    # 2. Custom weights WITHOUT per-weight TRT engine drop original unet_engine_path
    #    and pass unet_files, keeping the entire decoder chain intact.
    prepare_avatar_model(make_config("anime"))
    loader.assert_called_with(
        vae_engine_path="vae.engine",
        tiny_vae_path=".local/jetson/taesd",
        tiny_vae_engine_path=".local/jetson/musetalk-taesd-fp16.engine",
        unet_files=(folder / "unet.pth", folder / "musetalk.json"),
    )
    loader.reset_mock()

    # 3. Custom weights WITH per-weight TRT engine substitute custom engine path
    #    while still passing unet_files and keeping decoder chain intact.
    custom_engine = weights.weights_trt_engine_path("anime")
    custom_engine.parent.mkdir(parents=True, exist_ok=True)
    custom_engine.write_bytes(b"anime-engine")
    prepare_avatar_model(make_config("anime"))
    loader.assert_called_with(
        vae_engine_path="vae.engine",
        tiny_vae_path=".local/jetson/taesd",
        tiny_vae_engine_path=".local/jetson/musetalk-taesd-fp16.engine",
        unet_engine_path=str(custom_engine),
        unet_files=(folder / "unet.pth", folder / "musetalk.json"),
    )


def test_load_model_custom_unet_files_direct_and_lazy_fallback(tmp_path: Path, monkeypatch):
    import src.avatars.musetalk.avatar as module
    import src.avatars.musetalk.inference_optimization as opt

    custom_unet = tmp_path / "anime" / "unet.pth"
    custom_cfg = tmp_path / "anime" / "musetalk.json"
    unet_calls = []
    trt_fallback_loaders = []

    class FakePE:
        def half(self): return self
        def to(self, _d): return self

    class FakeSDVAE:
        def __init__(self): self.vae = self
        def half(self): return self
        def to(self, _d): return self

    class FakePTUNet:
        def __init__(self, marker):
            self.marker = marker
            self.model = self
        def half(self): return self
        def to(self, _d): return self

    def fake_load_unet(**kwargs):
        unet_calls.append(kwargs)
        return FakePTUNet(marker=kwargs.get("unet_model_path"))

    class FakeTRTUNet:
        def __init__(self, original, engine_path, **kwargs):
            assert original is None
            self.engine_path = engine_path
            trt_fallback_loaders.append(kwargs["fallback_loader"])

    monkeypatch.setattr(module.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(module.torch, "tensor", lambda *a, **kw: "timesteps")
    monkeypatch.setattr(module, "PositionalEncoding", lambda d_model=384: FakePE())
    monkeypatch.setattr(module, "Audio2Feature", lambda model_path: "audio-proc")
    monkeypatch.setattr(module, "load_sd_vae_model", lambda **kw: FakeSDVAE())
    monkeypatch.setattr(module, "load_unet_model", fake_load_unet)
    monkeypatch.setattr(opt, "TensorRTUNet", FakeTRTUNet)

    # Direct PyTorch load (no TRT engine) loads custom unet_files
    _vae, unet, *_ = module.load_model(unet_files=(custom_unet, custom_cfg))
    assert unet.marker == str(custom_unet)
    assert unet_calls == [
        {
            "unet_model_path": str(custom_unet),
            "unet_config": str(custom_cfg),
            "device": module.torch.device("cuda"),
            "use_float16": True,
        }
    ]

    # TRT load passes a lazy fallback_loader that loads custom unet_files, NOT official weights
    unet_calls.clear()
    _vae, trt_unet, *_ = module.load_model(
        unet_engine_path=str(tmp_path / "custom.engine"),
        unet_files=(custom_unet, custom_cfg),
    )
    assert isinstance(trt_unet.model, FakeTRTUNet)
    assert unet_calls == []  # lazy: not loaded until fallback triggered
    fallback_model = trt_fallback_loaders[0]()
    assert fallback_model.marker == str(custom_unet)
    assert unet_calls == [
        {
            "unet_model_path": str(custom_unet),
            "unet_config": str(custom_cfg),
            "device": module.torch.device("cuda"),
            "use_float16": True,
        }
    ]

    # Startup TRT failure also falls back to custom unet_files
    unet_calls.clear()

    class BrokenTRTUNet:
        def __init__(self, *a, **kw):
            raise RuntimeError("engine failed")

    monkeypatch.setattr(opt, "TensorRTUNet", BrokenTRTUNet)
    _vae, fallback_unet, *_ = module.load_model(
        unet_engine_path=str(tmp_path / "custom.engine"),
        unet_files=(custom_unet, custom_cfg),
    )
    assert fallback_unet.marker == str(custom_unet)
    assert unet_calls[0]["unet_model_path"] == str(custom_unet)
    assert unet_calls[0]["unet_config"] == str(custom_cfg)


def test_has_trt_engine_honors_cache_dir_env_override(tmp_path: Path, monkeypatch):
    from src.avatars import weights

    cache_dir = tmp_path / "custom-cache"
    monkeypatch.setenv("NOVA_AVATAR_CACHE_DIR", str(cache_dir))

    orig_engine = cache_dir / "musetalk-unet-fp16.engine"
    orig_engine.parent.mkdir(parents=True)
    orig_engine.write_bytes(b"orig")

    custom_engine = cache_dir / "weights" / "anime" / "musetalk-unet-fp16.engine"
    custom_engine.parent.mkdir(parents=True)
    custom_engine.write_bytes(b"anime")

    assert weights.weights_trt_engine_path("anime") == custom_engine
    assert weights.has_trt_engine("") is True
    assert weights.has_trt_engine("anime") is True
    assert weights.has_trt_engine("missing") is False


def test_build_musetalk_tensorrt_weights_cli_targets_per_weight_cache(weights_env, monkeypatch):
    import sys
    import scripts.ops.build_musetalk_tensorrt as builder

    weights, models_dir, _ = weights_env
    folder = _make_weight_set(models_dir, "anime")
    exported = []
    built = []

    def fake_export(onnx_path, max_batch=8, unet_config=None, unet_weights=None):
        exported.append(
            {
                "onnx_path": Path(onnx_path),
                "max_batch": max_batch,
                "unet_config": Path(unet_config),
                "unet_weights": Path(unet_weights),
            }
        )
        return Path(onnx_path)

    def fake_build(onnx_path, engine_path, *, label, max_batch=8):
        built.append(
            {
                "onnx_path": Path(onnx_path),
                "engine_path": Path(engine_path),
                "label": label,
                "max_batch": max_batch,
            }
        )
        return Path(engine_path)

    monkeypatch.setattr(builder, "export_unet_onnx", fake_export)
    monkeypatch.setattr(builder, "build_engine", fake_build)
    monkeypatch.setattr(sys, "argv", ["build_musetalk_tensorrt.py", "--weights", "anime", "--max-batch", "4"])

    builder.main()

    expected_dir = weights.weights_trt_dir("anime")
    expected_onnx = expected_dir / "onnx-unet" / "musetalk-unet-fp16.onnx"
    expected_engine = weights.weights_trt_engine_path("anime")
    assert exported == [
        {
            "onnx_path": expected_onnx,
            "max_batch": 4,
            "unet_config": folder / "musetalk.json",
            "unet_weights": folder / "unet.pth",
        }
    ]
    assert built == [
        {
            "onnx_path": expected_onnx,
            "engine_path": expected_engine,
            "label": "FP16",
            "max_batch": 4,
        }
    ]
