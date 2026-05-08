import asyncio
from typing import Any, AsyncIterator

from .database import Database
from .schemas.progress import ProgressEntry, ProgressResponse


async def get_progress(owner: str) -> ProgressResponse:
    """Get progress for all active workflows belonging to an owner.

    Args:
        owner: Owner identifier to filter workflows by

    Returns:
        ProgressResponse with owner and list of workflow progress entries

    Example:
        progress = await loom.get_progress(owner="user_abc")
        for wf in progress["workflows"]:
            print(f"{wf['agent']}: {wf['message']}")
    """
    async with Database[Any, Any]() as db:
        workflows = await db.get_progress(owner)
    return {"owner": owner, "workflows": workflows}


async def stream_progress(
    owner: str, poll_interval: float = 1.0
) -> AsyncIterator[list[ProgressEntry]]:
    """Yield progress updates as they change for an owner's workflows.

    Args:
        owner: Owner identifier to filter workflows by
        poll_interval: Seconds between progress checks (default: 1.0)

    Yields:
        List of ProgressEntry dicts whenever progress changes

    Example:
        async for update in loom.stream_progress(owner="user_abc"):
            for wf in update:
                print(f"{wf['agent']}: {wf['message']}")
    """
    last_state = None
    while True:
        async with Database[Any, Any]() as db:
            current = await db.get_progress(owner)
        if current != last_state:
            yield current
            last_state = current
        await asyncio.sleep(poll_interval)
