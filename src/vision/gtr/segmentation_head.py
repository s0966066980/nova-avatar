"""
GTR: Gated Token Recurrence for Efficient Dense Prediction
Copyright (c) 2026 The GTR Authors. All Rights Reserved.
---------------------------------------------------------------------------------
Modified from RF-DETR (https://github.com/roboflow/rf-detr)
Copyright (c) 2025 Roboflow. All Rights Reserved.
Licensed under the Apache License, Version 2.0 [see LICENSE for details]
"""

# Adapted for LibreYOLO from Intellindust-AI-Lab/GTR
# revision 782e737efe2e6437ac537fbdcee089673d3376c1 (MIT).
# Changes: native construction, local imports and portable attention. See NOTICE.

from collections.abc import Callable

import torch
import torch.nn.functional as F
from torch import nn


class DepthwiseConvBlock(nn.Module):
    r"""Simplified ConvNeXt block without the MLP subnet"""

    def __init__(self, dim, layer_scale_init_value=0):
        super().__init__()
        self.dwconv = nn.Conv2d(
            dim, dim, kernel_size=3, padding=1, groups=dim
        )  # depthwise conv
        self.norm = nn.LayerNorm(dim, eps=1e-6)
        self.pwconv1 = nn.Linear(
            dim, dim
        )  # pointwise/1x1 convs, implemented with linear layers
        self.act = nn.GELU()
        self.gamma = (
            nn.Parameter(layer_scale_init_value * torch.ones(dim), requires_grad=True)
            if layer_scale_init_value > 0
            else None
        )

    def forward(self, x):
        input = x
        x = self.dwconv(x)
        x = x.permute(0, 2, 3, 1)  # (N, C, H, W) -> (N, H, W, C)
        x = self.norm(x)
        x = self.pwconv1(x)
        x = self.act(x)
        if self.gamma is not None:
            x = self.gamma * x
        x = x.permute(0, 3, 1, 2)  # (N, H, W, C) -> (N, C, H, W)

        return x + input


class MLPBlock(nn.Module):
    def __init__(self, dim, layer_scale_init_value=0):
        super().__init__()
        self.norm_in = nn.LayerNorm(dim)
        self.layers = nn.ModuleList(
            [
                nn.Linear(dim, dim * 4),
                nn.GELU(),
                nn.Linear(dim * 4, dim),
            ]
        )
        self.gamma = (
            nn.Parameter(layer_scale_init_value * torch.ones(dim), requires_grad=True)
            if layer_scale_init_value > 0
            else None
        )

    def forward(self, x):
        input = x
        x = self.norm_in(x)
        for layer in self.layers:
            x = layer(x)
        if self.gamma is not None:
            x = self.gamma * x
        return x + input


class SegmentationHead(nn.Module):
    def __init__(
        self,
        in_dim,
        num_blocks: int,
        bottleneck_ratio: int = 1,
        downsample_ratio: int = 4,
        image_size: tuple[int, int] = [640, 640],
    ):
        super().__init__()

        self.downsample_ratio = downsample_ratio
        self.interaction_dim = (
            in_dim // bottleneck_ratio if bottleneck_ratio is not None else in_dim
        )
        self.blocks = nn.ModuleList(
            [DepthwiseConvBlock(in_dim) for _ in range(num_blocks)]
        )
        self.spatial_features_proj = (
            nn.Identity()
            if bottleneck_ratio is None
            else nn.Conv2d(in_dim, self.interaction_dim, kernel_size=1)
        )

        self.query_features_block = MLPBlock(in_dim)
        self.query_features_proj = (
            nn.Identity()
            if bottleneck_ratio is None
            else nn.Linear(in_dim, self.interaction_dim)
        )

        self.bias = nn.Parameter(torch.zeros(1), requires_grad=True)
        self.image_size = image_size

        self._export = False

    def export(self):
        self._export = True
        self._forward_origin = self.forward
        self.forward = self.forward_export
        for name, m in self.named_modules():
            if (
                hasattr(m, "export")
                and isinstance(m.export, Callable)
                and hasattr(m, "_export")
                and not m._export
            ):
                m.export()

    def forward(
        self,
        spatial_features: torch.Tensor,
        query_features: list[torch.Tensor],
        skip_blocks: bool = False,
    ) -> list[torch.Tensor]:
        # spatial features: (B, C, H, W)
        # query features: [(B, N, C)] for each decoder layer
        # output: (B, N, H*r, W*r)
        # print(spatial_features.shape)
        target_size = (
            self.image_size[0] // self.downsample_ratio,
            self.image_size[1] // self.downsample_ratio,
        )
        # print(self.image_size, target_size)
        spatial_features = F.interpolate(
            spatial_features, size=target_size, mode="bilinear", align_corners=False
        )

        mask_logits = []
        if skip_blocks:
            assert len(query_features) == 1, (
                "skip_blocks is only supported for length 1 query features"
            )
            qf = self.query_features_proj(self.query_features_block(query_features[0]))
            mask_logits.append(
                torch.einsum("bchw,bnc->bnhw", spatial_features, qf) + self.bias
            )
        elif len(query_features) == 1:
            # Eval / single-feature path: run the full block stack so the spatial
            # features see the same depth as training's final mask, matching
            # forward_export. Avoids the train/eval mismatch where zip() would
            # only run block[0].
            for block in self.blocks:
                spatial_features = block(spatial_features)
            spatial_features_proj = self.spatial_features_proj(spatial_features)
            qf = self.query_features_proj(self.query_features_block(query_features[0]))
            mask_logits.append(
                torch.einsum("bchw,bnc->bnhw", spatial_features_proj, qf) + self.bias
            )
        else:
            for block, qf in zip(self.blocks, query_features):
                spatial_features = block(spatial_features)
                spatial_features_proj = self.spatial_features_proj(spatial_features)
                qf = self.query_features_proj(self.query_features_block(qf))
                mask_logits.append(
                    torch.einsum("bchw,bnc->bnhw", spatial_features_proj, qf)
                    + self.bias
                )

        return mask_logits

    def forward_export(
        self,
        spatial_features: torch.Tensor,
        query_features: list[torch.Tensor],
        skip_blocks: bool = False,
    ) -> list[torch.Tensor]:
        assert len(query_features) == 1, (
            "at export time, segmentation head expects exactly one query feature"
        )

        target_size = (
            self.image_size[0] // self.downsample_ratio,
            self.image_size[1] // self.downsample_ratio,
        )
        spatial_features = F.interpolate(
            spatial_features, size=target_size, mode="bilinear", align_corners=False
        )

        if not skip_blocks:
            for block in self.blocks:
                spatial_features = block(spatial_features)

        spatial_features_proj = self.spatial_features_proj(spatial_features)

        qf = self.query_features_proj(self.query_features_block(query_features[0]))
        return [torch.einsum("bchw,bnc->bnhw", spatial_features_proj, qf) + self.bias]
