# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Lightweight TensorRT runtime runner for Chatterbox-Multilingual T3."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import threading
from time import perf_counter
from typing import Any

import torch

_TRT_RUNTIME_LOCK = threading.Lock()
_SHARED_TRT_LOGGER: Any = None
_SHARED_TRT_RUNTIME: Any = None


def _get_trt_runtime() -> Any:
    """Return a process-wide shared ``trt.Runtime`` instance with a single ``trt.Logger``."""
    global _SHARED_TRT_LOGGER, _SHARED_TRT_RUNTIME
    if _SHARED_TRT_RUNTIME is not None:
        return _SHARED_TRT_RUNTIME
    with _TRT_RUNTIME_LOCK:
        if _SHARED_TRT_RUNTIME is None:
            import tensorrt as trt

            _SHARED_TRT_LOGGER = trt.Logger(trt.Logger.ERROR)
            _SHARED_TRT_RUNTIME = trt.Runtime(_SHARED_TRT_LOGGER)
        return _SHARED_TRT_RUNTIME

NUM_LAYERS = 30
HIDDEN_SIZE = 1024
NUM_HEADS = 16
HEAD_DIM = 64
SPEECH_VOCAB = 8194
BATCH_SIZE = 2  # CFG conditional + unconditional
MAX_SEQ = 512
MIN_PREFILL_SEQ = 16
MAX_PREFILL_SEQ = 256
MASK_NEG_VAL = -30000.0  # Safe finite mask value in FP16

S3GEN_MIN_T = 16
S3GEN_MAX_T = 1536
S3GEN_CHANNELS = 80

# Exact alignment monitor heads from chatterbox/models/t3/inference/alignment_stream_analyzer.py
LLAMA_ALIGNED_HEADS: tuple[tuple[int, int], ...] = ((12, 15), (13, 11), (9, 2))

_DISABLED_MODES = frozenset({"off", "0", "false", "none", "disabled"})


def _cuda_graph_enabled() -> bool:
    import os

    raw = os.environ.get("NOVA_CHATTERBOX_CUDA_GRAPH", "1").strip().lower()
    return raw not in _DISABLED_MODES


def resolve_trt_engine_paths(trt_dir: Path, mode: str = "fp16") -> tuple[Path, Path] | None:
    """Return ``(prefill_engine, decode_engine)`` for ``mode`` when both files exist."""
    normalized = str(mode or "auto").strip().lower() or "auto"
    if normalized in _DISABLED_MODES:
        return None
    prec = "fp16" if normalized == "auto" else normalized
    if prec not in {"fp16", "q4"}:
        return None
    prefill_path = Path(trt_dir) / f"t3_prefill_{prec}.engine"
    decode_path = Path(trt_dir) / f"t3_decode_{prec}.engine"
    if prefill_path.is_file() and decode_path.is_file():
        return prefill_path, decode_path
    return None


def resolve_s3gen_trt_engine_path(trt_dir: Path, mode: str = "auto") -> Path | None:
    """Return ``s3gen_flow_fp16.engine`` path when TRT is enabled and the engine exists."""
    normalized = str(mode or "auto").strip().lower() or "auto"
    if normalized in _DISABLED_MODES:
        return None
    if normalized not in {"auto", "fp16", "q4"}:
        return None
    engine_path = Path(trt_dir) / "s3gen_flow_fp16.engine"
    return engine_path if engine_path.is_file() else None


