"""Portable GTR gated linear attention, with optional FLA CUDA acceleration.

Projection layout follows GTR revision 782e737efe2e6437ac537fbdcee089673d3376c1
(MIT). Modified by HongXian0903, 2026 to add vectorized pure-PyTorch chunked GLA.
See NOTICE.
"""

import torch
from torch import nn
from torch.nn import functional as F


def _recurrent_gla(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, g: torch.Tensor
) -> torch.Tensor:
    dtype = q.dtype
    q, k, v, g = q.float(), k.float(), v.float(), g.float()
    state = q.new_zeros(q.shape[0], q.shape[2], q.shape[3], v.shape[3])
    outputs = torch.jit.annotate(list[torch.Tensor], [])
    scale = q.shape[-1] ** -0.5
    for index in range(q.shape[1]):
        state = state * g[:, index].exp().unsqueeze(-1)
        state = state + k[:, index].unsqueeze(-1) * v[:, index].unsqueeze(-2)
        outputs.append(((q[:, index] * scale).unsqueeze(-1) * state).sum(-2))
    return torch.stack(outputs, dim=1).to(dtype)


def chunked_gla(
    q: torch.Tensor,
    k: torch.Tensor,
    v: torch.Tensor,
    g: torch.Tensor,
    chunk_size: int = 64,
) -> torch.Tensor:
    """Vectorized pure-PyTorch chunked gated linear attention on [B, T, H, D]."""
    dtype = q.dtype
    q, k, v, g = q.float(), k.float(), v.float(), g.float()
    b, t, h, k_dim = q.shape
    v_dim = v.shape[-1]
    scale = k_dim**-0.5

    pad = (chunk_size - t % chunk_size) % chunk_size
    if pad:
        q = F.pad(q, (0, 0, 0, 0, 0, pad))
        k = F.pad(k, (0, 0, 0, 0, 0, pad))
        v = F.pad(v, (0, 0, 0, 0, 0, pad))
        g = F.pad(g, (0, 0, 0, 0, 0, pad))

    num_chunks = q.shape[1] // chunk_size
    q = q.view(b, num_chunks, chunk_size, h, k_dim).permute(0, 3, 1, 2, 4) * scale
    k = k.view(b, num_chunks, chunk_size, h, k_dim).permute(0, 3, 1, 2, 4)
    v = v.view(b, num_chunks, chunk_size, h, v_dim).permute(0, 3, 1, 2, 4)
    g = g.view(b, num_chunks, chunk_size, h, k_dim).permute(0, 3, 1, 2, 4)

    g_cum = g.cumsum(dim=3)
    tril_mask = torch.tril(
        torch.ones(chunk_size, chunk_size, device=q.device, dtype=torch.bool)
    )
    diff = (g_cum.unsqueeze(4) - g_cum.unsqueeze(3)).masked_fill(
        ~tril_mask.view(1, 1, 1, chunk_size, chunk_size, 1),
        -1e9,
    )
    attn = (q.unsqueeze(4) * k.unsqueeze(3) * diff.exp()).sum(dim=-1)
    o_intra = torch.matmul(attn, v)

    g_last = g_cum[:, :, :, -1:, :]
    k_scaled = k * (g_last - g_cum).exp()
    chunk_kv = torch.matmul(k_scaled.transpose(-1, -2), v)
    q_scaled = q * g_cum.exp()
    decay_end = g_last.squeeze(3).exp()

    state = q.new_zeros(b, h, k_dim, v_dim)
    inter_chunks: list[torch.Tensor] = []
    for idx in range(num_chunks):
        inter_chunks.append(torch.matmul(q_scaled[:, :, idx], state))
        state = state * decay_end[:, :, idx].unsqueeze(-1) + chunk_kv[:, :, idx]
    o_inter = torch.stack(inter_chunks, dim=2)

    out = (o_intra + o_inter).permute(0, 2, 3, 1, 4).reshape(
        b, num_chunks * chunk_size, h, v_dim
    )
    if pad:
        out = out[:, :t]
    return out.to(dtype)


_scripted_recurrent_gla = None


