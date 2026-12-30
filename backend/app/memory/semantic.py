"""Stable facts and preferences stored as permanent Cognee graph memory."""

from cognee.modules.users.models import User

from app.memory.common import (
    SEMANTIC_DATASET,
    forget_permanent,
    improve_permanent,
    recall_permanent,
)


async def recall_semantic_facts(query: str, user: User, top_k: int = 8):
    return await recall_permanent(query, SEMANTIC_DATASET, user, top_k)


async def improve_semantic_memory(user: User):
    return await improve_permanent(SEMANTIC_DATASET, user)


async def forget_semantic_fact(data_id: str, user: User):
    return await forget_permanent(data_id, SEMANTIC_DATASET, user)
