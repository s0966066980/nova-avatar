# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for the TTS distillation preprocessing, cleaning, training, and export pipeline."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DISTILL_DIR = _REPO_ROOT / "tools/tts-distill"
if str(_DISTILL_DIR) not in sys.path:
    sys.path.insert(0, str(_DISTILL_DIR))

import lexicon_utils


class _IdentityConverter:
    def convert(self, text: str) -> str:
        return text


def test_lexicon_syncs_simplified_replacements_and_removes_cjk_dunhao():
    tok_to_id = {
        ",": 4,
        ".": 5,
        "ruan3": 100,
        "jian4": 101,
        "nei4": 102,
        "cun2": 103,
        "zhun3": 104,
        "que4": 105,
        "you3": 106,
        "yong4": 107,
    }
    word_lexicon = {
        "软件": ["ruan3", "jian4"],
        "内存": ["nei4", "cun2"],
        "准确": ["zhun3", "que4"],
        "有用": ["you3", "yong4"],
    }

    normalized = lexicon_utils.normalize_lexicon_text(
        "軟體與記憶體，准确、有用。",
        converter=_IdentityConverter(),
    )
    assert "软件" in normalized
    assert "内存" in normalized
    assert "、" not in normalized
    assert "准确有用" in normalized

    ids = lexicon_utils.text_to_phoneme_ids(
        "軟體、記憶體、准确、有用。",
        word_lexicon,
        tok_to_id,
        converter=_IdentityConverter(),
    )
    # Dunhao between CJK must NOT produce comma token (4); simplified replacements must resolve.
    assert 4 not in ids
    assert ids == [100, 101, 102, 103, 104, 105, 106, 107, 5]


def test_lexicon_uses_dynamic_max_cjk_word_length_beyond_four():
    tok_to_id = {
        "short1": 10,
        "short2": 11,
        "short3": 12,
        "long_phrase": 99,
    }
    word_lexicon = {
        "中华": ["short1"],
        "人民": ["short2"],
        "共和": ["short3"],
        "中华人民共和": ["long_phrase"],
    }

    ids = lexicon_utils.text_to_phoneme_ids(
        "中华人民共和",
        word_lexicon,
        tok_to_id,
        converter=_IdentityConverter(),
    )
    assert ids == [99]


def test_lexicon_detects_oov_cjk_digits_and_unknown_ascii():
    tok_to_id = {
        " ": 1,
        ".": 5,
        "ni3": 20,
        "hao3": 21,
        "n": 30,
        "o": 31,
        "v": 32,
        "a": 33,
    }
    word_lexicon = {
        "你好": ["ni3", "hao3"],
        "nova": ["n", "o", "v", "a"],
    }

    assert (
        lexicon_utils.find_oov_tokens(
            "你好 Nova。",
            word_lexicon,
            tok_to_id,
            converter=_IdentityConverter(),
        )
        == []
    )

    oov = lexicon_utils.find_oov_tokens(
        "你好囧26度UnknownWord。",
        word_lexicon,
        tok_to_id,
        converter=_IdentityConverter(),
    )
    assert "囧" in oov
    assert "26" in oov
    assert "度" in oov
    assert "Unknown" in oov
    assert "Word" in oov

    ids, oov2 = lexicon_utils.phonemize_with_oov(
        "你好囧。",
        word_lexicon,
        tok_to_id,
        converter=_IdentityConverter(),
    )
    assert ids == [20, 21, 5]
    assert oov2 == ["囧"]


def test_vocos_mel_extractor_silence_floor_matches_base_model():
    import math
    import torch
    import matcha_arch

    extractor = matcha_arch.VocosMelExtractor()
    silence_mel = extractor(torch.zeros(16000, dtype=torch.float32))
    assert silence_mel.shape[0] == 80
    expected_floor = math.log(1e-10)
    assert float(silence_mel.min().item()) == pytest.approx(expected_floor, abs=1e-4)
    assert float(silence_mel.max().item()) == pytest.approx(expected_floor, abs=1e-4)


def _write_tone_wav(path: Path, duration_s: float, sr: int = 16000) -> None:
    import numpy as np
    import soundfile as sf

    t = np.arange(int(round(duration_s * sr)), dtype=np.float32) / sr
    wav = (0.15 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), wav, sr, subtype="PCM_16")


