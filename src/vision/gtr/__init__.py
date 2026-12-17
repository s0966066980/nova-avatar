# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""MIT-licensed LibreYOLO GTR person-segmentation and metric-depth inference."""
from .runtime import (
    HF_GTR_WEIGHTS,
    GTRProximityEngine,
    postprocess_depth_meters,
    postprocess_seg,
    preprocess_seg_rgb,
    unwrap_state_dict,
)

__all__ = [
    "HF_GTR_WEIGHTS",
    "GTRProximityEngine",
    "postprocess_depth_meters",
    "postprocess_seg",
    "preprocess_seg_rgb",
    "unwrap_state_dict",
]
