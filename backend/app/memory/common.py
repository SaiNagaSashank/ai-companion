"""Shared helpers for memory categories stored in one per-user Cognee dataset.

Separate modules keep the application code easy to demonstrate and maintain.
All durable memory categories share one Cognee dataset per user; category
labels in the stored text distinguish episodic, semantic, and procedural data.
"""

import json
import asyncio
import logging
from typing import Any
from uuid import UUID

import cognee
from cognee.infrastructure.databases.relational import get_relational_engine
from cognee.infrastructure.files.utils.open_data_file import open_data_file
from cognee.modules.data.methods import create_authorized_dataset
from cognee.modules.data.models import Data, Dataset
from cognee.modules.users.models import User
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.secret_masking import mask_chat_secrets


MEMORY_DATASET = "companion"
# Keep role-specific names at call sites while targeting one shared dataset.
EPISODIC_DATASET = MEMORY_DATASET
SEMANTIC_DATASET = MEMORY_DATASET
PROCEDURAL_DATASET = MEMORY_DATASET
MAX_MEMORY_TEXT_LENGTH = 20_000
MEMORY_LABEL_PREFIX = "companion-memory-"
MEMORY_PREFIXES = {
    "episodic": "Episodic event: ",
    "semantic": "Semantic user fact or preference: ",
    "procedural": "Procedural instruction: ",
    "general": "General memory: ",
}
_dataset_lock = asyncio.Lock()
logger = logging.getLogger(__name__)


async def ensure_memory_dataset(dataset_name: str, user: User) -> None:
    """Create this category's private Cognee dataset on first use."""
    async with _dataset_lock:
        datasets = await cognee.datasets.list_datasets(user=user)
        if any(dataset.name == dataset_name and dataset.owner_id == user.id for dataset in datasets):
            return
        await create_authorized_dataset(dataset_name, user)


def validate_memory_text(value: str, label: str = "Memory") -> str:
    text = value.strip()
    if not text:
        raise ValueError(f"{label} must not be empty.")
    if len(text) > MAX_MEMORY_TEXT_LENGTH:
        raise ValueError(f"{label} must be {MAX_MEMORY_TEXT_LENGTH} characters or fewer.")
    return text


def to_jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return to_jsonable(value.model_dump(mode="json"))
    if hasattr(value, "to_dict"):
        return to_jsonable(value.to_dict())
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        return mask_chat_secrets(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return mask_chat_secrets(str(value))


def tool_json(value: Any) -> str:
    return json.dumps(to_jsonable(value), ensure_ascii=False, default=str)


async def recall_permanent(
    query: str, dataset_name: str, user: User, top_k: int = 8, *, category: str | None = None,
) -> list[Any]:
    await ensure_memory_dataset(dataset_name, user)
    options: dict[str, Any] = {"retriever_specific_config": {"include_global_context_index": True}}
    if category is not None:
        options = {
            "query_type": cognee.SearchType.HYBRID_COMPLETION,
            "node_name": [MEMORY_LABEL_PREFIX + category],
            "scope": "graph",
        }
    return await cognee.recall(
        validate_memory_text(query, "Recall query"),
        datasets=[dataset_name],
        top_k=top_k,
        user=user,
        **options,
    )


async def forget_permanent(data_id: str, dataset_name: str, user: User) -> dict[str, Any]:
    from app.memory.automatic import queue_graph_improvement

    item_id = UUID(data_id)
    async with get_relational_engine().get_async_session() as db:
        item = await db.scalar(
            select(Data).join(Dataset, Data.dataset_id == Dataset.id).where(
                Data.id == item_id, Data.owner_id == user.id,
                Dataset.name == dataset_name, Dataset.owner_id == user.id,
            )
        )
    if item is None:
        return {"status": "not_found"}
    label = item.label or ""
    if label not in {MEMORY_LABEL_PREFIX + category for category in MEMORY_PREFIXES}:
        if label == "companion-source" or item.original_extension not in (None, "txt", ".txt"):
            return {"status": "not_found"}
        # Older memories stored the category in the text rather than the label.
        async with open_data_file(item.raw_data_location) as file:
            prefix = file.read(max(map(len, MEMORY_PREFIXES.values()))).decode("utf-8", errors="replace")
        if not prefix.startswith(tuple(MEMORY_PREFIXES.values())):
            return {"status": "not_found"}
    result = await cognee.forget(
        data_id=item_id,
        dataset_id=item.dataset_id,
        reason="user_request",
        user=user,
    )
    if result["status"] != "not_found":
        try:
            await run_in_threadpool(queue_graph_improvement, str(user.id))
        except Exception:
            logger.exception("Could not queue graph improvement after deleting a memory")
    return result


async def improve_permanent(dataset_name: str, user: User, session_ids: list[str] | None = None) -> Any:
    await ensure_memory_dataset(dataset_name, user)
    return await cognee.improve(
        dataset=dataset_name,
        session_ids=session_ids,
        user=user,
    )
