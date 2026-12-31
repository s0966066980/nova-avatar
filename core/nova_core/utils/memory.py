# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Garbage collection around the loaded models."""
import gc


def settle_heap() -> None:
    """Free what is unused, then leave what remains out of later collections.

    The loaded libraries and models are over 600,000 objects. A full collection
    walks them all for 0.15 s with the interpreter stopped, long enough to be
    heard as a gap when it falls in the middle of a reply.
    """
    # A replaced model may be among the objects an earlier call set aside.
    gc.unfreeze()
    gc.collect()
    gc.freeze()
