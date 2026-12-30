"""Recent memory and direct user memory controls."""

import logging
from typing import Any
from uuid import UUID

import cognee
from cognee.modules.users.get_fastapi_users import get_fastapi_users
from cognee.modules.users.models import User as CogneeUser
from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from app.memory.automatic import pending_jobs, queue_graph_improvement
from app.memory.common import MEMORY_DATASET, forget_permanent
from app.memory.overview import memory_overview


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/memory", tags=["memory"])
current_active_user = get_fastapi_users().current_user(active=True)


@router.get("/overview")
async def get_overview(
    session_id: UUID | None = None, user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    try:
        pending = await run_in_threadpool(pending_jobs, str(user.id))
        return {**await memory_overview(user, str(session_id) if session_id else None), "pending_updates": pending}
    except Exception:
        logger.exception("Could not load memory overview")
        raise HTTPException(status_code=503, detail="Could not load stored memory.") from None


@router.delete("/{data_id}")
async def api_forget(
    data_id: UUID, confirm: bool = False, user: CogneeUser = Depends(current_active_user),
) -> dict[str, str]:
    if not confirm:
        raise HTTPException(status_code=400, detail="Confirm before deleting a memory.")
    try:
        datasets = await cognee.datasets.list_datasets(user=user)
        dataset = next((d for d in datasets if d.name == MEMORY_DATASET and d.owner_id == user.id), None)
        if dataset is not None:
            for item in await cognee.datasets.list_data(dataset.id, user=user):
                if item.id == data_id and item.owner_id == user.id:
                    await forget_permanent(str(data_id), MEMORY_DATASET, user)
                    try:
                        await run_in_threadpool(queue_graph_improvement, str(user.id))
                    except Exception:
                        logger.exception("Could not queue graph improvement after deleting a memory")
                    return {"status": "forgotten"}
    except Exception:
        logger.exception("Could not delete memory")
        raise HTTPException(status_code=502, detail="Could not delete this memory.") from None
    raise HTTPException(status_code=404, detail="Memory was not found.")
