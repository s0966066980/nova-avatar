# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Export Chatterbox-Multilingual T3 to ONNX, build Jetson TensorRT FP16/Q4 engines, and benchmark.

Example:
  HF_HOME=.local/jetson/chatterbox .venv-neural-tts/bin/python \
    scripts/ops/build_chatterbox_tensorrt.py --all
"""
from __future__ import annotations

import argparse
import copy
import gc
import json
import math
import os
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
import onnx
from onnx import TensorProto, helper
import soundfile as sf
import torch
import torch.nn.functional as F

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.workers.chatterbox_trt import (  # noqa: E402
    BATCH_SIZE,
    HEAD_DIM,
    HIDDEN_SIZE,
    LLAMA_ALIGNED_HEADS,
    MASK_NEG_VAL,
    MAX_SEQ,
    NUM_HEADS,
    NUM_LAYERS,
    S3GEN_CHANNELS,
    S3GEN_MAX_T,
    S3GEN_MIN_T,
    SPEECH_VOCAB,
    TensorRTS3GenEstimator,
    TensorRTT3Runner,
    _TRTAlignmentAnalyzer,
    extract_rope_tables as _extract_rope_tables,
)

DEFAULT_HF_HOME = REPO_ROOT / ".local" / "jetson" / "chatterbox"
DEFAULT_TRT_DIR = REPO_ROOT / ".local" / "jetson" / "chatterbox-trt"
DEFAULT_BENCH_DIR = REPO_ROOT / ".scratch" / "chatterbox-trt-bench"
DEFAULT_TIMING_CACHE = DEFAULT_TRT_DIR / "timing.cache"
DEFAULT_T3_FILENAME = "t3_mtl23ls_v3.safetensors"

# Additional architecture / quantization constants for ONNX export
INTERMEDIATE_SIZE = 4096
RMS_NORM_EPS = 1e-5
ATTN_SCALE = 1.0 / (HEAD_DIM ** 0.5)  # 0.125
Q4_BLOCK_SIZE = 128


def find_chatterbox_snapshot(hf_home: Path = DEFAULT_HF_HOME, t3_filename: str = DEFAULT_T3_FILENAME) -> Path:
    """Locate the cached ResembleAI/chatterbox snapshot directory on disk."""
    snaps_root = hf_home / "hub" / "models--ResembleAI--chatterbox" / "snapshots"
    if not snaps_root.is_dir():
        raise FileNotFoundError(f"Chatterbox snapshots directory not found: {snaps_root}")
    for snap in sorted(snaps_root.iterdir()):
        if (snap / t3_filename).is_file():
            return snap
    raise FileNotFoundError(f"{t3_filename} not found under {snaps_root}")


def _load_t3_weights(snapshot_dir: Path, t3_filename: str = DEFAULT_T3_FILENAME) -> dict[str, torch.Tensor]:
    from safetensors.torch import load_file

    state = load_file(str(snapshot_dir / t3_filename), device="cpu")
    if "model" in state:
        state = state["model"][0]
    return state


def _make_fp16_tensor(name: str, arr: np.ndarray) -> onnx.TensorProto:
    fp16 = np.ascontiguousarray(arr, dtype=np.float16)
    return helper.make_tensor(name, TensorProto.FLOAT16, list(fp16.shape), fp16.tobytes(), raw=True)


def _quantize_int4_block128(weight_nk: torch.Tensor) -> tuple[bytes, np.ndarray, int, int]:
    """Quantize PyTorch [N, K] linear weight into transposed [K, N] symmetric INT4 (block_size=128)."""
    w_kn = weight_nk.detach().cpu().t().contiguous()
    k_dim, n_dim = int(w_kn.shape[0]), int(w_kn.shape[1])
    if k_dim % Q4_BLOCK_SIZE != 0:
        raise ValueError(f"K={k_dim} must be divisible by Q4_BLOCK_SIZE={Q4_BLOCK_SIZE}")
    n_blocks = k_dim // Q4_BLOCK_SIZE
    wb = w_kn.float().numpy().reshape(n_blocks, Q4_BLOCK_SIZE, n_dim)
    scales = np.maximum(np.max(np.abs(wb), axis=1) / 7.0, 1e-5).astype(np.float16)
    wq = np.clip(
        np.round(wb / scales[:, None, :].astype(np.float32)),
        -8,
        7,
    ).astype(np.int8).reshape(k_dim, n_dim)
    flat = (wq.reshape(-1) & 0x0F).astype(np.uint8)
    packed = (flat[0::2] | (flat[1::2] << 4)).tobytes()
    return packed, scales, k_dim, n_dim


class _OnnxGraphBuilder:
    """Helper to assemble opset-21 strongly-typed Llama graphs for TensorRT 11.5."""

    def __init__(self, weights: dict[str, torch.Tensor], quantize_q4: bool) -> None:
        self.weights = weights
        self.quantize_q4 = quantize_q4
        self.nodes: list[onnx.NodeProto] = []
        self.initializers: list[onnx.TensorProto] = []
        self._const_cache: dict[str, str] = {}
        self._counter = 0

    def _uniq(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def const_int64(self, key: str, values: list[int] | int) -> str:
        if key in self._const_cache:
            return self._const_cache[key]
        arr = np.array(values, dtype=np.int64)
        name = f"const_i64_{key}"
        self.initializers.append(
            helper.make_tensor(name, TensorProto.INT64, list(arr.shape), arr.tobytes(), raw=True)
        )
        self._const_cache[key] = name
        return name

    def const_fp16(self, key: str, val: float) -> str:
        if key in self._const_cache:
            return self._const_cache[key]
        arr = np.array([val], dtype=np.float16)
        name = f"const_f16_{key}"
        self.initializers.append(
            helper.make_tensor(name, TensorProto.FLOAT16, [1], arr.tobytes(), raw=True)
        )
        self._const_cache[key] = name
        return name

    def const_fp32(self, key: str, val: float) -> str:
        if key in self._const_cache:
            return self._const_cache[key]
        arr = np.array([val], dtype=np.float32)
        name = f"const_f32_{key}"
        self.initializers.append(
            helper.make_tensor(name, TensorProto.FLOAT, [1], arr.tobytes(), raw=True)
        )
        self._const_cache[key] = name
        return name

    def add_node(self, op: str, inputs: list[str], out_prefix: str, **attrs: Any) -> str:
        out = self._uniq(out_prefix)
        self.nodes.append(helper.make_node(op, inputs, [out], **attrs))
        return out

    def add_linear(self, x: str, weight_key: str, *, allow_q4: bool = True) -> str:
        w = self.weights[weight_key]
        safe_key = weight_key.replace(".", "_")
        if self.quantize_q4 and allow_q4:
            packed, scales, k_dim, n_dim = _quantize_int4_block128(w)
            wq_name = f"w_{safe_key}_q4"
            ws_name = f"w_{safe_key}_s"
            self.initializers.append(
                helper.make_tensor(wq_name, TensorProto.INT4, [k_dim, n_dim], packed, raw=True)
            )
            self.initializers.append(
                helper.make_tensor(ws_name, TensorProto.FLOAT16, list(scales.shape), scales.tobytes(), raw=True)
            )
            w_fp16 = self.add_node(
                "DequantizeLinear",
                [wq_name, ws_name],
                f"dq_{safe_key}",
                axis=0,
                block_size=Q4_BLOCK_SIZE,
            )
            return self.add_node("MatMul", [x, w_fp16], f"mm_{safe_key}")

        w_kn = w.detach().cpu().t().contiguous().half().numpy()
        w_name = f"w_{safe_key}_fp16"
        self.initializers.append(_make_fp16_tensor(w_name, w_kn))
        return self.add_node("MatMul", [x, w_name], f"mm_{safe_key}")

    def add_rms_norm(self, x: str, weight_key: str) -> str:
        safe_key = weight_key.replace(".", "_")
        w_np = self.weights[weight_key].detach().cpu().half().numpy()
        w_name = f"w_{safe_key}"
        self.initializers.append(_make_fp16_tensor(w_name, w_np))

        x32 = self.add_node("Cast", [x], "rms_x32", to=TensorProto.FLOAT)
        sq = self.add_node("Mul", [x32, x32], "rms_sq")
        axes_last = self.const_int64("neg1_1d", [-1])
        var = self.add_node("ReduceMean", [sq, axes_last], "rms_var", keepdims=1)
        eps = self.const_fp32("rms_eps", RMS_NORM_EPS)
        denom = self.add_node("Sqrt", [self.add_node("Add", [var, eps], "rms_ve")], "rms_den")
        norm32 = self.add_node("Div", [x32, denom], "rms_n32")
        norm16 = self.add_node("Cast", [norm32], "rms_n16", to=TensorProto.FLOAT16)
        return self.add_node("Mul", [norm16, w_name], f"rms_{safe_key}")

    def add_softmax_fp32(self, x: str, axis: int = -1, prefix: str = "sm") -> str:
        x32 = self.add_node("Cast", [x], f"{prefix}_f32", to=TensorProto.FLOAT)
        sm32 = self.add_node("Softmax", [x32], f"{prefix}_sm32", axis=axis)
        return self.add_node("Cast", [sm32], f"{prefix}_f16", to=TensorProto.FLOAT16)

    def add_rope(self, t: str, cos: str, sin: str, last_axis: int, prefix: str) -> str:
        del last_axis
        r_name = "const_rope_rot_64x64"
        if r_name not in self._const_cache:
            half = HEAD_DIM // 2
            rot_mat = np.zeros((HEAD_DIM, HEAD_DIM), dtype=np.float16)
            for idx in range(half):
                rot_mat[idx + half, idx] = -1.0
                rot_mat[idx, idx + half] = 1.0
            self.initializers.append(_make_fp16_tensor(r_name, rot_mat))
            self._const_cache[r_name] = r_name

        rot = self.add_node("MatMul", [t, r_name], f"{prefix}_rot")
        c_part = self.add_node("Mul", [t, cos], f"{prefix}_c")
        s_part = self.add_node("Mul", [rot, sin], f"{prefix}_s")
        return self.add_node("Add", [c_part, s_part], f"{prefix}_out")

    def add_silu_mul(self, gate: str, up: str, prefix: str) -> str:
        sig = self.add_node("Sigmoid", [gate], f"{prefix}_sig")
        silu = self.add_node("Mul", [gate, sig], f"{prefix}_silu")
        return self.add_node("Mul", [silu, up], f"{prefix}_act")


def build_prefill_onnx(weights: dict[str, torch.Tensor], out_path: Path, quantize_q4: bool) -> Path:
    """Export Chatterbox T3 Prefill ONNX (opset 21, FP16 I/O, dynamic seq_len S)."""
    gb = _OnnxGraphBuilder(weights, quantize_q4=quantize_q4)

    inputs_embeds = "inputs_embeds"
    cos = "cos"
    sin = "sin"
    causal_mask = "causal_mask"

    shape_in = gb.add_node("Shape", [inputs_embeds], "in_shape")
    idx_1_scalar = gb.const_int64("idx1_s", 1)
    seq_len_scalar = gb.add_node("Gather", [shape_in, idx_1_scalar], "seq_len_s", axis=0)
    seq_len_1d = gb.add_node("Unsqueeze", [seq_len_scalar, gb.const_int64("zero_1d", [0])], "seq_len_1d")

    b_const = gb.const_int64("batch_1d", [BATCH_SIZE])
    h_const = gb.const_int64("heads_1d", [NUM_HEADS])
    hd_const = gb.const_int64("hdim_1d", [HEAD_DIM])
    dim_const = gb.const_int64("dim_1d", [HIDDEN_SIZE])
    qkv_shape = gb.add_node("Concat", [b_const, seq_len_1d, h_const, hd_const], "qkv_shape", axis=0)
    ctx_shape = gb.add_node("Concat", [b_const, seq_len_1d, dim_const], "ctx_shape", axis=0)

    attn_scale = gb.const_fp16("attn_scale", ATTN_SCALE)
    s_minus_2 = gb.add_node("Sub", [seq_len_1d, gb.const_int64("two_1d", [2])], "s_m2")
    idx_0_scalar = gb.const_int64("idx0_s", 0)
    ax0_1d = gb.const_int64("zero_1d", [0])

    aligned_map: dict[int, list[tuple[int, str]]] = {}
    for l_idx, h_idx in LLAMA_ALIGNED_HEADS:
        aligned_map.setdefault(l_idx, []).append((h_idx, ""))
    aligned_tensors: dict[tuple[int, int], str] = {}

    h = inputs_embeds
    k_layers: list[str] = []
    v_layers: list[str] = []

    for l_idx in range(NUM_LAYERS):
        lp = f"tfmr.layers.{l_idx}"
        h_norm = gb.add_rms_norm(h, f"{lp}.input_layernorm.weight")

        q = gb.add_linear(h_norm, f"{lp}.self_attn.q_proj.weight")
        k = gb.add_linear(h_norm, f"{lp}.self_attn.k_proj.weight")
        v = gb.add_linear(h_norm, f"{lp}.self_attn.v_proj.weight")

        q = gb.add_node("Transpose", [gb.add_node("Reshape", [q, qkv_shape], f"l{l_idx}_qr")], f"l{l_idx}_qt", perm=[0, 2, 1, 3])
        k = gb.add_node("Transpose", [gb.add_node("Reshape", [k, qkv_shape], f"l{l_idx}_kr")], f"l{l_idx}_kt", perm=[0, 2, 1, 3])
        v = gb.add_node("Transpose", [gb.add_node("Reshape", [v, qkv_shape], f"l{l_idx}_vr")], f"l{l_idx}_vt", perm=[0, 2, 1, 3])

        q = gb.add_rope(q, cos, sin, last_axis=3, prefix=f"l{l_idx}_qrp")
        k = gb.add_rope(k, cos, sin, last_axis=3, prefix=f"l{l_idx}_krp")

        k_layers.append(gb.add_node("Unsqueeze", [k, ax0_1d], f"l{l_idx}_ku"))
        v_layers.append(gb.add_node("Unsqueeze", [v, ax0_1d], f"l{l_idx}_vu"))

        kt = gb.add_node("Transpose", [k], f"l{l_idx}_kT", perm=[0, 1, 3, 2])
        scores = gb.add_node("Mul", [gb.add_node("MatMul", [q, kt], f"l{l_idx}_qk"), attn_scale], f"l{l_idx}_qks")
        scores = gb.add_node("Add", [scores, causal_mask], f"l{l_idx}_msk")
        probs = gb.add_softmax_fp32(scores, axis=-1, prefix=f"l{l_idx}_sm")

        if l_idx in aligned_map:
            probs_b0 = gb.add_node("Gather", [probs, idx_0_scalar], f"l{l_idx}_pb0", axis=0)  # [16, S, S]
            for h_idx, _ in aligned_map[l_idx]:
                h_scalar = gb.const_int64(f"head_{h_idx}_s", h_idx)
                p_head = gb.add_node("Gather", [probs_b0, h_scalar], f"l{l_idx}_h{h_idx}", axis=0)  # [S, S]
                p_tail = gb.add_node("Slice", [p_head, s_minus_2, seq_len_1d, ax0_1d], f"l{l_idx}_h{h_idx}_tail")  # [2, S]
                aligned_tensors[(l_idx, h_idx)] = gb.add_node("Unsqueeze", [p_tail, ax0_1d], f"l{l_idx}_h{h_idx}_u")

        ctx = gb.add_node("MatMul", [probs, v], f"l{l_idx}_ctx")
        ctx = gb.add_node("Transpose", [ctx], f"l{l_idx}_ctxt", perm=[0, 2, 1, 3])
        ctx = gb.add_node("Reshape", [ctx, ctx_shape], f"l{l_idx}_ctxr")
        attn_out = gb.add_linear(ctx, f"{lp}.self_attn.o_proj.weight")
        h = gb.add_node("Add", [h, attn_out], f"l{l_idx}_res1")

        h_norm2 = gb.add_rms_norm(h, f"{lp}.post_attention_layernorm.weight")
        gate = gb.add_linear(h_norm2, f"{lp}.mlp.gate_proj.weight")
        up = gb.add_linear(h_norm2, f"{lp}.mlp.up_proj.weight")
        act = gb.add_silu_mul(gate, up, prefix=f"l{l_idx}_mlp")
        down = gb.add_linear(act, f"{lp}.mlp.down_proj.weight")
        h = gb.add_node("Add", [h, down], f"l{l_idx}_res2")

    h_final = gb.add_rms_norm(h, "tfmr.norm.weight")
    s_minus_1 = gb.add_node("Sub", [seq_len_scalar, gb.const_int64("one_s", 1)], "s_m1_s")
    h_last = gb.add_node("Gather", [h_final, s_minus_1], "h_last", axis=1)  # [2, 1024]
    logits = gb.add_linear(h_last, "speech_head.weight", allow_q4=False)
    logits = gb.add_node("Identity", [logits], "logits_id")
    # Rename final output nodes cleanly
    gb.nodes[-1].output[0] = "logits"

    k_prefill = helper.make_node("Concat", k_layers, ["k_prefill"], axis=0)
    v_prefill = helper.make_node("Concat", v_layers, ["v_prefill"], axis=0)
    aligned_list = [aligned_tensors[key] for key in LLAMA_ALIGNED_HEADS]
    aligned_tail = helper.make_node("Concat", aligned_list, ["aligned_attn_tail"], axis=0)
    gb.nodes.extend([k_prefill, v_prefill, aligned_tail])

    graph_inputs = [
        helper.make_tensor_value_info("inputs_embeds", TensorProto.FLOAT16, [BATCH_SIZE, "S", HIDDEN_SIZE]),
        helper.make_tensor_value_info("cos", TensorProto.FLOAT16, [1, 1, "S", HEAD_DIM]),
        helper.make_tensor_value_info("sin", TensorProto.FLOAT16, [1, 1, "S", HEAD_DIM]),
        helper.make_tensor_value_info("causal_mask", TensorProto.FLOAT16, [1, 1, "S", "S"]),
    ]
    graph_outputs = [
        helper.make_tensor_value_info("logits", TensorProto.FLOAT16, [BATCH_SIZE, SPEECH_VOCAB]),
        helper.make_tensor_value_info("k_prefill", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, "S", HEAD_DIM]),
        helper.make_tensor_value_info("v_prefill", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, "S", HEAD_DIM]),
        helper.make_tensor_value_info("aligned_attn_tail", TensorProto.FLOAT16, [len(LLAMA_ALIGNED_HEADS), 2, "S"]),
    ]

    model = helper.make_model(
        helper.make_graph(gb.nodes, "chatterbox_t3_prefill", graph_inputs, graph_outputs, gb.initializers),
        opset_imports=[helper.make_opsetid("", 21)],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data_name = f"{out_path.stem}.data"
    data_path = out_path.parent / data_name
    data_path.unlink(missing_ok=True)
    out_path.unlink(missing_ok=True)
    onnx.save_model(
        model,
        str(out_path),
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location=data_name,
        size_threshold=1024,
    )
    return out_path


def build_decode_onnx(weights: dict[str, torch.Tensor], out_path: Path, quantize_q4: bool) -> Path:
    """Export Chatterbox T3 Decode ONNX (opset 21, 100% static 2D linears for W4A16 fusion)."""
    gb = _OnnxGraphBuilder(weights, quantize_q4=quantize_q4)

    hidden_states = "hidden_states"  # [2, 1024]
    cos = "cos"                      # [1, 1, 64]
    sin = "sin"                      # [1, 1, 64]
    attn_mask = "attn_mask"          # [1, 1, 1, MAX_SEQ]
    k_cache = "k_cache"              # [30, 2, 16, MAX_SEQ, 64]
    v_cache = "v_cache"              # [30, 2, 16, MAX_SEQ, 64]

    shape_3d = gb.const_int64("d3_2_16_64", [BATCH_SIZE, NUM_HEADS, HEAD_DIM])
    shape_2d = gb.const_int64("d2_2_1024", [BATCH_SIZE, HIDDEN_SIZE])
    ax0_1d = gb.const_int64("ax0_1d", [0])
    ax2_1d = gb.const_int64("ax2_1d", [2])
    ax_last_1d = gb.const_int64("neg1_1d", [-1])
    ax3_1d = gb.const_int64("ax3_1d", [3])
    s_0 = gb.const_int64("s0_1d", [0])
    s_maxseq = gb.const_int64("smaxseq_1d", [MAX_SEQ])
    s_maxseq_p1 = gb.const_int64("smaxseq_p1_1d", [MAX_SEQ + 1])
    attn_scale = gb.const_fp16("attn_scale", ATTN_SCALE)
    idx_0_scalar = gb.const_int64("idx0_s", 0)

    aligned_map: dict[int, list[int]] = {}
    for l_idx, h_idx in LLAMA_ALIGNED_HEADS:
        aligned_map.setdefault(l_idx, []).append(h_idx)
    aligned_tensors: dict[tuple[int, int], str] = {}

    h = hidden_states
    k_new_layers: list[str] = []
    v_new_layers: list[str] = []

    for l_idx in range(NUM_LAYERS):
        lp = f"tfmr.layers.{l_idx}"
        h_norm = gb.add_rms_norm(h, f"{lp}.input_layernorm.weight")

        q = gb.add_linear(h_norm, f"{lp}.self_attn.q_proj.weight")  # [2, 1024]
        k = gb.add_linear(h_norm, f"{lp}.self_attn.k_proj.weight")  # [2, 1024]
        v = gb.add_linear(h_norm, f"{lp}.self_attn.v_proj.weight")  # [2, 1024]

        q3 = gb.add_node("Reshape", [q, shape_3d], f"l{l_idx}_q3")  # [2, 16, 64]
        k3 = gb.add_node("Reshape", [k, shape_3d], f"l{l_idx}_k3")  # [2, 16, 64]
        v3 = gb.add_node("Reshape", [v, shape_3d], f"l{l_idx}_v3")  # [2, 16, 64]

        q_rot = gb.add_rope(q3, cos, sin, last_axis=2, prefix=f"l{l_idx}_qrp")  # [2, 16, 64]
        k_rot = gb.add_rope(k3, cos, sin, last_axis=2, prefix=f"l{l_idx}_krp")  # [2, 16, 64]

        k_new_layers.append(gb.add_node("Unsqueeze", [k_rot, ax0_1d], f"l{l_idx}_knu"))
        v_new_layers.append(gb.add_node("Unsqueeze", [v3, ax0_1d], f"l{l_idx}_vnu"))

        l_scalar = gb.const_int64(f"layer_{l_idx}_s", l_idx)
        k_past = gb.add_node("Gather", [k_cache, l_scalar], f"l{l_idx}_kp", axis=0)  # [2, 16, 512, 64]
        v_past = gb.add_node("Gather", [v_cache, l_scalar], f"l{l_idx}_vp", axis=0)  # [2, 16, 512, 64]

        q_u = gb.add_node("Unsqueeze", [q_rot, ax2_1d], f"l{l_idx}_qu")  # [2, 16, 1, 64]
        k_past_t = gb.add_node("Transpose", [k_past], f"l{l_idx}_kpt", perm=[0, 1, 3, 2])  # [2, 16, 64, 512]
        scores_past = gb.add_node("Mul", [gb.add_node("MatMul", [q_u, k_past_t], f"l{l_idx}_qkp"), attn_scale], f"l{l_idx}_sp0")
        scores_past = gb.add_node("Add", [scores_past, attn_mask], f"l{l_idx}_sp")  # [2, 16, 1, 512]

        qk_self = gb.add_node("Mul", [q_rot, k_rot], f"l{l_idx}_qks")  # [2, 16, 64]
        dot_self = gb.add_node("ReduceSum", [qk_self, ax_last_1d], f"l{l_idx}_ds", keepdims=1)  # [2, 16, 1]
        scores_self = gb.add_node("Unsqueeze", [gb.add_node("Mul", [dot_self, attn_scale], f"l{l_idx}_ss0"), ax2_1d], f"l{l_idx}_ss")  # [2, 16, 1, 1]

        scores_all = gb.add_node("Concat", [scores_past, scores_self], f"l{l_idx}_sa", axis=-1)  # [2, 16, 1, 513]
        probs_all = gb.add_softmax_fp32(scores_all, axis=-1, prefix=f"l{l_idx}_sm")  # [2, 16, 1, 513]

        probs_past = gb.add_node("Slice", [probs_all, s_0, s_maxseq, ax3_1d], f"l{l_idx}_pp")  # [2, 16, 1, 512]
        probs_self = gb.add_node("Slice", [probs_all, s_maxseq, s_maxseq_p1, ax3_1d], f"l{l_idx}_ps")  # [2, 16, 1, 1]

        if l_idx in aligned_map:
            pb0 = gb.add_node("Gather", [probs_past, idx_0_scalar], f"l{l_idx}_pb0", axis=0)  # [16, 1, 512]
            for h_idx in aligned_map[l_idx]:
                h_scalar = gb.const_int64(f"head_{h_idx}_s", h_idx)
                ph = gb.add_node("Gather", [pb0, h_scalar], f"l{l_idx}_h{h_idx}", axis=0)  # [1, 512]
                aligned_tensors[(l_idx, h_idx)] = ph

        ctx_past = gb.add_node("Squeeze", [gb.add_node("MatMul", [probs_past, v_past], f"l{l_idx}_cp0"), ax2_1d], f"l{l_idx}_cp")  # [2, 16, 64]
        ps_sq = gb.add_node("Squeeze", [probs_self, ax2_1d], f"l{l_idx}_psq")  # [2, 16, 1]
        ctx_self = gb.add_node("Mul", [ps_sq, v3], f"l{l_idx}_cs")  # [2, 16, 64]
        ctx3 = gb.add_node("Add", [ctx_past, ctx_self], f"l{l_idx}_ctx3")
        ctx2 = gb.add_node("Reshape", [ctx3, shape_2d], f"l{l_idx}_ctx2")  # [2, 1024]

        attn_out = gb.add_linear(ctx2, f"{lp}.self_attn.o_proj.weight")  # [2, 1024]
        h = gb.add_node("Add", [h, attn_out], f"l{l_idx}_res1")

        h_norm2 = gb.add_rms_norm(h, f"{lp}.post_attention_layernorm.weight")
        gate = gb.add_linear(h_norm2, f"{lp}.mlp.gate_proj.weight")
        up = gb.add_linear(h_norm2, f"{lp}.mlp.up_proj.weight")
        act = gb.add_silu_mul(gate, up, prefix=f"l{l_idx}_mlp")
        down = gb.add_linear(act, f"{lp}.mlp.down_proj.weight")
        h = gb.add_node("Add", [h, down], f"l{l_idx}_res2")

    h_final = gb.add_rms_norm(h, "tfmr.norm.weight")
    logits = gb.add_linear(h_final, "speech_head.weight", allow_q4=False)
    gb.nodes.append(helper.make_node("Identity", [logits], ["logits"]))
    gb.nodes.append(helper.make_node("Concat", k_new_layers, ["k_new"], axis=0))
    gb.nodes.append(helper.make_node("Concat", v_new_layers, ["v_new"], axis=0))
    gb.nodes.append(helper.make_node("Concat", [aligned_tensors[k] for k in LLAMA_ALIGNED_HEADS], ["aligned_attn"], axis=0))

    graph_inputs = [
        helper.make_tensor_value_info("hidden_states", TensorProto.FLOAT16, [BATCH_SIZE, HIDDEN_SIZE]),
        helper.make_tensor_value_info("cos", TensorProto.FLOAT16, [1, 1, HEAD_DIM]),
        helper.make_tensor_value_info("sin", TensorProto.FLOAT16, [1, 1, HEAD_DIM]),
        helper.make_tensor_value_info("attn_mask", TensorProto.FLOAT16, [1, 1, 1, MAX_SEQ]),
        helper.make_tensor_value_info("k_cache", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, MAX_SEQ, HEAD_DIM]),
        helper.make_tensor_value_info("v_cache", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, MAX_SEQ, HEAD_DIM]),
    ]
    graph_outputs = [
        helper.make_tensor_value_info("logits", TensorProto.FLOAT16, [BATCH_SIZE, SPEECH_VOCAB]),
        helper.make_tensor_value_info("k_new", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, HEAD_DIM]),
        helper.make_tensor_value_info("v_new", TensorProto.FLOAT16, [NUM_LAYERS, BATCH_SIZE, NUM_HEADS, HEAD_DIM]),
        helper.make_tensor_value_info("aligned_attn", TensorProto.FLOAT16, [len(LLAMA_ALIGNED_HEADS), MAX_SEQ]),
    ]

    model = helper.make_model(
        helper.make_graph(gb.nodes, "chatterbox_t3_decode", graph_inputs, graph_outputs, gb.initializers),
        opset_imports=[helper.make_opsetid("", 21)],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data_name = f"{out_path.stem}.data"
    data_path = out_path.parent / data_name
    data_path.unlink(missing_ok=True)
    out_path.unlink(missing_ok=True)
    onnx.save_model(
        model,
        str(out_path),
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location=data_name,
        size_threshold=1024,
    )
    return out_path


def inspect_engine(engine_path: Path) -> dict[str, Any]:
    """Inspect a TensorRT engine and count W4A16 fused vs unfused GEMM/kgen layers."""
    import tensorrt as trt

    logger = trt.Logger(trt.Logger.WARNING)
    runtime = trt.Runtime(logger)
    engine = runtime.deserialize_cuda_engine(engine_path.read_bytes())
    info = engine.create_engine_inspector().get_engine_information(trt.LayerInformationFormat.ONELINE)
    lines = [l.strip() for l in info.splitlines() if "LayerType:" in l]
    w4a16_fused = sum(1 for l in lines if "ReplCastMulCastFc" in l)
    other_fusion = sum(1 for l in lines if "LayerType: fusion" in l and "ReplCastMulCastFc" not in l)
    gemm_layers = sum(1 for l in lines if "LayerType: gemm" in l)
    kgen_layers = sum(1 for l in lines if "LayerType: kgen" in l)
    io = [
        f"{engine.get_tensor_name(i)}:{tuple(engine.get_tensor_shape(engine.get_tensor_name(i)))}:{engine.get_tensor_dtype(engine.get_tensor_name(i)).name}"
        for i in range(engine.num_io_tensors)
    ]
    del engine, runtime
    return {
        "size_mb": round(engine_path.stat().st_size / 1024**2, 2),
        "total_layers": len(lines),
        "w4a16_fusion_layers": w4a16_fused,
        "other_fusion_layers": other_fusion,
        "gemm_layers": gemm_layers,
        "kgen_layers": kgen_layers,
        "io": io,
    }


def build_trt_engine(
    onnx_path: Path,
    engine_path: Path,
    *,
    label: str,
    is_prefill: bool,
    timing_cache_path: Path = DEFAULT_TIMING_CACHE,
) -> dict[str, Any]:
    """Build a strongly-typed TensorRT 11.5 engine from ONNX."""
    import tensorrt as trt

    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    network = builder.create_network(1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED))
    parser = trt.OnnxParser(network, logger)
    if not parser.parse_from_file(str(onnx_path)):
        errors = "\n".join(str(parser.get_error(i)) for i in range(parser.num_errors))
        raise RuntimeError(f"ONNX parse failed for {onnx_path}:\n{errors}")

    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 4 * 1024**3)
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED

    timing_cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_bytes = timing_cache_path.read_bytes() if timing_cache_path.is_file() else b""
    timing_cache = config.create_timing_cache(cache_bytes)
    config.set_timing_cache(timing_cache, ignore_mismatch=False)

    if is_prefill:
        profile = builder.create_optimization_profile()
        profile.set_shape("inputs_embeds", (BATCH_SIZE, 16, HIDDEN_SIZE), (BATCH_SIZE, 80, HIDDEN_SIZE), (BATCH_SIZE, 256, HIDDEN_SIZE))
        profile.set_shape("cos", (1, 1, 16, HEAD_DIM), (1, 1, 80, HEAD_DIM), (1, 1, 256, HEAD_DIM))
        profile.set_shape("sin", (1, 1, 16, HEAD_DIM), (1, 1, 80, HEAD_DIM), (1, 1, 256, HEAD_DIM))
        profile.set_shape("causal_mask", (1, 1, 16, 16), (1, 1, 80, 80), (1, 1, 256, 256))
        config.add_optimization_profile(profile)

    print(f"[TensorRT] Building {label} engine from {onnx_path.name} -> {engine_path.name} ...", flush=True)
    t0 = perf_counter()
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError(f"TensorRT failed to build {label}")
    elapsed = perf_counter() - t0
    engine_path.parent.mkdir(parents=True, exist_ok=True)
    engine_path.write_bytes(bytes(serialized))
    timing_cache_path.write_bytes(bytes(config.get_timing_cache().serialize()))
    del serialized, config, parser, network, builder
    gc.collect()

    summary = inspect_engine(engine_path)
    summary["build_s"] = round(elapsed, 2)
    print(
        f"[TensorRT] Built {engine_path.name}: {summary['size_mb']:.1f} MB in {elapsed:.1f}s | "
        f"layers={summary['total_layers']} (w4a16_fusion={summary['w4a16_fusion_layers']}, "
        f"gemm={summary['gemm_layers']}, kgen={summary['kgen_layers']})",
        flush=True,
    )
    return summary


def _prepare_prompt_inputs(model: Any, text: str, lang_id: str) -> tuple[torch.Tensor, torch.Tensor, int]:
    from chatterbox.mtl_tts import punc_norm

    norm_text = punc_norm(text)
    text_tokens = model.tokenizer.text_to_tokens(norm_text, language_id=lang_id).to(model.device)
    text_tokens = torch.cat([text_tokens, text_tokens], dim=0)
    text_tokens = F.pad(text_tokens, (1, 0), value=model.t3.hp.start_text_token)
    text_tokens = F.pad(text_tokens, (0, 1), value=model.t3.hp.stop_text_token)

    init_speech = model.t3.hp.start_speech_token * torch.ones_like(text_tokens[:, :1])
    embeds, len_cond = model.t3.prepare_input_embeds(
        t3_cond=model.conds.t3,
        text_tokens=text_tokens,
        speech_tokens=init_speech,
        cfg_weight=0.5,
    )
    bos_token = torch.tensor([[model.t3.hp.start_speech_token]], dtype=torch.long, device=model.device)
    bos_embed = model.t3.speech_emb(bos_token) + model.t3.speech_pos_emb.get_fixed_embedding(0)
    bos_embed = torch.cat([bos_embed, bos_embed], dim=0)
    return text_tokens, torch.cat([embeds, bos_embed], dim=1), len_cond


def verify_parity(trt_dir: Path = DEFAULT_TRT_DIR, hf_home: Path = DEFAULT_HF_HOME) -> dict[str, Any]:
    """Verify numerical parity of prefill + 5 decode steps: PyTorch FP32 vs TRT FP16 vs TRT Q4."""
    os.environ["HF_HOME"] = str(hf_home)
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    snap = find_chatterbox_snapshot(hf_home)
    model = ChatterboxMultilingualTTS.from_local(snap, "cuda")
    cos_tab, sin_tab = _extract_rope_tables(model.t3, torch.device("cuda"))
    _, inputs_embeds, _ = _prepare_prompt_inputs(model, "請問今天有什麼我可以幫忙的嗎？", "zh")

    # Collect PyTorch FP32 reference prefill + 5 forced decode steps
    pt_logits: list[torch.Tensor] = []
    forced_embeds: list[torch.Tensor] = []
    with torch.inference_mode():
        out = model.t3.tfmr(inputs_embeds=inputs_embeds, past_key_values=None, use_cache=True, return_dict=True)
        past = out.past_key_values
        l0 = model.t3.speech_head(out.last_hidden_state[:, -1, :]).detach().cpu().float()
        pt_logits.append(l0)
        next_tok = l0[0:1].argmax(dim=-1, keepdim=True).to(model.device)

        for step in range(5):
            emb = model.t3.speech_emb(next_tok) + model.t3.speech_pos_emb.get_fixed_embedding(step + 1)
            emb2 = torch.cat([emb, emb], dim=0)
            forced_embeds.append(emb2.detach().clone())
            out = model.t3.tfmr(inputs_embeds=emb2, past_key_values=past, use_cache=True, return_dict=True)
            past = out.past_key_values
            ls = model.t3.speech_head(out.last_hidden_state[:, -1, :]).detach().cpu().float()
            pt_logits.append(ls)
            next_tok = ls[0:1].argmax(dim=-1, keepdim=True).to(model.device)

    results: dict[str, Any] = {}
    for prec in ("fp16", "q4"):
        runner = TensorRTT3Runner(
            trt_dir / f"t3_prefill_{prec}.engine",
            trt_dir / f"t3_decode_{prec}.engine",
            cos_tab,
            sin_tab,
            model.t3,
        )
        t_logits, _, pos = runner.run_prefill(inputs_embeds)
        step_metrics: list[dict[str, Any]] = []
        all_logits = [t_logits.cpu()]
        for step in range(5):
            ls, _ = runner.run_decode_step(forced_embeds[step].squeeze(1), pos)
            all_logits.append(ls.cpu())
            pos += 1
        runner.close()

        for idx, (ref, got) in enumerate(zip(pt_logits, all_logits)):
            cos_c = float(F.cosine_similarity(ref[0:1], got[0:1], dim=-1).item())
            cos_u = float(F.cosine_similarity(ref[1:2], got[1:2], dim=-1).item())
            mae = float((ref - got).abs().mean().item())
            top1_match = bool(int(ref[0].argmax().item()) == int(got[0].argmax().item()))
            step_metrics.append(
                {
                    "step": "prefill" if idx == 0 else f"decode_{idx}",
                    "cos_cond": round(cos_c, 6),
                    "cos_uncond": round(cos_u, 6),
                    "mae": round(mae, 5),
                    "top1_match": top1_match,
                }
            )
        results[prec] = step_metrics
        print(f"[Parity {prec.upper()}] " + " | ".join(
            f"{m['step']}: cos={m['cos_cond']:.5f}, mae={m['mae']:.4f}, top1={m['top1_match']}"
            for m in step_metrics
        ), flush=True)

    del model
    gc.collect()
    torch.cuda.empty_cache()
    return results


def _estimate_max_tokens(text: str) -> int:
    import re

    cjk = len(re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf]", text))
    latin = len(re.findall(r"[A-Za-z0-9']+", text))
    return max(55, min(360, cjk * 7 + latin * 10 + 25))


def run_benchmark(
    trt_dir: Path = DEFAULT_TRT_DIR,
    bench_dir: Path = DEFAULT_BENCH_DIR,
    hf_home: Path = DEFAULT_HF_HOME,
) -> dict[str, Any]:
    """Benchmark PyTorch FP32 vs TRT FP16 vs TRT Q4 end-to-end on Jetson Orin."""
    os.environ["HF_HOME"] = str(hf_home)
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS, drop_invalid_tokens, punc_norm

    bench_dir.mkdir(parents=True, exist_ok=True)
    snap = find_chatterbox_snapshot(hf_home)

    cases = [
        ("zh_short", "請問今天有什麼我可以幫忙的嗎？", "zh"),
        ("zh_med", "歡迎來到系統展示，目前語音合成已經完成加速測試。", "zh"),
        ("en_short", "Hello, how can I help you today with your project?", "en"),
    ]

    model = ChatterboxMultilingualTTS.from_local(snap, "cuda")
    cos_tab, sin_tab = _extract_rope_tables(model.t3, torch.device("cuda"))
    sr = int(model.sr)

    def _run_pt_case(text: str, lang: str, max_tok: int, seed: int) -> dict[str, Any]:
        torch.manual_seed(seed)
        text_tokens, _, _ = _prepare_prompt_inputs(model, text, lang)
        torch.cuda.synchronize()
        t0 = perf_counter()
        with torch.inference_mode():
            speech_tokens = model.t3.inference(
                t3_cond=model.conds.t3,
                text_tokens=text_tokens,
                max_new_tokens=max_tok,
                temperature=0.8,
                cfg_weight=0.5,
                repetition_penalty=2.0,
                min_p=0.05,
                top_p=1.0,
            )
            torch.cuda.synchronize()
            t1 = perf_counter()
            clean_toks = drop_invalid_tokens(speech_tokens[0]).to(model.device)
            t_flow0 = perf_counter()
            mels = model.s3gen.flow_inference(speech_tokens=clean_toks, ref_dict=model.conds.gen, finalize=True)
            torch.cuda.synchronize()
            t_flow1 = perf_counter()
            wav, _ = model.s3gen.hift_inference(mels.to(dtype=model.s3gen.dtype), None)
            wav[:, : len(model.s3gen.trim_fade)] *= model.s3gen.trim_fade
            torch.cuda.synchronize()
            t2 = perf_counter()
        wav_np = wav.squeeze(0).detach().cpu().numpy()
        m = _pack_metrics(wav_np, sr, int(clean_toks.numel()), t1 - t0, t2 - t1, flow_s=t_flow1 - t_flow0, hift_s=t2 - t_flow1)
        m["wav_np"] = wav_np
        return m

    def _run_trt_case(runner: TensorRTT3Runner, text: str, lang: str, max_tok: int, seed: int) -> dict[str, Any]:
        torch.manual_seed(seed)
        norm_text = punc_norm(text)
        text_tokens = model.tokenizer.text_to_tokens(norm_text, language_id=lang).to(model.device)
        text_tokens = torch.cat([text_tokens, text_tokens], dim=0)
        text_tokens = F.pad(text_tokens, (1, 0), value=model.t3.hp.start_text_token)
        text_tokens = F.pad(text_tokens, (0, 1), value=model.t3.hp.stop_text_token)
        torch.cuda.synchronize()
        t0 = perf_counter()
        with torch.inference_mode():
            speech_tokens, t3_stats = runner.inference(
                t3_cond=model.conds.t3,
                text_tokens=text_tokens,
                max_new_tokens=max_tok,
                temperature=0.8,
                cfg_weight=0.5,
                repetition_penalty=2.0,
                min_p=0.05,
                top_p=1.0,
            )
            torch.cuda.synchronize()
            t1 = perf_counter()
            clean_toks = drop_invalid_tokens(speech_tokens[0]).to(model.device)
            t_flow0 = perf_counter()
            mels = model.s3gen.flow_inference(speech_tokens=clean_toks, ref_dict=model.conds.gen, finalize=True)
            torch.cuda.synchronize()
            t_flow1 = perf_counter()
            wav, _ = model.s3gen.hift_inference(mels.to(dtype=model.s3gen.dtype), None)
            wav[:, : len(model.s3gen.trim_fade)] *= model.s3gen.trim_fade
            torch.cuda.synchronize()
            t2 = perf_counter()
        wav_np = wav.squeeze(0).detach().cpu().numpy()
        m = _pack_metrics(
            wav_np,
            sr,
            int(clean_toks.numel()),
            t1 - t0,
            t2 - t1,
            flow_s=t_flow1 - t_flow0,
            hift_s=t2 - t_flow1,
            prefill_ms=t3_stats["prefill_ms"],
            decode_ms=t3_stats["decode_ms"],
            hit_eos=t3_stats["hit_eos"],
        )
        m["wav_np"] = wav_np
        return m

    def _pack_metrics(
        wav_np: np.ndarray,
        sample_rate: int,
        n_tok: int,
        t3_s: float,
        s3gen_s: float,
        *,
        flow_s: float,
        hift_s: float,
        prefill_ms: float | None = None,
        decode_ms: float | None = None,
        hit_eos: bool | None = None,
    ) -> dict[str, Any]:
        tot_s = t3_s + s3gen_s
        dur_s = len(wav_np) / float(sample_rate)
        rms = float(np.sqrt(np.mean(np.square(wav_np)))) if wav_np.size else 0.0
        has_nan = bool(np.isnan(wav_np).any() or np.isinf(wav_np).any())
        return {
            "tokens": n_tok,
            "t3_s": round(t3_s, 3),
            "tok_per_s": round(n_tok / max(t3_s, 1e-6), 2),
            "prefill_ms": prefill_ms,
            "decode_ms": decode_ms,
            "s3gen_s": round(s3gen_s, 3),
            "flow_s": round(flow_s, 3),
            "hift_s": round(hift_s, 3),
            "total_s": round(tot_s, 3),
            "dur_s": round(dur_s, 3),
            "rtf": round(tot_s / max(dur_s, 1e-6), 3),
            "rms": round(rms, 4),
            "nan": has_nan,
            "hit_eos": hit_eos,
        }

    all_results: dict[str, Any] = {"modes": {}}

    # 1. PyTorch FP32 baseline
    torch.cuda.reset_peak_memory_stats()
    _ = _run_pt_case(cases[0][1], cases[0][2], 55, 1000)
    pt_cases: dict[str, Any] = {}
    for cid, text, lang in cases:
        max_tok = _estimate_max_tokens(text)
        runs = []
        for r in range(3):
            res = _run_pt_case(text, lang, max_tok, 2026 + r)
            wav_np = res.pop("wav_np")
            if r == 0:
                sf.write(str(bench_dir / f"{cid}_fp32.wav"), wav_np, sr)
            runs.append(res)
        pt_cases[cid] = _aggregate_runs(runs)
    all_results["modes"]["pytorch_fp32"] = {
        "torch_vram_alloc_mb": round(torch.cuda.memory_allocated() / 1024**2, 1),
        "torch_vram_peak_mb": round(torch.cuda.max_memory_allocated() / 1024**2, 1),
        "cases": pt_cases,
    }

    # Offload PyTorch T3 Llama backbone, speech_head, and patched_model before loading TRT engines
    if hasattr(model.t3, "patched_model"):
        del model.t3.patched_model
    del model.t3.tfmr
    del model.t3.speech_head
    gc.collect()
    torch.cuda.empty_cache()

    for prec in ("fp16", "q4"):
        free_before_b, _ = torch.cuda.mem_get_info()
        torch.cuda.reset_peak_memory_stats()
        runner = TensorRTT3Runner(
            trt_dir / f"t3_prefill_{prec}.engine",
            trt_dir / f"t3_decode_{prec}.engine",
            cos_tab,
            sin_tab,
            model.t3,
        )
        free_after_load_b, _ = torch.cuda.mem_get_info()
        # Warmup
        _ = _run_trt_case(runner, cases[0][1], cases[0][2], 55, 1000)
        mode_cases: dict[str, Any] = {}
        for cid, text, lang in cases:
            max_tok = _estimate_max_tokens(text)
            runs = []
            for r in range(3):
                res = _run_trt_case(runner, text, lang, max_tok, 2026 + r)
                wav_np = res.pop("wav_np")
                if r == 0:
                    sf.write(str(bench_dir / f"{cid}_{prec}.wav"), wav_np, sr)
                runs.append(res)
            mode_cases[cid] = _aggregate_runs(runs)

        all_results["modes"][f"trt_{prec}"] = {
            "torch_vram_alloc_mb": round(torch.cuda.memory_allocated() / 1024**2, 1),
            "torch_vram_peak_mb": round(torch.cuda.max_memory_allocated() / 1024**2, 1),
            "cuda_driver_delta_mb": round((free_before_b - free_after_load_b) / 1024**2, 1),
            "cases": mode_cases,
        }
        runner.close()
        del runner
        gc.collect()
        torch.cuda.empty_cache()

    (bench_dir / "results.json").write_text(json.dumps(all_results, indent=2, ensure_ascii=False), encoding="utf-8")
    _print_summary_table(all_results)
    return all_results


def _aggregate_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    keys_avg = ("tokens", "t3_s", "tok_per_s", "s3gen_s", "flow_s", "hift_s", "total_s", "dur_s", "rtf", "rms")
    agg = {k: round(float(np.mean([r[k] for r in runs])), 3) for k in keys_avg}
    if runs[0].get("prefill_ms") is not None:
        agg["prefill_ms"] = round(float(np.mean([r["prefill_ms"] for r in runs])), 2)
        agg["decode_ms"] = round(float(np.mean([r["decode_ms"] for r in runs])), 2)
        agg["hit_eos_rate"] = round(sum(1 for r in runs if r["hit_eos"]) / len(runs), 2)
    agg["any_nan"] = any(r["nan"] for r in runs)
    agg["runs"] = runs
    return agg


class _OnnxSafeS3GenAttnProcessor:
    """ONNX opset-17 clean self-attention processor with FP32 softmax."""

    def __call__(
        self,
        attn: Any,
        hidden_states: torch.Tensor,
        encoder_hidden_states: torch.Tensor | None = None,
        attention_mask: torch.Tensor | None = None,
        temb: torch.Tensor | None = None,
        *args: Any,
        **kwargs: Any,
    ) -> torch.Tensor:
        del temb, args, kwargs
        residual = hidden_states
        bsz, seq_len, _ = hidden_states.shape
        q = attn.to_q(hidden_states)
        kv_src = hidden_states if encoder_hidden_states is None else encoder_hidden_states
        k = attn.to_k(kv_src)
        v = attn.to_v(kv_src)
        head_dim = k.shape[-1] // attn.heads
        q = q.view(bsz, seq_len, attn.heads, head_dim).transpose(1, 2)
        k = k.view(bsz, -1, attn.heads, head_dim).transpose(1, 2)
        v = v.view(bsz, -1, attn.heads, head_dim).transpose(1, 2)
        scores = torch.matmul(q, k.transpose(-1, -2)) * attn.scale
        if attention_mask is not None:
            scores = scores + attention_mask.unsqueeze(1)
        probs = torch.softmax(scores.float(), dim=-1).to(q.dtype)
        out = torch.matmul(probs, v).transpose(1, 2).reshape(bsz, seq_len, attn.heads * head_dim)
        out = attn.to_out[0](out)
        if attn.residual_connection:
            out = out + residual
        return out / attn.rescale_output_factor


class _S3GenEstimatorExportWrapper(torch.nn.Module):
    """Pure-PyTorch wrapper around ``ConditionalDecoder`` for clean dynamic-T FP16 ONNX export."""

    def __init__(self, estimator: torch.nn.Module) -> None:
        super().__init__()
        self.est = copy.deepcopy(estimator).half().eval()
        assert len(self.est.down_blocks) == 1 and len(self.est.up_blocks) == 1, (
            "Expected single-scale ConditionalDecoder without 2x downsampling"
        )
        assert not bool(getattr(self.est, "meanflow", False)), "Expected meanflow=False estimator"
        half_dim = int(self.est.time_embeddings.dim) // 2
        emb = math.log(10000.0) / (half_dim - 1)
        self.register_buffer("time_inv_freq", torch.exp(torch.arange(half_dim, dtype=torch.float32) * -emb))
        self.register_buffer("mask_neg_val", torch.tensor(MASK_NEG_VAL, dtype=torch.float16))
        proc = _OnnxSafeS3GenAttnProcessor()
        for _, transformer_blocks, _ in self.est.down_blocks:
            for block in transformer_blocks:
                block.attn1.set_processor(proc)
        for _, transformer_blocks in self.est.mid_blocks:
            for block in transformer_blocks:
                block.attn1.set_processor(proc)
        for _, transformer_blocks, _ in self.est.up_blocks:
            for block in transformer_blocks:
                block.attn1.set_processor(proc)

    def _time_embed(self, t: torch.Tensor) -> torch.Tensor:
        emb = 1000.0 * t.float().unsqueeze(1) * self.time_inv_freq.unsqueeze(0)
        return self.est.time_mlp(torch.cat((emb.sin(), emb.cos()), dim=-1).half())

    def _run_transformer_blocks(
        self,
        x: torch.Tensor,
        blocks: torch.nn.ModuleList,
        attn_bias: torch.Tensor,
        t_emb: torch.Tensor,
    ) -> torch.Tensor:
        x = x.transpose(1, 2).contiguous()
        for block in blocks:
            x = block(hidden_states=x, attention_mask=attn_bias, timestep=t_emb)
        return x.transpose(1, 2).contiguous()

    def forward(
        self,
        x: torch.Tensor,
        mask: torch.Tensor,
        mu: torch.Tensor,
        t: torch.Tensor,
        spks: torch.Tensor,
        cond: torch.Tensor,
    ) -> torch.Tensor:
        t_emb = self._time_embed(t)
        spks_exp = spks.unsqueeze(-1).expand(-1, -1, x.shape[-1])
        h = torch.cat((x, mu, spks_exp, cond), dim=1)
        attn_bias = (1.0 - mask.float()).half() * self.mask_neg_val

        hiddens: list[torch.Tensor] = []
        for resnet, transformer_blocks, downsample in self.est.down_blocks:
            h = resnet(h, mask, t_emb)
            h = self._run_transformer_blocks(h, transformer_blocks, attn_bias, t_emb)
            hiddens.append(h)
            h = downsample(h * mask)

        for resnet, transformer_blocks in self.est.mid_blocks:
            h = resnet(h, mask, t_emb)
            h = self._run_transformer_blocks(h, transformer_blocks, attn_bias, t_emb)

        for resnet, transformer_blocks, upsample in self.est.up_blocks:
            skip = hiddens.pop()
            h = torch.cat((h, skip), dim=1)
            h = resnet(h, mask, t_emb)
            h = self._run_transformer_blocks(h, transformer_blocks, attn_bias, t_emb)
            h = upsample(h * mask)

        h = self.est.final_block(h, mask)
        return self.est.final_proj(h * mask) * mask


def build_s3gen_onnx(snapshot_dir: Path, out_path: Path) -> Path:
    """Export S3Gen ConditionalDecoder to dynamic-T ONNX (opset 17)."""
    from safetensors.torch import load_file
    from chatterbox.models.s3gen import S3Gen

    s3gen_pt = snapshot_dir / "s3gen.pt"
    s3gen_st = snapshot_dir / "s3gen.safetensors"
    s3gen = S3Gen(meanflow=False)
    if s3gen_st.is_file():
        s3gen.load_state_dict(load_file(str(s3gen_st), device="cpu"), strict=True)
    else:
        s3gen.load_state_dict(torch.load(str(s3gen_pt), map_location="cpu", weights_only=True), strict=True)

    wrapper = _S3GenEstimatorExportWrapper(s3gen.flow.decoder.estimator).to("cuda").eval()
    del s3gen
    gc.collect()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    data_name = f"{out_path.stem}.data"
    (out_path.parent / data_name).unlink(missing_ok=True)
    out_path.unlink(missing_ok=True)

    t_len = 64
    dummy_x = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float16)
    dummy_mask = torch.ones(BATCH_SIZE, 1, t_len, device="cuda", dtype=torch.float16)
    dummy_mu = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float16)
    dummy_t = torch.tensor([0.5, 0.5], device="cuda", dtype=torch.float16)
    dummy_spks = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, device="cuda", dtype=torch.float16)
    dummy_cond = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float16)

    with torch.no_grad():
        torch.onnx.export(
            wrapper,
            (dummy_x, dummy_mask, dummy_mu, dummy_t, dummy_spks, dummy_cond),
            str(out_path),
            opset_version=17,
            dynamo=False,
            do_constant_folding=True,
            input_names=["x", "mask", "mu", "t", "spks", "cond"],
            output_names=["dxdt"],
            dynamic_axes={
                "x": {2: "t_len"},
                "mask": {2: "t_len"},
                "mu": {2: "t_len"},
                "cond": {2: "t_len"},
                "dxdt": {2: "t_len"},
            },
        )
    del wrapper, dummy_x, dummy_mask, dummy_mu, dummy_t, dummy_spks, dummy_cond
    gc.collect()
    torch.cuda.empty_cache()
    # Re-save with single external data file so TRT parses cleanly
    model_onnx = onnx.load(str(out_path), load_external_data=True)
    out_path.unlink(missing_ok=True)
    (out_path.parent / data_name).unlink(missing_ok=True)
    onnx.save_model(
        model_onnx,
        str(out_path),
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location=data_name,
        size_threshold=1024,
    )
    print(f"[ONNX] Exported S3Gen estimator -> {out_path}", flush=True)
    return out_path


def build_s3gen_trt_engine(
    onnx_path: Path,
    engine_path: Path,
    *,
    timing_cache_path: Path = DEFAULT_TIMING_CACHE,
) -> dict[str, Any]:
    """Build TensorRT FP16 engine for S3Gen ConditionalDecoder with native FP16 I/O."""
    import tensorrt as trt

    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    network = builder.create_network(1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED))
    parser = trt.OnnxParser(network, logger)
    if not parser.parse_from_file(str(onnx_path)):
        errors = "\n".join(str(parser.get_error(i)) for i in range(parser.num_errors))
        raise RuntimeError(f"ONNX parse failed for {onnx_path}:\n{errors}")

    config = builder.create_builder_config()
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 4 * 1024**3)
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED

    timing_cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_bytes = timing_cache_path.read_bytes() if timing_cache_path.is_file() else b""
    timing_cache = config.create_timing_cache(cache_bytes)
    config.set_timing_cache(timing_cache, ignore_mismatch=False)

    profile = builder.create_optimization_profile()
    for name in ("x", "mu", "cond"):
        profile.set_shape(name, (BATCH_SIZE, S3GEN_CHANNELS, S3GEN_MIN_T), (BATCH_SIZE, S3GEN_CHANNELS, 420), (BATCH_SIZE, S3GEN_CHANNELS, S3GEN_MAX_T))
    profile.set_shape("mask", (BATCH_SIZE, 1, S3GEN_MIN_T), (BATCH_SIZE, 1, 420), (BATCH_SIZE, 1, S3GEN_MAX_T))
    profile.set_shape("t", (BATCH_SIZE,), (BATCH_SIZE,), (BATCH_SIZE,))
    profile.set_shape("spks", (BATCH_SIZE, S3GEN_CHANNELS), (BATCH_SIZE, S3GEN_CHANNELS), (BATCH_SIZE, S3GEN_CHANNELS))
    config.add_optimization_profile(profile)

    print(f"[TensorRT] Building S3Gen Flow FP16 engine from {onnx_path.name} -> {engine_path.name} ...", flush=True)
    t0 = perf_counter()
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError("TensorRT failed to build S3Gen Flow FP16 engine")
    elapsed = perf_counter() - t0
    engine_path.parent.mkdir(parents=True, exist_ok=True)
    engine_path.write_bytes(bytes(serialized))
    timing_cache_path.write_bytes(bytes(config.get_timing_cache().serialize()))
    del serialized, config, parser, network, builder
    gc.collect()

    summary = inspect_engine(engine_path)
    summary["build_s"] = round(elapsed, 2)
    print(
        f"[TensorRT] Built {engine_path.name}: {summary['size_mb']:.1f} MB in {elapsed:.1f}s | "
        f"layers={summary['total_layers']} (gemm={summary['gemm_layers']}, kgen={summary['kgen_layers']})",
        flush=True,
    )
    return summary


def verify_s3gen_parity_and_speed(
    trt_dir: Path = DEFAULT_TRT_DIR,
    hf_home: Path = DEFAULT_HF_HOME,
) -> dict[str, Any]:
    """Verify numerical parity and 10-step/6-step flow speed of S3Gen TRT FP16 vs PyTorch FP32."""
    os.environ["HF_HOME"] = str(hf_home)
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    snap = find_chatterbox_snapshot(hf_home)
    model = ChatterboxMultilingualTTS.from_local(snap, "cuda")
    pt_est = model.s3gen.flow.decoder.estimator
    trt_est = TensorRTS3GenEstimator(trt_dir / "s3gen_flow_fp16.engine", device="cuda")

    step_metrics: list[dict[str, Any]] = []
    torch.manual_seed(2026)
    for t_len in (364, 480, 640):
        x = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float32)
        mask = torch.ones(BATCH_SIZE, 1, t_len, device="cuda", dtype=torch.float32)
        mu = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float32)
        t = torch.tensor([0.35, 0.35], device="cuda", dtype=torch.float32)
        spks = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, device="cuda", dtype=torch.float32)
        cond = torch.randn(BATCH_SIZE, S3GEN_CHANNELS, t_len, device="cuda", dtype=torch.float32)

        with torch.inference_mode():
            ref = pt_est(x, mask, mu, t, spks=spks, cond=cond).float()
            got = trt_est(x, mask, mu, t, spks=spks, cond=cond).float()
        torch.cuda.synchronize()
        cos = float(F.cosine_similarity(ref.reshape(1, -1), got.reshape(1, -1), dim=-1).item())
        mae = float((ref - got).abs().mean().item())
        has_nan = bool(torch.isnan(got).any() or torch.isinf(got).any())
        step_metrics.append({"T": t_len, "cos": round(cos, 6), "mae": round(mae, 5), "nan": has_nan})

    # Benchmark full flow_inference (70 tokens -> ~454 frames incl prompt)
    speech_tokens = torch.randint(0, 6000, (1, 70), device="cuda", dtype=torch.long)
    noise = torch.randn(1, S3GEN_CHANNELS, 140, device="cuda", dtype=torch.float32)

    def _bench_flow(n_steps: int) -> float:
        with torch.inference_mode():
            _ = model.s3gen.forward(
                speech_tokens,
                ref_wav=None,
                ref_sr=None,
                ref_dict=model.conds.gen,
                finalize=True,
                skip_vocoder=True,
                n_cfm_timesteps=n_steps,
                noised_mels=noise,
            )
        torch.cuda.synchronize()
        t0 = perf_counter()
        for _ in range(3):
            with torch.inference_mode():
                _ = model.s3gen.forward(
                    speech_tokens,
                    ref_wav=None,
                    ref_sr=None,
                    ref_dict=model.conds.gen,
                    finalize=True,
                    skip_vocoder=True,
                    n_cfm_timesteps=n_steps,
                    noised_mels=noise,
                )
        torch.cuda.synchronize()
        return round((perf_counter() - t0) / 3.0 * 1000.0, 1)

    pt_flow_10_ms = _bench_flow(10)
    pt_flow_6_ms = _bench_flow(6)
    model.s3gen.flow.decoder.estimator = trt_est
    trt_flow_10_ms = _bench_flow(10)
    trt_flow_8_ms = _bench_flow(8)
    trt_flow_6_ms = _bench_flow(6)

    trt_est.close()
    del model
    gc.collect()
    torch.cuda.empty_cache()

    report = {
        "estimator_parity": step_metrics,
        "flow_10_pt_ms": pt_flow_10_ms,
        "flow_6_pt_ms": pt_flow_6_ms,
        "flow_10_trt_ms": trt_flow_10_ms,
        "flow_8_trt_ms": trt_flow_8_ms,
        "flow_6_trt_ms": trt_flow_6_ms,
    }
    print("[S3Gen Parity] " + " | ".join(f"T={m['T']}: cos={m['cos']:.5f}, mae={m['mae']:.4f}, nan={m['nan']}" for m in step_metrics), flush=True)
    print(f"[S3Gen Flow Speed] PyTorch 10-step={pt_flow_10_ms}ms / 6-step={pt_flow_6_ms}ms | TRT FP16 10-step={trt_flow_10_ms}ms / 8-step={trt_flow_8_ms}ms / 6-step={trt_flow_6_ms}ms", flush=True)
    return report


def _print_summary_table(results: dict[str, Any]) -> None:
    print("\n=== CHATTERBOX-MULTILINGUAL T3: PYTORCH FP32 vs TENSORRT FP16 vs Q4 ===")
    hdr = f"{'Mode':14s} | {'Case':8s} | {'Tok':>5s} | {'T3(s)':>6s} | {'tok/s':>6s} | {'S3Gen':>6s} | {'Tot(s)':>6s} | {'Dur(s)':>6s} | {'RTF':>5s} | {'NaN'}"
    print(hdr)
    print("-" * len(hdr))
    for mode, mdata in results["modes"].items():
        for cid, c in mdata["cases"].items():
            print(
                f"{mode:14s} | {cid:8s} | {c['tokens']:5.1f} | {c['t3_s']:6.3f} | {c['tok_per_s']:6.1f} | "
                f"{c['s3gen_s']:6.3f} | {c['total_s']:6.3f} | {c['dur_s']:6.3f} | {c['rtf']:5.2f} | {c['any_nan']}"
            )
    print("\nVRAM Summary:")
    for mode, mdata in results["modes"].items():
        print(f"  {mode:14s}: torch_alloc={mdata['torch_vram_alloc_mb']} MB, torch_peak={mdata['torch_vram_peak_mb']} MB, trt_cuda_delta={mdata.get('cuda_driver_delta_mb', 'N/A')} MB")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and benchmark Chatterbox T3 TensorRT FP16 & Q4 engines")
    parser.add_argument("--hf-home", type=Path, default=DEFAULT_HF_HOME)
    parser.add_argument("--trt-dir", type=Path, default=DEFAULT_TRT_DIR)
    parser.add_argument("--bench-dir", type=Path, default=DEFAULT_BENCH_DIR)
    parser.add_argument("--t3-file", default=DEFAULT_T3_FILENAME)
    parser.add_argument("--build-fp16", action="store_true")
    parser.add_argument("--build-q4", action="store_true")
    parser.add_argument("--s3gen", action="store_true", help="Build and verify S3Gen Flow TRT FP16 engine")
    parser.add_argument("--verify-s3gen", action="store_true", help="Verify parity and speed of existing S3Gen TRT engine")
    parser.add_argument("--verify-parity", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    if args.all:
        args.build_fp16 = args.build_q4 = args.s3gen = args.verify_parity = args.benchmark = True

    build_report: dict[str, Any] = {}
    if args.build_fp16 or args.build_q4:
        snap = find_chatterbox_snapshot(args.hf_home, args.t3_file)
        weights = _load_t3_weights(snap, args.t3_file)
        for prec, is_q4 in (("fp16", False), ("q4", True)):
            if (prec == "fp16" and not args.build_fp16) or (prec == "q4" and not args.build_q4):
                continue
            onnx_dir = args.trt_dir / f"onnx_{prec}"
            prefill_onnx = build_prefill_onnx(weights, onnx_dir / f"t3_prefill_{prec}.onnx", quantize_q4=is_q4)
            decode_onnx = build_decode_onnx(weights, onnx_dir / f"t3_decode_{prec}.onnx", quantize_q4=is_q4)
            build_report[f"prefill_{prec}"] = build_trt_engine(
                prefill_onnx, args.trt_dir / f"t3_prefill_{prec}.engine", label=f"Prefill {prec.upper()}", is_prefill=True
            )
            build_report[f"decode_{prec}"] = build_trt_engine(
                decode_onnx, args.trt_dir / f"t3_decode_{prec}.engine", label=f"Decode {prec.upper()}", is_prefill=False
            )
        del weights
        gc.collect()
        args.trt_dir.mkdir(parents=True, exist_ok=True)
        (args.trt_dir / "build_report.json").write_text(json.dumps(build_report, indent=2), encoding="utf-8")

    if args.s3gen:
        snap = find_chatterbox_snapshot(args.hf_home)
        s3gen_onnx = build_s3gen_onnx(snap, args.trt_dir / "onnx_s3gen" / "s3gen_flow_fp16.onnx")
        s3gen_build = build_s3gen_trt_engine(s3gen_onnx, args.trt_dir / "s3gen_flow_fp16.engine")
        args.verify_s3gen = True
    else:
        s3gen_build = None

    if args.verify_s3gen:
        s3gen_parity = verify_s3gen_parity_and_speed(args.trt_dir, args.hf_home)
        args.bench_dir.mkdir(parents=True, exist_ok=True)
        payload = {"build": s3gen_build, **s3gen_parity} if s3gen_build is not None else s3gen_parity
        (args.bench_dir / "s3gen_parity.json").write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )

    if args.verify_parity:
        parity = verify_parity(args.trt_dir, args.hf_home)
        args.bench_dir.mkdir(parents=True, exist_ok=True)
        (args.bench_dir / "parity.json").write_text(json.dumps(parity, indent=2), encoding="utf-8")

    if args.benchmark:
        run_benchmark(args.trt_dir, args.bench_dir, args.hf_home)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
