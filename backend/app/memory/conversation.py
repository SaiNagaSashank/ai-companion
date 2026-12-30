"""Forget only the memory that originated in a saved conversation."""

import cognee
from cognee.modules.users.models import User
from starlette.concurrency import run_in_threadpool

from app.memory.automatic import discard_session_jobs, queue_graph_improvement
from app.memory.common import MEMORY_DATASET, MEMORY_LABEL_PREFIX


async def forget_conversation_memories(
    user: User, session_id: str, turn_ids: set[str] | None = None,
) -> int:
    await run_in_threadpool(discard_session_jobs, str(user.id), session_id, turn_ids)
    datasets = await cognee.datasets.list_datasets(user=user)
    dataset = next((d for d in datasets if d.name == MEMORY_DATASET and d.owner_id == user.id), None)
    if dataset is None:
        return 0
    forgotten = 0
    for item in await cognee.datasets.list_data(dataset.id, user=user):
        if item.owner_id != user.id or not (item.label or "").startswith(MEMORY_LABEL_PREFIX):
            continue
        metadata = item.external_metadata or {}
        if metadata.get("companion_session_id") != session_id:
            continue
        if turn_ids is not None and metadata.get("companion_turn_id") not in turn_ids and not metadata.get("companion_session_recap"):
            continue
        await cognee.forget(data_id=item.id, dataset_id=dataset.id, reason="user_request", user=user)
        forgotten += 1
    if forgotten:
        await run_in_threadpool(queue_graph_improvement, str(user.id))
    return forgotten
