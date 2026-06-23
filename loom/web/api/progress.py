"""Progress API Endpoints

Provides SSE streaming for real-time progress tracking filtered by owner.
"""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from ...database import Database

router = APIRouter()


async def get_db():
    """Database dependency"""
    async with Database[Any, Any]() as db:
        yield db


@router.get(
    "/stream",
    summary="Stream progress for an owner's workflows (SSE)",
    description="""
    **Server-Sent Events stream for real-time progress tracking.**

    Streams structured progress updates for all active workflows belonging
    to the specified owner. Only emits data when progress changes.

    **Query Parameters:**
    - `owner` (required): Owner identifier to filter workflows

    **Stream Format:**
    ```
    data: [{"workflow_id": "abc", "agent": "Robin", "message": "Robin is grading...", ...}]
    ```

    **Usage (JavaScript):**
    ```javascript
    const es = new EventSource('/api/progress/stream?owner=user_abc');
    es.onmessage = (e) => {
        const progress = JSON.parse(e.data);
        progress.forEach(wf => console.log(wf.message));
    };
    ```
    """,
)
async def stream_progress(
    owner: str = Query(..., description="Owner identifier"),
    db: Database = Depends(get_db),
):
    """Stream progress updates via Server-Sent Events"""

    async def event_stream():
        last_state = None
        while True:
            try:
                current = await db.get_progress(owner)
                if current != last_state:
                    yield f"data: {json.dumps(current)}\n\n"
                    last_state = current
                await asyncio.sleep(1)
            except Exception as e:
                yield f"data: {json.dumps({'error': str(e)})}\n\n"
                await asyncio.sleep(5)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@router.get(
    "/{owner}",
    summary="Get current progress for an owner",
    description="""
    Get a snapshot of progress for all active workflows belonging to an owner.

    **Returns:**
    - List of progress entries with agent, message, step info
    - Only includes RUNNING and PENDING workflows
    """,
)
async def get_progress(owner: str, db: Database = Depends(get_db)):
    """Get current progress snapshot"""
    return await db.get_progress(owner)