def extract_rope_tables(t3: Any, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    """Precompute Llama3 rotary cosine/sine tables up to ``MAX_SEQ`` in FP16."""
    dummy = torch.zeros((1, MAX_SEQ, HIDDEN_SIZE), device=device, dtype=torch.float32)
    pos = torch.arange(MAX_SEQ, device=device, dtype=torch.long).unsqueeze(0)
    cos, sin = t3.tfmr.rotary_emb(dummy, pos)
    return cos[0].detach().half().contiguous(), sin[0].detach().half().contiguous()


def compute_rope_tables_from_config(t3_hp: Any, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
    """Precompute Llama3 rotary tables from T3 config without instantiating LlamaModel."""
    from chatterbox.models.t3.llama_configs import LLAMA_CONFIGS
    from transformers import LlamaConfig
    from transformers.models.llama.modeling_llama import LlamaRotaryEmbedding

    cfg = LlamaConfig(**LLAMA_CONFIGS[t3_hp.llama_config_name])
    rotary_emb = LlamaRotaryEmbedding(config=cfg).to(device)
    dummy = torch.zeros((1, MAX_SEQ, HIDDEN_SIZE), device=device, dtype=torch.float32)
    pos = torch.arange(MAX_SEQ, device=device, dtype=torch.long).unsqueeze(0)
    cos, sin = rotary_emb(dummy, pos)
    return cos[0].detach().half().contiguous(), sin[0].detach().half().contiguous()


class _TRTAlignmentAnalyzer:
    """Replicates Chatterbox AlignmentStreamAnalyzer heuristics from TRT engine attention slices."""

    def __init__(self, text_tokens_slice: tuple[int, int], eos_idx: int, max_steps: int = MAX_SEQ) -> None:
        self.text_tokens_slice = text_tokens_slice
        self.eos_idx = eos_idx
        i, j = text_tokens_slice
        s_len = max(1, j - i)
        self._alignment_buf = torch.zeros((max(16, int(max_steps)), s_len), dtype=torch.float32)
        self._t_len = 0
        self.curr_frame_pos = 0
        self.text_position = 0
        self.started = False
        self.started_at: int | None = None
        self.complete = False
        self.completed_at: int | None = None
        self.generated_tokens: list[int] = []

    @property
    def alignment(self) -> torch.Tensor:
        return self._alignment_buf[: self._t_len]

    def step(self, aligned_heads: torch.Tensor, logits: torch.Tensor, next_token: int | None) -> torch.Tensor:
        i, j = self.text_tokens_slice
        # Slice to text_tokens span on GPU before D2H transfer to avoid copying full MAX_SEQ rows.
        if self.curr_frame_pos == 0:
            a_chunk = aligned_heads[:, :, i:j].float().mean(dim=0).cpu()
        else:
            a_chunk = aligned_heads[:, i:j].float().mean(dim=0).unsqueeze(0).cpu()

        s_len = a_chunk.shape[1]
        # Cangjie5 encodes CJK characters into ~4-5 tokens each, so text_tokens often exceeds
        # generated speech frames; scale lookahead and per-step advance bounds accordingly.
        density = max(3.5, s_len / 24.0) if s_len > 15 else 2.5
        max_col = max(self.curr_frame_pos + 8, int((self.curr_frame_pos + 4) * density))
        if max_col < s_len:
            a_chunk[:, max_col:] = 0
        rows = int(a_chunk.shape[0])
        needed = self._t_len + rows
        if needed > int(self._alignment_buf.shape[0]):
            grow = torch.zeros((max(needed, int(self._alignment_buf.shape[0]) * 2), s_len), dtype=torch.float32)
            grow[: self._t_len].copy_(self._alignment_buf[: self._t_len])
            self._alignment_buf = grow
        self._alignment_buf[self._t_len : needed].copy_(a_chunk)
        self._t_len = needed

        a = self._alignment_buf[: self._t_len]
        t_len, s_len = a.shape
        cur_text_posn = int(a_chunk[-1].argmax().item())
        max_forward_jump = 14 if s_len > 15 else 7
        discontinuity = not (-4 < cur_text_posn - self.text_position < max_forward_jump)
        if not discontinuity:
            self.text_position = cur_text_posn

        false_start = (not self.started) and (a[-2:, -2:].max() > 0.1 or a[:, :4].max() < 0.5)
        self.started = not false_start
        if self.started and self.started_at is None:
            self.started_at = t_len

        self.complete = self.complete or self.text_position >= s_len - 3
        if self.complete and self.completed_at is None:
            self.completed_at = t_len

        tail_frames = max(0, t_len - (self.completed_at or t_len))
        long_tail = self.complete and (
            tail_frames >= 10
            or bool(a[self.completed_at :, -3:].sum(dim=0).max() >= 3.0)
            or bool(a[self.completed_at :, -3:].sum() >= 4.0)
        )
        alignment_repetition = (
            self.complete
            and s_len > 5
            and bool(a[self.completed_at :, :-5].max(dim=1).values.sum() > 5)
        )

        if next_token is not None:
            self.generated_tokens.append(int(next_token))
            if len(self.generated_tokens) > 8:
                self.generated_tokens = self.generated_tokens[-8:]

        g = self.generated_tokens
        exact_repeat = len(g) >= 3 and len(set(g[-2:])) == 1
        cycle_repeat = len(g) >= 6 and g[-6:-4] == g[-4:-2] == g[-2:]
        near_cycle_tail = (
            self.complete
            and len(g) >= 8
            and max(abs(a_tok - b_tok) for a_tok, b_tok in zip(g[-8:-4], g[-4:])) <= 8
        )
        token_repetition = exact_repeat or cycle_repeat or near_cycle_tail

        if (not self.complete) and cur_text_posn < s_len - 3 and s_len > 5:
            logits[..., self.eos_idx] = -(2**15)

        if long_tail or alignment_repetition or token_repetition:
            logits = -(2**15) * torch.ones_like(logits)
            logits[..., self.eos_idx] = 2**15

        self.curr_frame_pos += 1
        return logits


class TensorRTT3Runner:
    """Executes Chatterbox-Multilingual T3 prefill + decode loop using TensorRT 11.5 engines."""

    def __init__(
        self,
        prefill_engine_path: Path,
        decode_engine_path: Path,
        cos_table: torch.Tensor,
        sin_table: torch.Tensor,
        t3_module: Any,
        device: str = "cuda",
    ) -> None:
        self.device = torch.device(device)
        self.t3 = t3_module
        self.hp = t3_module.hp
        self.cos_table = cos_table.to(device=self.device, dtype=torch.float16).contiguous()
        self.sin_table = sin_table.to(device=self.device, dtype=torch.float16).contiguous()

        self._runtime: Any = _get_trt_runtime()
        self._prefill_engine: Any = self._runtime.deserialize_cuda_engine(prefill_engine_path.read_bytes())
        self._decode_engine: Any = self._runtime.deserialize_cuda_engine(decode_engine_path.read_bytes())
        if self._prefill_engine is None or self._decode_engine is None:
            raise RuntimeError("Failed to deserialize Chatterbox T3 TensorRT engine")
        self._prefill_ctx: Any = self._prefill_engine.create_execution_context()
        self._decode_ctx: Any = self._decode_engine.create_execution_context()
        if self._prefill_ctx is None or self._decode_ctx is None:
            raise RuntimeError("Failed to create Chatterbox T3 TensorRT execution context")
        self._stream: torch.cuda.Stream | None = torch.cuda.Stream(device=self.device)
        self._closed = False

        self.k_cache = torch.zeros((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, MAX_SEQ, HEAD_DIM), device=self.device, dtype=torch.float16)
        self.v_cache = torch.zeros((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, MAX_SEQ, HEAD_DIM), device=self.device, dtype=torch.float16)
        self.attn_mask = torch.full((1, 1, 1, MAX_SEQ), MASK_NEG_VAL, device=self.device, dtype=torch.float16)

        self._dec_hidden = torch.empty((BATCH_SIZE, HIDDEN_SIZE), device=self.device, dtype=torch.float16)
        self._dec_cos = torch.empty((1, 1, HEAD_DIM), device=self.device, dtype=torch.float16)
        self._dec_sin = torch.empty((1, 1, HEAD_DIM), device=self.device, dtype=torch.float16)
        self._dec_logits = torch.empty((BATCH_SIZE, SPEECH_VOCAB), device=self.device, dtype=torch.float16)
        self._dec_k_new = torch.empty((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, HEAD_DIM), device=self.device, dtype=torch.float16)
        self._dec_v_new = torch.empty((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, HEAD_DIM), device=self.device, dtype=torch.float16)
        self._dec_aligned = torch.empty((len(LLAMA_ALIGNED_HEADS), MAX_SEQ), device=self.device, dtype=torch.float16)

        for name, tensor in (
            ("hidden_states", self._dec_hidden),
            ("cos", self._dec_cos),
            ("sin", self._dec_sin),
            ("attn_mask", self.attn_mask),
            ("k_cache", self.k_cache),
            ("v_cache", self.v_cache),
            ("logits", self._dec_logits),
            ("k_new", self._dec_k_new),
            ("v_new", self._dec_v_new),
            ("aligned_attn", self._dec_aligned),
        ):
            self._decode_ctx.set_tensor_address(name, tensor.data_ptr())

        self._decode_graph: Any = None
        if _cuda_graph_enabled():
            self._capture_decode_graph()

    def _capture_decode_graph(self) -> None:
        """Capture the static-shape TensorRT decode step into a CUDA Graph when supported."""
        if self._stream is None or self._decode_ctx is None:
            return
        try:
            with torch.cuda.stream(self._stream):
                warm_ok = bool(self._decode_ctx.execute_async_v3(self._stream.cuda_stream))
            self._stream.synchronize()
            if not warm_ok:
                return
            graph = torch.cuda.CUDAGraph()
            cap_ok = False
            with torch.cuda.graph(graph, stream=self._stream):
                cap_ok = bool(self._decode_ctx.execute_async_v3(self._stream.cuda_stream))
            self._stream.synchronize()
            if cap_ok:
                self._decode_graph = graph
        except Exception:
            self._decode_graph = None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._decode_graph = None
        if self._stream is not None:
            self._stream.synchronize()
            self._stream = None
        self._prefill_ctx = None
        self._decode_ctx = None
        self._prefill_engine = None
        self._decode_engine = None
        self._runtime = None

    def run_prefill(self, inputs_embeds: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, int]:
        if self._closed or self._stream is None:
            raise RuntimeError("TensorRTT3Runner is closed")
        s_len = int(inputs_embeds.shape[1])
        if s_len < MIN_PREFILL_SEQ or s_len > MAX_PREFILL_SEQ:
            raise ValueError(f"Prefill seq len {s_len} outside [{MIN_PREFILL_SEQ}, {MAX_PREFILL_SEQ}]")
        embeds_fp16 = inputs_embeds.to(device=self.device, dtype=torch.float16).contiguous()
        cos_p = self.cos_table[:s_len].view(1, 1, s_len, HEAD_DIM).contiguous()
        sin_p = self.sin_table[:s_len].view(1, 1, s_len, HEAD_DIM).contiguous()
        causal_mask = torch.triu(
            torch.full((1, 1, s_len, s_len), MASK_NEG_VAL, device=self.device, dtype=torch.float16),
            diagonal=1,
        )

        logits_out = torch.empty((BATCH_SIZE, SPEECH_VOCAB), device=self.device, dtype=torch.float16)
        k_prefill = torch.empty((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, s_len, HEAD_DIM), device=self.device, dtype=torch.float16)
        v_prefill = torch.empty((NUM_LAYERS, BATCH_SIZE, NUM_HEADS, s_len, HEAD_DIM), device=self.device, dtype=torch.float16)
        aligned_tail = torch.empty((len(LLAMA_ALIGNED_HEADS), 2, s_len), device=self.device, dtype=torch.float16)

        self._prefill_ctx.set_input_shape("inputs_embeds", tuple(embeds_fp16.shape))
        self._prefill_ctx.set_input_shape("cos", tuple(cos_p.shape))
        self._prefill_ctx.set_input_shape("sin", tuple(sin_p.shape))
        self._prefill_ctx.set_input_shape("causal_mask", tuple(causal_mask.shape))

        for name, tensor in (
            ("inputs_embeds", embeds_fp16),
            ("cos", cos_p),
            ("sin", sin_p),
            ("causal_mask", causal_mask),
            ("logits", logits_out),
            ("k_prefill", k_prefill),
            ("v_prefill", v_prefill),
            ("aligned_attn_tail", aligned_tail),
        ):
            self._prefill_ctx.set_tensor_address(name, tensor.data_ptr())

        self._stream.wait_stream(torch.cuda.current_stream(self.device))
        if not self._prefill_ctx.execute_async_v3(self._stream.cuda_stream):
            raise RuntimeError("TRT T3 prefill execution failed")

        with torch.cuda.stream(self._stream):
            self.k_cache[:, :, :, :s_len, :].copy_(k_prefill)
            self.v_cache[:, :, :, :s_len, :].copy_(v_prefill)
            self.attn_mask.fill_(MASK_NEG_VAL)
            self.attn_mask[:, :, :, :s_len].zero_()

        self._stream.synchronize()
        return logits_out.float(), aligned_tail, s_len

    def run_decode_step(self, step_embed_2d: torch.Tensor, pos: int) -> tuple[torch.Tensor, torch.Tensor]:
        if self._closed or self._stream is None:
            raise RuntimeError("TensorRTT3Runner is closed")
        if pos >= MAX_SEQ:
            raise ValueError(f"Decode pos {pos} >= MAX_SEQ={MAX_SEQ}")
        self._stream.wait_stream(torch.cuda.current_stream(self.device))
        with torch.cuda.stream(self._stream):
            self._dec_hidden.copy_(step_embed_2d.to(device=self.device, dtype=torch.float16))
            self._dec_cos.copy_(self.cos_table[pos].view(1, 1, HEAD_DIM))
            self._dec_sin.copy_(self.sin_table[pos].view(1, 1, HEAD_DIM))
            if self._decode_graph is not None:
                self._decode_graph.replay()
            elif not self._decode_ctx.execute_async_v3(self._stream.cuda_stream):
                raise RuntimeError("TRT T3 decode execution failed")
            self.k_cache[:, :, :, pos, :].copy_(self._dec_k_new)
            self.v_cache[:, :, :, pos, :].copy_(self._dec_v_new)
            self.attn_mask[0, 0, 0, pos] = 0.0

        self._stream.synchronize()
        return self._dec_logits.float(), self._dec_aligned

    @torch.inference_mode()
    def inference_stream(
        self,
        *,
        t3_cond: Any,
        text_tokens: torch.Tensor,
        max_new_tokens: int,
        temperature: float = 0.8,
        cfg_weight: float = 0.5,
        repetition_penalty: float = 2.0,
        min_p: float = 0.05,
        top_p: float = 1.0,
        first_chunk_tokens: int = 28,
        chunk_tokens: int = 40,
        cancel_check: Callable[[], bool] | None = None,
    ) -> Iterator[tuple[torch.Tensor, bool, dict[str, Any]]]:
        """Stream accumulated T3 speech tokens in progressive chunks for overlapped vocoding."""
        text_tokens = torch.atleast_2d(text_tokens).to(dtype=torch.long, device=self.device)
        initial_speech_tokens = self.hp.start_speech_token * torch.ones_like(text_tokens[:, :1])
        embeds, len_cond = self.t3.prepare_input_embeds(
            t3_cond=t3_cond,
            text_tokens=text_tokens,
            speech_tokens=initial_speech_tokens,
            cfg_weight=cfg_weight,
        )

        bos_token = torch.tensor([[self.hp.start_speech_token]], dtype=torch.long, device=self.device)
        bos_embed = self.t3.speech_emb(bos_token) + self.t3.speech_pos_emb.get_fixed_embedding(0)
        bos_embed = torch.cat([bos_embed, bos_embed], dim=0)
        inputs_embeds = torch.cat([embeds, bos_embed], dim=1)

        analyzer = _TRTAlignmentAnalyzer(
            text_tokens_slice=(len_cond, len_cond + text_tokens.size(-1)),
            eos_idx=self.hp.stop_speech_token,
            max_steps=max_new_tokens + 2,
        )

        t0 = perf_counter()
        logits_step, aligned_tensor, pos = self.run_prefill(inputs_embeds)
        prefill_ms = (perf_counter() - t0) * 1000.0

        generated_buf = torch.empty((1, max_new_tokens + 1), dtype=torch.long, device=self.device)
        generated_buf[0, 0] = self.hp.start_speech_token
        seen_tokens = torch.zeros(SPEECH_VOCAB, dtype=torch.bool, device=self.device)
        if 0 <= int(self.hp.start_speech_token) < SPEECH_VOCAB:
            seen_tokens[int(self.hp.start_speech_token)] = True
        rep_penalty = float(repetition_penalty)
        min_p_val = float(min_p)
        top_p_val = float(top_p)
        temp_val = float(temperature)
        n_gen = 0
        last_tok = int(self.hp.start_speech_token)

        decode_start = perf_counter()
        hit_eos = False
        cancelled = False
        emitted_first = False
        last_emitted_len = 0

        def _pack_stats() -> dict[str, Any]:
            return {
                "prefill_ms": round(prefill_ms, 2),
                "decode_ms": round((perf_counter() - decode_start) * 1000.0, 2),
                "decode_steps": max(0, n_gen - 1),
                "hit_eos": hit_eos,
                "cancelled": cancelled,
            }

        for i in range(max_new_tokens):
            if cancel_check is not None and cancel_check():
                cancelled = True
                break

            cond = logits_step[0:1, :]
            uncond = logits_step[1:2, :]
            logits = cond + cfg_weight * (cond - uncond)

            logits = analyzer.step(aligned_tensor, logits, next_token=last_tok)
            if rep_penalty != 1.0:
                seen_scores = logits[0, seen_tokens]
                logits[0, seen_tokens] = torch.where(seen_scores < 0.0, seen_scores * rep_penalty, seen_scores / rep_penalty)
            if temp_val != 1.0:
                logits = logits / temp_val

            if 0.0 < min_p_val <= 1.0:
                probs_pre = torch.softmax(logits, dim=-1)
                scaled_min_p = min_p_val * probs_pre.max(dim=-1, keepdim=True).values
                logits = logits.masked_fill(probs_pre < scaled_min_p, float("-inf"))
            if 0.0 < top_p_val < 1.0:
                sorted_logits, sorted_indices = torch.sort(logits, descending=False)
                cumulative_probs = sorted_logits.softmax(dim=-1).cumsum(dim=-1)
                sorted_indices_to_remove = cumulative_probs <= (1.0 - top_p_val)
                sorted_indices_to_remove[..., -1:] = 0
                indices_to_remove = sorted_indices_to_remove.scatter(1, sorted_indices, sorted_indices_to_remove)
                logits = logits.masked_fill(indices_to_remove, float("-inf"))

            probs = torch.softmax(logits, dim=-1)
            next_token = torch.multinomial(probs, num_samples=1)
            next_tok_id = int(next_token.item())
            n_gen += 1
            generated_buf[0, n_gen] = next_tok_id
            last_tok = next_tok_id
            if 0 <= next_tok_id < SPEECH_VOCAB:
                seen_tokens[next_tok_id] = True

            is_eos = next_tok_id == self.hp.stop_speech_token
            if is_eos:
                hit_eos = True
            is_last = is_eos or (i + 1 >= max_new_tokens) or (pos >= MAX_SEQ)

            if is_last:
                yield generated_buf[:, 1 : 1 + n_gen].clone(), True, _pack_stats()
                return

            should_emit = (
                (not emitted_first and n_gen >= first_chunk_tokens)
                or (emitted_first and (n_gen - last_emitted_len) >= chunk_tokens)
            )
            if should_emit:
                emitted_first = True
                last_emitted_len = n_gen
                yield generated_buf[:, 1 : 1 + n_gen].clone(), False, _pack_stats()

            if cancel_check is not None and cancel_check():
                cancelled = True
                break

            next_embed = self.t3.speech_emb(next_token) + self.t3.speech_pos_emb.get_fixed_embedding(i + 1)
            next_embed_2d = torch.cat([next_embed, next_embed], dim=0).squeeze(1)
            logits_step, aligned_tensor = self.run_decode_step(next_embed_2d, pos)
            pos += 1

        if cancelled or n_gen == 0:
            empty_or_partial = (
                generated_buf[:, 1 : 1 + n_gen].clone()
                if n_gen > 0
                else torch.empty((1, 0), dtype=torch.long, device=self.device)
            )
            yield empty_or_partial, True, _pack_stats()

    @torch.inference_mode()
    def inference(
        self,
        *,
        t3_cond: Any,
        text_tokens: torch.Tensor,
        max_new_tokens: int,
        temperature: float = 0.8,
        cfg_weight: float = 0.5,
        repetition_penalty: float = 2.0,
        min_p: float = 0.05,
        top_p: float = 1.0,
    ) -> tuple[torch.Tensor, dict[str, Any]]:
        last_tokens = torch.empty((1, 0), dtype=torch.long, device=self.device)
        last_stats: dict[str, Any] = {"prefill_ms": 0.0, "decode_ms": 0.0, "decode_steps": 0, "hit_eos": False}
        for tokens, is_final, stats in self.inference_stream(
            t3_cond=t3_cond,
            text_tokens=text_tokens,
            max_new_tokens=max_new_tokens,
            temperature=temperature,
            cfg_weight=cfg_weight,
            repetition_penalty=repetition_penalty,
            min_p=min_p,
            top_p=top_p,
            first_chunk_tokens=max_new_tokens + 1,
            chunk_tokens=max_new_tokens + 1,
        ):
            last_tokens = tokens
            last_stats = stats
            if is_final:
                break
        return last_tokens, last_stats


class TensorRTS3GenEstimator(torch.nn.Module):
    """TensorRT FP16 estimator drop-in replacement for S3Gen ``ConditionalDecoder``."""

    def __init__(self, engine_path: Path, device: str = "cuda") -> None:
        super().__init__()
        self.device = torch.device(device)
        self.dtype = torch.float16
        self._runtime: Any = _get_trt_runtime()
        self._engine: Any = self._runtime.deserialize_cuda_engine(Path(engine_path).read_bytes())
        if self._engine is None:
            raise RuntimeError(f"Failed to deserialize S3Gen TensorRT engine: {engine_path}")
        self._ctx: Any = self._engine.create_execution_context()
        if self._ctx is None:
            raise RuntimeError("Failed to create S3Gen TensorRT execution context")
        self._stream: torch.cuda.Stream | None = torch.cuda.Stream(device=self.device)
        self._closed = False
        self._out_buf = torch.empty(
            (BATCH_SIZE, S3GEN_CHANNELS, 512),
            device=self.device,
            dtype=torch.float16,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._stream is not None:
            self._stream.synchronize()
            self._stream = None
        self._ctx = None
        self._engine = None
        self._runtime = None

    @torch.inference_mode()
    def forward(
        self,
        x: torch.Tensor,
        mask: torch.Tensor,
        mu: torch.Tensor,
        t: torch.Tensor,
        spks: torch.Tensor | None = None,
        cond: torch.Tensor | None = None,
        r: torch.Tensor | None = None,
    ) -> torch.Tensor:
        del r
        if self._closed or self._stream is None:
            raise RuntimeError("TensorRTS3GenEstimator is closed")
        batch_size = int(x.shape[0])
        t_len = int(x.shape[2])
        if batch_size != BATCH_SIZE:
            raise ValueError(f"Expected S3Gen CFG batch_size={BATCH_SIZE}, got {batch_size}")
        if t_len < S3GEN_MIN_T or t_len > S3GEN_MAX_T:
            raise ValueError(f"S3Gen time length T={t_len} outside [{S3GEN_MIN_T}, {S3GEN_MAX_T}]")

        x_in = x.to(device=self.device, dtype=torch.float16).contiguous()
        mask_in = mask.to(device=self.device, dtype=torch.float16).contiguous()
        mu_in = mu.to(device=self.device, dtype=torch.float16).contiguous()
        t_in = t.to(device=self.device, dtype=torch.float16).reshape(BATCH_SIZE).contiguous()
        spks_in = (
            spks.to(device=self.device, dtype=torch.float16).contiguous()
            if spks is not None
            else torch.zeros((BATCH_SIZE, S3GEN_CHANNELS), device=self.device, dtype=torch.float16)
        )
        cond_in = (
            cond.to(device=self.device, dtype=torch.float16).contiguous()
            if cond is not None
            else torch.zeros((BATCH_SIZE, S3GEN_CHANNELS, t_len), device=self.device, dtype=torch.float16)
        )

        total_elems = BATCH_SIZE * S3GEN_CHANNELS * t_len
        if total_elems > int(self._out_buf.numel()):
            self._out_buf = torch.empty(
                (BATCH_SIZE, S3GEN_CHANNELS, t_len),
                device=self.device,
                dtype=torch.float16,
            )
        out_view = self._out_buf.reshape(-1)[:total_elems].view(BATCH_SIZE, S3GEN_CHANNELS, t_len)

        self._ctx.set_input_shape("x", tuple(x_in.shape))
        self._ctx.set_input_shape("mask", tuple(mask_in.shape))
        self._ctx.set_input_shape("mu", tuple(mu_in.shape))
        self._ctx.set_input_shape("t", tuple(t_in.shape))
        self._ctx.set_input_shape("spks", tuple(spks_in.shape))
        self._ctx.set_input_shape("cond", tuple(cond_in.shape))

        for name, tensor in (
            ("x", x_in),
            ("mask", mask_in),
            ("mu", mu_in),
            ("t", t_in),
            ("spks", spks_in),
            ("cond", cond_in),
            ("dxdt", out_view),
        ):
            self._ctx.set_tensor_address(name, tensor.data_ptr())

        self._stream.wait_stream(torch.cuda.current_stream(self.device))
        if not self._ctx.execute_async_v3(self._stream.cuda_stream):
            raise RuntimeError("TRT S3Gen estimator execution failed")
        torch.cuda.current_stream(self.device).wait_stream(self._stream)
        return out_view

    def __call__(self, *args: Any, **kwargs: Any) -> torch.Tensor:
        return self.forward(*args, **kwargs)
