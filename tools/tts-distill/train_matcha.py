#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Portions (`forward_with_base_mas_guide`) adapted from Matcha-TTS (`MatchaTTS.forward`).
# Copyright (c) 2023 Shivam Mehta.
# Licensed under the MIT License.
# Modified by HongXian0903, 2026. See THIRD_PARTY_NOTICES.md.

"""Fine-tune Matcha-TTS on distilled zh-TW + en-US audio.

`forward_with_base_mas_guide` adapts `MatchaTTS.forward` from Matcha-TTS
(Copyright (c) 2023 Shivam Mehta, MIT License; Modified by HongXian0903, 2026).
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import time
from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf
import torch
from torch.utils.data import DataLoader, Dataset

from matcha_arch import VocosMelExtractor, load_sherpa_checkpoint


class DistilledMatchaDataset(Dataset):
    def __init__(
        self,
        manifest_path: Path,
        mel_mean: float,
        mel_std: float,
        target_rms: float = 0.11,
        pad_silence_ms: float = 120.0,
    ) -> None:
        self.items = [
            json.loads(line)
            for line in manifest_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.mel_mean = float(mel_mean)
        self.mel_std = float(mel_std)
        self.target_rms = float(target_rms)
        self.pad_samples = max(0, int(round(16000.0 * float(pad_silence_ms) / 1000.0)))
        self.extractor = VocosMelExtractor()

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, torch.Tensor]:
        item = self.items[index]
        wav_np, sr = sf.read(item["wav"], dtype="float32")
        if wav_np.ndim > 1:
            wav_np = wav_np.mean(axis=1)
        if sr != 16000:
            raise ValueError(f"Expected 16kHz audio, got {sr} for {item['wav']}")
        if self.target_rms > 0 and wav_np.size:
            rms = float(np.sqrt(np.mean(wav_np**2)))
            if rms > 1e-4:
                gain = self.target_rms / rms
                peak_after = float(np.max(np.abs(wav_np))) * gain
                if peak_after > 0.75:
                    gain *= 0.75 / peak_after
                wav_np = wav_np * gain
        if self.pad_samples > 0:
            wav_np = np.pad(wav_np, (self.pad_samples, self.pad_samples), mode="constant")
        wav_t = torch.from_numpy(wav_np)
        with torch.no_grad():
            mel = self.extractor(wav_t)
            mel = (mel - self.mel_mean) / self.mel_std
        x = torch.tensor(item["phoneme_ids"], dtype=torch.long)
        return x, mel


def _collate_batch(batch: list[tuple[torch.Tensor, torch.Tensor]]):
    x_lengths = torch.tensor([x.shape[0] for x, _ in batch], dtype=torch.long)
    y_lengths = torch.tensor([m.shape[-1] for _, m in batch], dtype=torch.long)
    max_x = int(x_lengths.max().item())
    # Pad y length to multiple of 4 (UNet downsampling factor = 4)
    max_y = int(math.ceil(int(y_lengths.max().item()) / 4.0) * 4)

    x_pad = torch.zeros(len(batch), max_x, dtype=torch.long)
    y_pad = torch.zeros(len(batch), 80, max_y, dtype=torch.float32)
    for i, (x, m) in enumerate(batch):
        x_pad[i, : x.shape[0]] = x
        y_pad[i, :, : m.shape[-1]] = m
    return x_pad, x_lengths, y_pad, y_lengths


def _save_checkpoint(path: Path, model: torch.nn.Module, step: int, loss: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "step": step,
            "loss": float(loss),
            "model_state_dict": model.state_dict(),
        },
        str(path),
    )


def apply_freeze_policy(
    model: torch.nn.Module,
    *,
    freeze_encoder: bool = False,
    freeze_encoder_body: bool = False,
    freeze_emb: bool = False,
    freeze_dur_predictor: bool = False,
) -> None:
    """Freeze selected encoder components while preserving composable duration-predictor locking."""
    if freeze_encoder:
        for param in model.encoder.parameters():
            param.requires_grad = False
    elif freeze_encoder_body:
        for sub_name in ("emb", "prenet", "encoder"):
            sub = getattr(model.encoder, sub_name, None)
            if sub is not None:
                for param in sub.parameters():
                    param.requires_grad = False
    elif freeze_emb:
        for param in model.encoder.emb.parameters():
            param.requires_grad = False

    if freeze_dur_predictor:
        proj_w = getattr(model.encoder, "proj_w", None)
        if proj_w is not None:
            for param in proj_w.parameters():
                param.requires_grad = False


def build_optimizer_param_groups(
    model: torch.nn.Module,
    *,
    lr: float,
    encoder_lr_scale: float,
    proj_lr_scale: float,
    encoder_anchor: float = 0.0,
    dur_anchor: float = 0.0,
) -> list[dict]:
    """Split trainable parameters into decoder, encoder body, proj_m, and proj_w AdamW groups."""
    enc_params, proj_m_params, proj_w_params, dec_params = [], [], [], []
    for name, param in model.named_parameters():
        if not param.requires_grad:
            continue
        if name.startswith("encoder.proj_w.") or name == "encoder.proj_w":
            proj_w_params.append(param)
        elif name.startswith("encoder.proj_"):
            proj_m_params.append(param)
        elif name.startswith("encoder."):
            enc_params.append(param)
        else:
            dec_params.append(param)

    param_groups: list[dict] = [{"params": dec_params, "lr": lr}]
    if enc_params and encoder_lr_scale > 0:
        enc_group: dict = {"params": enc_params, "lr": lr * encoder_lr_scale}
        if encoder_anchor > 0:
            enc_group["weight_decay"] = 0.0
        param_groups.append(enc_group)
    elif enc_params:
        for param in enc_params:
            param.requires_grad = False

    proj_scale = encoder_lr_scale if proj_lr_scale < 0 else proj_lr_scale
    if proj_m_params and proj_scale > 0:
        param_groups.append({"params": proj_m_params, "lr": lr * proj_scale})
    elif proj_m_params:
        for param in proj_m_params:
            param.requires_grad = False

    if proj_w_params and proj_scale > 0:
        proj_w_group: dict = {"params": proj_w_params, "lr": lr * proj_scale}
        if dur_anchor > 0:
            proj_w_group["weight_decay"] = 0.0
        param_groups.append(proj_w_group)
    elif proj_w_params:
        for param in proj_w_params:
            param.requires_grad = False

    return param_groups


def collect_anchor_pairs(
    model: torch.nn.Module,
    *,
    encoder_anchor: float = 0.0,
    dur_anchor: float = 0.0,
) -> tuple[list[tuple[torch.nn.Parameter, torch.Tensor]], list[tuple[torch.nn.Parameter, torch.Tensor]]]:
    """Snapshot base weights for L2-SP regularization of encoder body and/or duration predictor."""
    enc_anchor_pairs: list[tuple[torch.nn.Parameter, torch.Tensor]] = []
    if encoder_anchor > 0:
        enc_anchor_pairs = [
            (param, param.detach().clone().float())
            for name, param in model.named_parameters()
            if param.requires_grad and name.startswith(("encoder.prenet.", "encoder.encoder."))
        ]

    dur_anchor_pairs: list[tuple[torch.nn.Parameter, torch.Tensor]] = []
    if dur_anchor > 0:
        dur_anchor_pairs = [
            (param, param.detach().clone().float())
            for name, param in model.named_parameters()
            if param.requires_grad and (name.startswith("encoder.proj_w.") or name == "encoder.proj_w")
        ]

    return enc_anchor_pairs, dur_anchor_pairs


def compute_l2sp_penalty(
    anchor_pairs: list[tuple[torch.nn.Parameter, torch.Tensor]],
    weight: float,
) -> torch.Tensor | float:
    """Compute `0.5 * weight * sum(||p - p_base||_2^2)` over anchored parameter pairs."""
    if not anchor_pairs or weight <= 0:
        return 0.0
    reg = sum(((p.float() - ref) ** 2).sum() for p, ref in anchor_pairs)
    return 0.5 * float(weight) * reg


def _sequence_mask(length: torch.Tensor, max_length: int | None = None) -> torch.Tensor:
    if max_length is None:
        max_length = int(length.max().item())
    x = torch.arange(max_length, dtype=length.dtype, device=length.device)
    return x.unsqueeze(0) < length.unsqueeze(1)


def _duration_loss(logw: torch.Tensor, logw_: torch.Tensor, lengths: torch.Tensor) -> torch.Tensor:
    return torch.sum((logw - logw_) ** 2) / torch.sum(lengths)


def _default_maximum_path_fn() -> Callable[[torch.Tensor, torch.Tensor], torch.Tensor]:
    from matcha_arch import ensure_matcha_import_path

    ensure_matcha_import_path()
    import matcha.utils.monotonic_align as monotonic_align

    return monotonic_align.maximum_path


def forward_with_base_mas_guide(
    model: torch.nn.Module,
    base_encoder: torch.nn.Module,
    x: torch.Tensor,
    x_lengths: torch.Tensor,
    y: torch.Tensor,
    y_lengths: torch.Tensor,
    *,
    spks: torch.Tensor | None = None,
    out_size: int | None = None,
    cond: torch.Tensor | None = None,
    maximum_path_fn: Callable[[torch.Tensor, torch.Tensor], torch.Tensor] | None = None,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Compute MatchaTTS losses using MAS alignment `attn` derived from frozen `base_encoder`.

    Adapted from `MatchaTTS.forward` in Matcha-TTS
    (Copyright (c) 2023 Shivam Mehta, MIT License; Modified by HongXian0903, 2026).
    """
    if getattr(model, "n_spks", 1) > 1 and spks is not None:
        spks = model.spk_emb(spks)

    mu_x, logw, x_mask = model.encoder(x, x_lengths, spks)
    y_max_length = y.shape[-1]
    y_mask = _sequence_mask(y_lengths, y_max_length).unsqueeze(1).to(x_mask)
    attn_mask = x_mask.unsqueeze(-1) * y_mask.unsqueeze(2)

    mas_fn = maximum_path_fn if maximum_path_fn is not None else _default_maximum_path_fn()
    with torch.no_grad():
        base_mu_x, _, _ = base_encoder(x, x_lengths, spks)
        base_mu_f = base_mu_x.float()
        y_f = y.float()
        const = -0.5 * math.log(2 * math.pi) * model.n_feats
        factor = -0.5 * torch.ones(base_mu_f.shape, dtype=torch.float32, device=base_mu_f.device)
        y_square = torch.matmul(factor.transpose(1, 2), y_f**2)
        y_mu_double = torch.matmul(2.0 * (factor * base_mu_f).transpose(1, 2), y_f)
        mu_square = torch.sum(factor * (base_mu_f**2), 1).unsqueeze(-1)
        log_prior = y_square - y_mu_double + mu_square + const

        attn = mas_fn(log_prior, attn_mask.squeeze(1).float())
        attn = attn.detach().to(dtype=mu_x.dtype, device=mu_x.device)

    logw_ = torch.log(1e-8 + torch.sum(attn.unsqueeze(1), -1)) * x_mask
    dur_loss = _duration_loss(logw, logw_, x_lengths)

    if out_size is not None:
        max_offset = (y_lengths - out_size).clamp(0)
        offset_ranges = list(zip([0] * max_offset.shape[0], max_offset.cpu().numpy()))
        out_offset = torch.LongTensor(
            [random.choice(range(start, end)) if end > start else 0 for start, end in offset_ranges]
        ).to(y_lengths)
        attn_cut = torch.zeros(attn.shape[0], attn.shape[1], out_size, dtype=attn.dtype, device=attn.device)
        y_cut = torch.zeros(y.shape[0], model.n_feats, out_size, dtype=y.dtype, device=y.device)

        y_cut_lengths = []
        for i, (y_, out_offset_) in enumerate(zip(y, out_offset)):
            y_cut_length = out_size + (y_lengths[i] - out_size).clamp(None, 0)
            y_cut_lengths.append(y_cut_length)
            cut_lower, cut_upper = out_offset_, out_offset_ + y_cut_length
            y_cut[i, :, :y_cut_length] = y_[:, cut_lower:cut_upper]
            attn_cut[i, :, :y_cut_length] = attn[i, :, cut_lower:cut_upper]

        y_cut_lengths_t = torch.LongTensor(y_cut_lengths).to(y_lengths.device)
        y_cut_mask = _sequence_mask(y_cut_lengths_t, out_size).unsqueeze(1).to(y_mask)

        attn = attn_cut
        y = y_cut
        y_mask = y_cut_mask

    mu_y = torch.matmul(attn.squeeze(1).transpose(1, 2), mu_x.transpose(1, 2))
    mu_y = mu_y.transpose(1, 2)

    diff_loss, _ = model.decoder.compute_loss(x1=y, mask=y_mask, mu=mu_y, spks=spks, cond=cond)

    if getattr(model, "prior_loss", True):
        prior_loss = torch.sum(0.5 * ((y - mu_y) ** 2 + math.log(2 * math.pi)) * y_mask)
        prior_loss = prior_loss / (torch.sum(y_mask) * model.n_feats)
    else:
        prior_loss = torch.tensor(0.0, device=y.device, dtype=y.dtype)

    return dur_loss, prior_loss, diff_loss


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/tts/distill/manifest.jsonl"))
    parser.add_argument(
        "--base-ckpt",
        type=Path,
        default=Path(".local/matcha-base/pytorch_model_sherpa.bin"),
    )
    parser.add_argument("--out-dir", type=Path, default=Path(".local/matcha-train"))
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--epochs", type=int, default=35)
    parser.add_argument("--max-steps", type=int, default=0, help="Stop after N steps if > 0")
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--encoder-lr-scale", type=float, default=0.2, help="LR multiplier for text encoder")
    parser.add_argument(
        "--proj-lr-scale",
        type=float,
        default=-1.0,
        help="Optional separate LR multiplier for encoder.proj_m/proj_w (<0 reuses --encoder-lr-scale)",
    )
    parser.add_argument("--freeze-emb", action="store_true", help="Freeze phoneme embedding table to preserve unseen tokens")
    parser.add_argument("--freeze-encoder", action="store_true", help="Freeze the entire text encoder (decoder-only voice adaptation)")
    parser.add_argument(
        "--freeze-encoder-body",
        action="store_true",
        help="Freeze emb, prenet, and 6-layer RoPE transformer while adapting proj_m, proj_w, and decoder",
    )
    parser.add_argument(
        "--freeze-dur-predictor",
        action="store_true",
        help="Freeze encoder.proj_w (duration predictor) to preserve base phoneme timing",
    )
    parser.add_argument(
        "--base-mas-guide",
        action="store_true",
        help="Compute MAS alignment path attn using frozen base encoder mu_x to prevent alignment drift",
    )
    parser.add_argument(
        "--dur-anchor",
        type=float,
        default=0.0,
        help="L2-SP weight anchoring encoder.proj_w (duration predictor) to base checkpoint",
    )
    parser.add_argument("--full-seq", action="store_true", help="Train on full utterances instead of 172-frame random crops")
    parser.add_argument("--pad-silence-ms", type=float, default=120.0, help="Digital silence padded at wav boundaries (ms)")
    parser.add_argument("--encoder-anchor", type=float, default=0.0, help="L2-SP weight anchoring encoder prenet/transformer to base checkpoint")
    parser.add_argument("--dur-bounds-weight", type=float, default=0.0, help="Hinge penalty weight keeping speech phoneme durations within [min, max] frames")
    parser.add_argument("--dur-min-frames", type=float, default=4.0, help="Minimum target frames per non-punctuation phoneme when --dur-bounds-weight > 0")
    parser.add_argument("--dur-max-frames", type=float, default=28.0, help="Maximum target frames per non-punctuation phoneme when --dur-bounds-weight > 0")
    parser.add_argument("--save-every", type=int, default=250)
    parser.add_argument("--num-workers", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true", help="Verify strict load and 2 CUDA steps")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = load_sherpa_checkpoint(args.base_ckpt, out_size=172).to(device)
    param_count = sum(p.numel() for p in model.parameters())
    print(f"Loaded MatchaTTS ({param_count/1e6:.2f}M params) on {device}")

    base_encoder: torch.nn.Module | None = None
    if args.base_mas_guide:
        base_encoder = copy.deepcopy(model.encoder).eval()
        for param in base_encoder.parameters():
            param.requires_grad = False

    if args.dry_run:
        bs = min(args.batch_size, 4)
        x = torch.randint(1, 2180, (bs, 32), device=device)
        x_len = torch.full((bs,), 32, dtype=torch.long, device=device)
        y = torch.randn(bs, 80, 180, device=device)
        y_len = torch.full((bs,), 180, dtype=torch.long, device=device)
        opt = torch.optim.AdamW(model.parameters(), lr=args.lr)
        for s in range(2):
            opt.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=device.type == "cuda"):
                if base_encoder is not None:
                    dur_l, prior_l, diff_l = forward_with_base_mas_guide(
                        model, base_encoder, x, x_len, y, y_len, out_size=172
                    )
                else:
                    dur_l, prior_l, diff_l = model(x, x_len, y, y_len, out_size=172)
                loss = dur_l + prior_l + diff_l
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            print(f"dry-run step={s+1} loss={float(loss.item()):.4f}")
        return 0

    dataset = DistilledMatchaDataset(
        args.manifest,
        mel_mean=float(model.mel_mean.item()),
        mel_std=float(model.mel_std.item()),
        pad_silence_ms=args.pad_silence_ms,
    )
    if len(dataset) == 0:
        raise RuntimeError(f"Empty manifest: {args.manifest}")

    loader = DataLoader(
        dataset,
        batch_size=args.batch_size,
        shuffle=True,
        drop_last=len(dataset) >= args.batch_size,
        num_workers=args.num_workers,
        collate_fn=_collate_batch,
        pin_memory=device.type == "cuda",
    )

    apply_freeze_policy(
        model,
        freeze_encoder=args.freeze_encoder,
        freeze_encoder_body=args.freeze_encoder_body,
        freeze_emb=args.freeze_emb,
        freeze_dur_predictor=args.freeze_dur_predictor,
    )
    param_groups = build_optimizer_param_groups(
        model,
        lr=args.lr,
        encoder_lr_scale=args.encoder_lr_scale,
        proj_lr_scale=args.proj_lr_scale,
        encoder_anchor=args.encoder_anchor,
        dur_anchor=args.dur_anchor,
    )
    enc_anchor_pairs, dur_anchor_pairs = collect_anchor_pairs(
        model,
        encoder_anchor=args.encoder_anchor,
        dur_anchor=args.dur_anchor,
    )

    optimizer = torch.optim.AdamW(param_groups, lr=args.lr, weight_decay=1e-4)
    total_steps = args.max_steps if args.max_steps > 0 else max(1, args.epochs * len(loader))
    warmup_steps = min(200, max(1, total_steps // 10))
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer,
        lambda s: min(1.0, (s + 1) / warmup_steps) * 0.5 * (1.0 + math.cos(math.pi * min(s, total_steps) / total_steps)),
    )

    best_loss = float("inf")
    saved_best_this_run = False
    ema_loss: float | None = None
    step = 0
    t0 = time.perf_counter()
    captured_logw: list[torch.Tensor] = []
    if args.dur_bounds_weight > 0:
        model.encoder.register_forward_hook(
            lambda _mod, _inp, out: captured_logw.append(out[1])
        )
    min_logw = math.log(max(1.0, args.dur_min_frames))
    max_logw = math.log(max(args.dur_min_frames + 1.0, args.dur_max_frames))

    model.train()
    for epoch in range(args.epochs):
        for x, x_len, y, y_len in loader:
            x = x.to(device, non_blocking=True)
            x_len = x_len.to(device, non_blocking=True)
            y = y.to(device, non_blocking=True)
            y_len = y_len.to(device, non_blocking=True)
            seg_len = None if args.full_seq else min(172, int(y.shape[-1] // 4) * 4)

            optimizer.zero_grad(set_to_none=True)
            captured_logw.clear()
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=device.type == "cuda"):
                effective_out_size = seg_len if (seg_len is None or seg_len >= 32) else None
                if base_encoder is not None:
                    dur_l, prior_l, diff_l = forward_with_base_mas_guide(
                        model, base_encoder, x, x_len, y, y_len, out_size=effective_out_size
                    )
                else:
                    dur_l, prior_l, diff_l = model(
                        x, x_len, y, y_len, out_size=effective_out_size
                    )
                loss = dur_l + prior_l + diff_l
                if captured_logw:
                    logw_pred = captured_logw[-1].float()
                    speech_mask = (x >= 15).unsqueeze(1).to(logw_pred.dtype)
                    short_pen = torch.relu(min_logw - logw_pred) ** 2
                    long_pen = torch.relu(logw_pred - max_logw) ** 2
                    bound_l = ((short_pen + long_pen) * speech_mask).sum() / speech_mask.sum().clamp_min(1.0)
                    loss = loss + args.dur_bounds_weight * bound_l
                if enc_anchor_pairs:
                    loss = loss + compute_l2sp_penalty(enc_anchor_pairs, args.encoder_anchor)
                if dur_anchor_pairs:
                    loss = loss + compute_l2sp_penalty(dur_anchor_pairs, args.dur_anchor)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()

            step += 1
            val = float(loss.item())
            ema_loss = val if ema_loss is None else (0.95 * ema_loss + 0.05 * val)
            if step % 20 == 0 or step == 1:
                print(
                    f"epoch={epoch+1} step={step}/{total_steps} loss={val:.4f} ema={ema_loss:.4f} "
                    f"(dur={float(dur_l):.3f} prior={float(prior_l):.3f} diff={float(diff_l):.3f}) "
                    f"elapsed={time.perf_counter()-t0:.1f}s",
                    flush=True,
                )
            if step >= min(200, total_steps // 2) and ema_loss < best_loss:
                best_loss = ema_loss
                saved_best_this_run = True
                _save_checkpoint(args.out_dir / "best.pt", model, step, ema_loss)
            if step % args.save_every == 0:
                _save_checkpoint(args.out_dir / "last.pt", model, step, ema_loss)
            if args.max_steps > 0 and step >= args.max_steps:
                break
        if args.max_steps > 0 and step >= args.max_steps:
            break

    last_loss = ema_loss if ema_loss is not None else best_loss
    _save_checkpoint(args.out_dir / "last.pt", model, step, last_loss)
    if not saved_best_this_run:
        _save_checkpoint(args.out_dir / "best.pt", model, step, last_loss)
    print(f"Training complete: steps={step}, best_ema={best_loss:.4f}, out={args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
