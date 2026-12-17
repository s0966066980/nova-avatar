# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Wait for a blocking mutation without letting request cancellation abandon it."""
import asyncio


async def settle_thread_mutation(operation, /, *args, **kwargs) -> asyncio.CancelledError | None:
    """Finish the worker, returning any cancellation for the caller to propagate after adoption."""
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    cancelled = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as exc:
            cancelled = exc
    task.result()
    return cancelled