def test_clean_manifest_filters_low_sim_outliers_oov_and_rebuilds_phonemes(tmp_path: Path):
    import json
    import clean_manifest

    tok_to_id = {
        ",": 4,
        ".": 5,
        "ruan3": 100,
        "jian4": 101,
        "nei4": 102,
        "cun2": 103,
        "hen3": 104,
        "hao3": 105,
    }
    word_lexicon = {
        "软件": ["ruan3", "jian4"],
        "内存": ["nei4", "cun2"],
        "很": ["hen3"],
        "好": ["hao3"],
    }

    wav_dir = tmp_path / "wav16k"
    wav_good = wav_dir / "good_1.wav"
    wav_sim = wav_dir / "bad_sim.wav"
    wav_short = wav_dir / "bad_short.wav"
    wav_fpp_hi = wav_dir / "bad_fpp_hi.wav"
    wav_fpp_lo = wav_dir / "bad_fpp_lo.wav"
    wav_oov = wav_dir / "bad_oov.wav"

    _write_tone_wav(wav_good, 1.3)
    _write_tone_wav(wav_sim, 1.3)
    _write_tone_wav(wav_short, 0.2)
    _write_tone_wav(wav_fpp_hi, 6.0)
    _write_tone_wav(wav_fpp_lo, 0.7)
    _write_tone_wav(wav_oov, 1.3)

    manifest_in = tmp_path / "manifest.jsonl"
    rows = [
        {
            "id": "good_1",
            "text": "軟體、記憶體很好。",
            "language": "zh-TW",
            "wav": str(wav_good),
            "duration": 1.3,
            "asr_sim": 0.95,
            "phoneme_ids": [999],
        },
        {
            "id": "bad_sim",
            "text": "軟體很好。",
            "language": "zh-TW",
            "wav": str(wav_sim),
            "duration": 1.3,
            "asr_sim": 0.80,
            "phoneme_ids": [100, 101, 104, 105, 5],
        },
        {
            "id": "bad_short",
            "text": "很好。",
            "language": "zh-TW",
            "wav": str(wav_short),
            "duration": 0.2,
            "asr_sim": 0.99,
            "phoneme_ids": [104, 105, 5],
        },
        {
            "id": "bad_fpp_hi",
            "text": "很好。",
            "language": "zh-TW",
            "wav": str(wav_fpp_hi),
            "duration": 6.0,
            "asr_sim": 0.99,
            "phoneme_ids": [104, 105, 5],
        },
        {
            "id": "bad_fpp_lo",
            "text": "軟體記憶體軟體記憶體軟體記憶體軟體記憶體軟體記憶體軟體記憶體軟體記憶體軟體記憶體。",
            "language": "zh-TW",
            "wav": str(wav_fpp_lo),
            "duration": 0.7,
            "asr_sim": 0.99,
            "phoneme_ids": [100],
        },
        {
            "id": "bad_oov",
            "text": "軟體囧很好。",
            "language": "zh-TW",
            "wav": str(wav_oov),
            "duration": 1.3,
            "asr_sim": 0.99,
            "phoneme_ids": [100, 101, 104, 105, 5],
        },
    ]
    manifest_in.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )

    manifest_out = tmp_path / "manifest.clean.jsonl"
    stats = clean_manifest.clean_manifest_file(
        manifest_in=manifest_in,
        manifest_out=manifest_out,
        word_lexicon=word_lexicon,
        tok_to_id=tok_to_id,
        converter=_IdentityConverter(),
    )

    cleaned = [
        json.loads(line)
        for line in manifest_out.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [r["id"] for r in cleaned] == ["good_1"]
    assert cleaned[0]["phoneme_ids"] == [100, 101, 102, 103, 104, 105, 5]
    assert stats["kept"] == 1
    assert stats["dropped_asr_sim"] == 1
    assert stats["dropped_duration"] == 1
    assert stats["dropped_fpp"] == 2
    assert stats["dropped_oov"] == 1


def test_clean_manifest_add_short_clauses_splits_at_silence_valley_only(tmp_path: Path):
    import json
    import numpy as np
    import soundfile as sf
    import clean_manifest

    tok_to_id = {
        ",": 4,
        ".": 5,
        "jin1": 10,
        "tian1": 11,
        "qi4": 12,
        "hen3": 13,
        "hao3": 14,
        "huan1": 15,
        "ying2": 16,
        "lai2": 17,
        "dao4": 18,
        "xian4": 19,
        "chang3": 20,
    }
    word_lexicon = {
        "今天": ["jin1", "tian1"],
        "天气": ["tian1", "qi4"],
        "很好": ["hen3", "hao3"],
        "欢迎": ["huan1", "ying2"],
        "来到": ["lai2", "dao4"],
        "现场": ["xian4", "chang3"],
    }

    sr = 16000
    t_seg = np.arange(int(1.2 * sr), dtype=np.float32) / sr
    tone = (0.15 * np.sin(2.0 * np.pi * 260.0 * t_seg)).astype(np.float32)
    silence = np.zeros(int(0.25 * sr), dtype=np.float32)
    wav_with_pause = np.concatenate([tone, silence, tone])
    wav_continuous = (
        0.15 * np.sin(2.0 * np.pi * 260.0 * (np.arange(int(2.6 * sr), dtype=np.float32) / sr))
    ).astype(np.float32)

    wav_dir = tmp_path / "wav16k"
    wav_dir.mkdir(parents=True, exist_ok=True)
    p_split = wav_dir / "utt_split.wav"
    p_cont = wav_dir / "utt_cont.wav"
    sf.write(str(p_split), wav_with_pause, sr, subtype="PCM_16")
    sf.write(str(p_cont), wav_continuous, sr, subtype="PCM_16")

    manifest_in = tmp_path / "manifest.jsonl"
    rows = [
        {
            "id": "utt_split",
            "text": "今天天气很好，欢迎来到现场。",
            "language": "zh-TW",
            "wav": str(p_split),
            "duration": round(len(wav_with_pause) / sr, 3),
            "asr_sim": 0.98,
            "phoneme_ids": [],
        },
        {
            "id": "utt_cont",
            "text": "今天天气很好，欢迎来到现场。",
            "language": "zh-TW",
            "wav": str(p_cont),
            "duration": round(len(wav_continuous) / sr, 3),
            "asr_sim": 0.98,
            "phoneme_ids": [],
        },
    ]
    manifest_in.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )

    manifest_out = tmp_path / "manifest.clean.jsonl"
    clause_dir = tmp_path / "clauses"
    stats = clean_manifest.clean_manifest_file(
        manifest_in=manifest_in,
        manifest_out=manifest_out,
        word_lexicon=word_lexicon,
        tok_to_id=tok_to_id,
        add_short_clauses=True,
        clause_wav_dir=clause_dir,
        converter=_IdentityConverter(),
    )

    cleaned = [
        json.loads(line)
        for line in manifest_out.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = [r["id"] for r in cleaned]
    assert "utt_split" in ids
    assert "utt_cont" in ids
    assert "utt_split_c0" in ids
    assert "utt_split_c1" in ids
    assert "utt_cont_c0" not in ids
    assert "utt_cont_c1" not in ids
    assert stats["short_clauses_added"] == 2

    by_id = {r["id"]: r for r in cleaned}
    assert Path(by_id["utt_split_c0"]["wav"]).is_file()
    assert Path(by_id["utt_split_c1"]["wav"]).is_file()
    assert by_id["utt_split_c0"]["phoneme_ids"] == [10, 11, 11, 12, 13, 14]
    assert by_id["utt_split_c1"]["phoneme_ids"] == [15, 16, 17, 18, 19, 20, 5]

    parser = clean_manifest.build_arg_parser()
    parsed = parser.parse_args(["--add-short-clauses"])
    assert parsed.add_short_clauses is True


def _build_tiny_matcha_like_module():
    import torch

    class _TinyEncoder(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.emb = torch.nn.Embedding(32, 8)
            self.prenet = torch.nn.Linear(8, 8)
            self.encoder = torch.nn.Linear(8, 8)
            self.proj_m = torch.nn.Linear(8, 4)
            self.proj_w = torch.nn.Linear(8, 1)

    class _TinyModel(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.encoder = _TinyEncoder()
            self.decoder = torch.nn.Linear(4, 4)

    return _TinyModel()


def test_train_matcha_cli_defaults_and_dur_stabilization_controls():
    import torch
    import train_matcha

    parser = train_matcha.build_arg_parser()
    defaults = parser.parse_args([])
    assert defaults.pad_silence_ms == pytest.approx(0.0)
    assert defaults.dur_min_frames == pytest.approx(4.0)
    assert defaults.dur_max_frames == pytest.approx(28.0)
    assert defaults.base_mas_guide is False
    assert defaults.dur_anchor == pytest.approx(0.0)
    assert defaults.decoder_anchor == pytest.approx(0.02)
    assert defaults.non_cjk_mu_anchor == pytest.approx(0.5)
    assert defaults.cfm_t_max == pytest.approx(0.85)
    assert defaults.freeze_dur_predictor is True
    assert defaults.freeze_decoder_down00 is True
    assert defaults.eval_backbone is True
    assert defaults.bucket_batching is True

    custom = parser.parse_args(
        [
            "--base-mas-guide",
            "--dur-anchor",
            "0.5",
            "--decoder-anchor",
            "0.05",
            "--no-freeze-dur-predictor",
            "--freeze-emb",
            "--full-seq",
        ]
    )
    assert custom.base_mas_guide is True
    assert custom.dur_anchor == pytest.approx(0.5)
    assert custom.decoder_anchor == pytest.approx(0.05)
    assert custom.freeze_dur_predictor is False
    assert custom.freeze_emb is True
    assert custom.full_seq is True

    # Freeze duration predictor & decoder down_blocks[0][0] compose with freeze_emb
    model = _build_tiny_matcha_like_module()
    model.decoder = torch.nn.Module()
    model.decoder.estimator = torch.nn.Module()
    model.decoder.estimator.down_blocks = torch.nn.ModuleList(
        [torch.nn.ModuleList([torch.nn.Linear(4, 4), torch.nn.Linear(4, 4)])]
    )
    train_matcha.apply_freeze_policy(
        model,
        freeze_emb=True,
        freeze_dur_predictor=True,
        freeze_decoder_down00=True,
    )
    assert all(not p.requires_grad for p in model.encoder.emb.parameters())
    assert all(not p.requires_grad for p in model.encoder.proj_w.parameters())
    assert all(p.requires_grad for p in model.encoder.proj_m.parameters())
    assert all(p.requires_grad for p in model.encoder.prenet.parameters())
    assert all(not p.requires_grad for p in model.decoder.estimator.down_blocks[0][0].parameters())
    assert all(p.requires_grad for p in model.decoder.estimator.down_blocks[0][1].parameters())

    # L2-SP dur-anchor anchors encoder.proj_w and disables AdamW weight_decay on proj_w & decoder
    model2 = _build_tiny_matcha_like_module()
    groups = train_matcha.build_optimizer_param_groups(
        model2,
        lr=1e-4,
        encoder_lr_scale=0.2,
        proj_lr_scale=0.3,
        encoder_anchor=0.0,
        dur_anchor=0.5,
        decoder_anchor=0.02,
    )
    proj_w_ids = {id(p) for p in model2.encoder.proj_w.parameters()}
    proj_w_groups = [
        g for g in groups if any(id(p) in proj_w_ids for p in g["params"])
    ]
    assert len(proj_w_groups) == 1
    assert proj_w_groups[0]["weight_decay"] == 0.0
    assert proj_w_groups[0]["lr"] == pytest.approx(3e-5)
    assert groups[0]["weight_decay"] == 0.0
    assert len(train_matcha.collect_decoder_anchor_pairs(model2, 0.02)) > 0

    # BucketBatchSampler groups similar lengths together cleanly
    sampler = train_matcha.BucketBatchSampler([100, 300, 105, 305], batch_size=2, seed=7, jitter=0.0)
    batches = list(sampler)
    assert len(batches) == 2
    assert {frozenset(b) for b in batches} == {frozenset({0, 2}), frozenset({1, 3})}

    enc_anchors, dur_anchors = train_matcha.collect_anchor_pairs(
        model2, encoder_anchor=0.0, dur_anchor=0.5
    )
    assert enc_anchors == []
    assert {id(p) for p, _ in dur_anchors} == proj_w_ids
    zero_pen = train_matcha.compute_l2sp_penalty(dur_anchors, 0.5)
    assert float(zero_pen.detach().item()) == pytest.approx(0.0)

    with torch.no_grad():
        for p in model2.encoder.proj_w.parameters():
            p.add_(1.0)
    expected_elems = sum(p.numel() for p in model2.encoder.proj_w.parameters())
    penalty = train_matcha.compute_l2sp_penalty(dur_anchors, 0.5)
    assert float(penalty.detach().item()) == pytest.approx(0.5 * 0.5 * expected_elems, rel=1e-5)


def _python_maximum_path(value, mask):
    """Pure-PyTorch exact monotonic alignment DP matching monotonic_align.maximum_path."""
    import torch

    b, t_x, t_y = value.shape
    path = torch.zeros_like(value)
    for bi in range(b):
        tx = int(mask[bi, :, 0].sum().item())
        ty = int(mask[bi, 0, :].sum().item())
        dp = torch.full((tx, ty), float("-inf"), dtype=torch.float32)
        dp[0, 0] = float(value[bi, 0, 0].item())
        for j in range(1, ty):
            for i in range(tx):
                stay = dp[i, j - 1]
                step = dp[i - 1, j - 1] if i > 0 else torch.tensor(float("-inf"))
                dp[i, j] = max(stay, step) + float(value[bi, i, j].item())
        i = tx - 1
        for j in range(ty - 1, -1, -1):
            path[bi, i, j] = 1.0
            if i > 0 and j > 0 and dp[i - 1, j - 1] >= dp[i, j - 1]:
                i -= 1
    return path


def test_train_matcha_base_mas_guide_uses_frozen_base_encoder_and_backprops_training_model():
    import math
    import torch
    import train_matcha

    class _MockEncoder(torch.nn.Module):
        def __init__(self, tok0_val: float, tok1_val: float, logw_val: float) -> None:
            super().__init__()
            init_mu = torch.zeros(1, 4, 2, dtype=torch.float32)
            init_mu[:, :, 0] = tok0_val
            init_mu[:, :, 1] = tok1_val
            self.mu_param = torch.nn.Parameter(init_mu)
            self.logw_param = torch.nn.Parameter(torch.full((1, 1, 2), logw_val, dtype=torch.float32))

        def forward(self, x, x_lengths, spks=None):
            bsz, t_x = x.shape
            x_mask = (torch.arange(t_x, device=x.device).unsqueeze(0) < x_lengths.unsqueeze(1)).unsqueeze(1).float()
            return (
                self.mu_param.expand(bsz, -1, -1) * x_mask,
                self.logw_param.expand(bsz, -1, -1) * x_mask,
                x_mask,
            )

    class _MockDecoder(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.scale = torch.nn.Parameter(torch.tensor(1.0))

        def compute_loss(self, x1, mask, mu, spks=None, cond=None):
            diff = (((x1 - mu * self.scale) ** 2) * mask).sum() / mask.sum().clamp_min(1.0)
            return diff, None

    class _MockMatcha(torch.nn.Module):
        def __init__(self, encoder) -> None:
            super().__init__()
            self.n_spks = 1
            self.n_feats = 4
            self.prior_loss = True
            self.encoder = encoder
            self.decoder = _MockDecoder()

    # Target mel y has 4 frames near 0.0 and 4 frames near 10.0 -> true durations [4, 4]
    y = torch.zeros(1, 4, 8, dtype=torch.float32)
    y[:, :, 4:] = 10.0
    x = torch.tensor([[20, 21]], dtype=torch.long)
    x_len = torch.tensor([2], dtype=torch.long)
    y_len = torch.tensor([8], dtype=torch.long)

    # Frozen base encoder matches y's [0, 10] structure; training encoder has drifted to [10, 0]
    base_encoder = _MockEncoder(tok0_val=0.0, tok1_val=10.0, logw_val=0.0).eval()
    for p in base_encoder.parameters():
        p.requires_grad = False

    train_model = _MockMatcha(
        _MockEncoder(tok0_val=10.0, tok1_val=0.0, logw_val=math.log(4.0))
    )

    dur_loss, prior_loss, diff_loss = train_matcha.forward_with_base_mas_guide(
        train_model,
        base_encoder,
        x,
        x_len,
        y,
        y_len,
        out_size=None,
        maximum_path_fn=_python_maximum_path,
    )

    # Because base_encoder aligns [4, 4] and training logw == log(4), dur_loss must be ~0!
    assert float(dur_loss.detach().item()) == pytest.approx(0.0, abs=1e-5)
    assert float(prior_loss.detach().item()) > 0.0
    assert float(diff_loss.detach().item()) > 0.0

    (dur_loss + prior_loss + diff_loss).backward()
    assert train_model.encoder.mu_param.grad is not None
    assert train_model.decoder.scale.grad is not None
    assert all(p.grad is None for p in base_encoder.parameters())

    # Also verify cropped out_size path runs cleanly
    train_model.zero_grad(set_to_none=True)
    dur_c, prior_c, diff_c = train_matcha.forward_with_base_mas_guide(
        train_model,
        base_encoder,
        x,
        x_len,
        y,
        y_len,
        out_size=4,
        maximum_path_fn=_python_maximum_path,
    )
    assert float(dur_c.detach().item()) == pytest.approx(0.0, abs=1e-5)
    (dur_c + prior_c + diff_c).backward()
    assert train_model.decoder.scale.grad is not None


def test_export_matcha_onnx_write_metadata_and_verify_uses_max_num_sentences_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import json
    import types
    import export_matcha_onnx

    parser = export_matcha_onnx.build_arg_parser()
    defaults = parser.parse_args([])
    assert defaults.write_metadata is False
    assert defaults.num_ode_steps == 3
    assert defaults.noise_scale_factor == pytest.approx(1.0)
    assert defaults.skip_verify is False

    parsed = parser.parse_args(
        [
            "--write-metadata",
            "--teacher",
            "edgetts",
            "--voice",
            "zh-TW-HsiaoChenNeural",
            "--num-ode-steps",
            "4",
            "--noise-scale-factor",
            "0.75",
        ]
    )
    assert parsed.write_metadata is True
    assert parsed.teacher == "edgetts"
    assert parsed.voice == "zh-TW-HsiaoChenNeural"
    assert parsed.num_ode_steps == 4
    assert parsed.noise_scale_factor == pytest.approx(0.75)

    # Edge-TTS metadata must enforce Research / Non-commercial + NOTICE-NON-COMMERCIAL.txt
    edge_dir = tmp_path / "zh-tw-edge"
    meta = export_matcha_onnx.write_bundle_metadata(
        edge_dir,
        ckpt=tmp_path / "best.pt",
        num_ode_steps=4,
        teacher="edgetts",
        voice="zh-TW-HsiaoChenNeural",
    )
    assert meta["non_commercial"] is True
    assert meta["license_tag"] == "Research / Non-commercial"
    assert (edge_dir / "training_metadata.json").is_file()
    saved = json.loads((edge_dir / "training_metadata.json").read_text(encoding="utf-8"))
    assert saved["non_commercial"] is True
    assert saved["num_ode_steps"] == 4
    notice_text = (edge_dir / "NOTICE-NON-COMMERCIAL.txt").read_text(encoding="utf-8")
    assert "Research / Non-commercial" in notice_text
    assert "zh-TW-HsiaoChenNeural" in notice_text

    # Non-edge metadata without --non-commercial does not write NOTICE-NON-COMMERCIAL.txt
    local_dir = tmp_path / "zh-tw-local"
    meta_local = export_matcha_onnx.write_bundle_metadata(
        local_dir,
        ckpt=tmp_path / "best.pt",
        num_ode_steps=3,
        teacher="cosyvoice",
        voice="prompt.wav",
    )
    assert meta_local["non_commercial"] is False
    assert (local_dir / "training_metadata.json").is_file()
    assert not (local_dir / "NOTICE-NON-COMMERCIAL.txt").exists()

    # _verify_sherpa_onnx_bundle must construct OfflineTtsConfig with max_num_sentences=0
    captured_configs: list = []

    class _Cfg:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    class _Audio:
        samples = [0.1] * 1600
        sample_rate = 16000

    class _OfflineTts:
        def __init__(self, cfg):
            captured_configs.append(cfg)

        def generate(self, text, sid=0, speed=1.0):
            return _Audio()

    fake_sherpa = types.ModuleType("sherpa_onnx")
    fake_sherpa.OfflineTtsMatchaModelConfig = _Cfg
    fake_sherpa.OfflineTtsModelConfig = _Cfg
    fake_sherpa.OfflineTtsConfig = _Cfg
    fake_sherpa.OfflineTts = _OfflineTts
    monkeypatch.setitem(sys.modules, "sherpa_onnx", fake_sherpa)

    export_matcha_onnx._verify_sherpa_onnx_bundle(edge_dir)
    assert len(captured_configs) == 1
    assert getattr(captured_configs[0], "max_num_sentences", None) == 0


def test_export_matcha_onnx_wise_ft_soup_cli_interpolation_and_metadata(tmp_path: Path):
    import json
    import torch
    import export_matcha_onnx

    parser = export_matcha_onnx.build_arg_parser()
    defaults = parser.parse_args([])
    assert defaults.base_ckpt is None
    assert defaults.base_soup_alpha == pytest.approx(1.0)

    parsed = parser.parse_args(
        [
            "--base-ckpt",
            str(tmp_path / "base.bin"),
            "--base-soup-alpha",
            "0.75",
        ]
    )
    assert parsed.base_ckpt == tmp_path / "base.bin"
    assert parsed.base_soup_alpha == pytest.approx(0.75)

    class _TinyExportModel(torch.nn.Module):
        def __init__(self, fill_val: float, step_count: int) -> None:
            super().__init__()
            self.weight = torch.nn.Parameter(torch.full((2, 3), fill_val, dtype=torch.float32))
            self.bias = torch.nn.Parameter(torch.full((2,), fill_val * 2.0, dtype=torch.float32))
            self.register_buffer("step_counter", torch.tensor(step_count, dtype=torch.long))
            self.register_buffer("ft_only_buf", torch.tensor([9.0], dtype=torch.float32))

    ft_model = _TinyExportModel(fill_val=4.0, step_count=100)
    base_ckpt = tmp_path / "base.bin"
    torch.save(
        {
            "model_state_dict": {
                "model.weight": torch.full((2, 3), 0.0, dtype=torch.float32),
                "model.bias": torch.full((2,), 0.0, dtype=torch.float32),
                "model.step_counter": torch.tensor(1, dtype=torch.long),
                "model.extra_unused": torch.tensor([123.0], dtype=torch.float32),
            }
        },
        str(base_ckpt),
    )

    blended = export_matcha_onnx.apply_base_weight_soup(ft_model, base_ckpt, alpha=0.75)
    assert blended == 2
    assert torch.allclose(ft_model.weight, torch.full((2, 3), 3.0))
    assert torch.allclose(ft_model.bias, torch.full((2,), 6.0))
    # Integer buffer & ft-only buffer must remain untouched
    assert int(ft_model.step_counter.item()) == 100
    assert torch.allclose(ft_model.ft_only_buf, torch.tensor([9.0]))

    # alpha=1.0 is a no-op
    ft_noop = _TinyExportModel(fill_val=5.0, step_count=7)
    assert export_matcha_onnx.apply_base_weight_soup(ft_noop, base_ckpt, alpha=1.0) == 0
    assert torch.allclose(ft_noop.weight, torch.full((2, 3), 5.0))

    # Invalid alpha raises ValueError
    with pytest.raises(ValueError):
        export_matcha_onnx.apply_base_weight_soup(ft_noop, base_ckpt, alpha=0.0)
    with pytest.raises(ValueError):
        export_matcha_onnx.apply_base_weight_soup(ft_noop, base_ckpt, alpha=1.2)

    # Metadata records base_soup_alpha
    out_dir = tmp_path / "soup-bundle"
    meta = export_matcha_onnx.write_bundle_metadata(
        out_dir,
        ckpt=tmp_path / "best.pt",
        num_ode_steps=4,
        teacher="edgetts",
        voice="zh-TW-HsiaoChenNeural",
        base_soup_alpha=0.75,
    )
    assert meta["base_soup_alpha"] == pytest.approx(0.75)
    saved = json.loads((out_dir / "training_metadata.json").read_text(encoding="utf-8"))
    assert saved["base_soup_alpha"] == pytest.approx(0.75)