def recurrent_gla(
    q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, g: torch.Tensor
) -> torch.Tensor:
    """Inclusive key-gated recurrence on tensors shaped [B, T, H, D].

    Uses vectorized ``chunked_gla`` for sequences >= 64 tokens to avoid Python
    per-token loops on CUDA/CPU, falling back to scripted ``_recurrent_gla``
    for short sequences.
    """
    if q.shape[1] >= 64:
        return chunked_gla(q, k, v, g, chunk_size=64)
    global _scripted_recurrent_gla
    if _scripted_recurrent_gla is None:
        _scripted_recurrent_gla = torch.jit.script(_recurrent_gla)
    return _scripted_recurrent_gla(q, k, v, g)


class RMSNormGated(nn.Module):
    """FP32 RMS normalization and SiLU output gate, with upstream weight keys."""

    def __init__(self, width, eps=1e-5):
        super().__init__()
        self.weight = nn.Parameter(torch.ones(width))
        self.eps = eps

    def forward(self, x, gate):
        normalized = x.float() * torch.rsqrt(
            x.float().square().mean(-1, keepdim=True) + self.eps
        )
        return (normalized * self.weight.float() * F.silu(gate.float())).to(x.dtype)


class GatedLinearAttention(nn.Module):
    """The attention configuration used by all four published GTR detectors."""

    def __init__(
        self,
        hidden_size,
        num_heads,
        expand_k=0.5,
        expand_v=1.0,
        gate_logit_normalizer=16,
        gate_low_rank_dim=16,
        norm_eps=1e-5,
        use_short_conv=False,
        qk_norm=False,
        use_output_gate=True,
        gate_fn="swish",
        **kwargs,
    ):
        super().__init__()
        if use_short_conv or qk_norm or not use_output_gate or gate_fn != "swish":
            raise ValueError(
                "GTR supports the published gated attention configuration only"
            )
        self.num_heads = num_heads
        self.key_dim = int(hidden_size * expand_k)
        self.value_dim = int(hidden_size * expand_v)
        self.gate_logit_normalizer = gate_logit_normalizer
        self.q_proj = nn.Linear(hidden_size, self.key_dim, bias=False)
        self.k_proj = nn.Linear(hidden_size, self.key_dim, bias=False)
        self.v_proj = nn.Linear(hidden_size, self.value_dim, bias=False)
        self.g_proj = nn.Linear(hidden_size, self.value_dim, bias=False)
        self.gk_proj = nn.Sequential(
            nn.Linear(hidden_size, gate_low_rank_dim, bias=False),
            nn.Linear(gate_low_rank_dim, self.key_dim),
        )
        self.o_proj = nn.Linear(self.value_dim, hidden_size, bias=False)
        self.g_norm_swish_gate = RMSNormGated(self.value_dim // num_heads, norm_eps)

    def forward(self, x):
        shape = (*x.shape[:-1], self.num_heads, -1)
        q, k, v = (
            projection(x).reshape(shape)
            for projection in (self.q_proj, self.k_proj, self.v_proj)
        )
        logits = self.gk_proj(x).reshape(shape)
        if torch.onnx.is_in_onnx_export():
            # The legacy exporter lowers logsigmoid to log(sigmoid(x)),
            # which becomes -inf for the large negative gates in real weights.
            g = logits.clamp(max=0) - torch.log1p(torch.exp(-logits.abs()))
        else:
            g = F.logsigmoid(logits)
        g = g / self.gate_logit_normalizer
        if (
            x.is_cuda
            and not torch.onnx.is_in_onnx_export()
            and not torch.jit.is_tracing()
        ):
            try:
                from fla.ops.gla import chunk_gla
            except ImportError:
                output = recurrent_gla(q, k, v, g)
            else:
                output, _ = chunk_gla(q=q, k=k, v=v, g=g, output_final_state=False)
        else:
            output = recurrent_gla(q, k, v, g)
        output = self.g_norm_swish_gate(output, self.g_proj(x).reshape(shape))
        return self.o_proj(output.flatten(-2)), None, None
