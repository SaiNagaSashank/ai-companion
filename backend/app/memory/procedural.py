"""Reusable instructions, routines, and preferences for how to do tasks."""

from cognee.modules.users.models import User

from app.memory.common import (
    PROCEDURAL_DATASET,
    forget_permanent,
    improve_permanent,
    recall_permanent,
)


async def recall_procedures(query: str, user: User, top_k: int = 8):
    return await recall_permanent(query, PROCEDURAL_DATASET, user, top_k, category="procedural")


async def improve_procedural_memory(user: User):
    return await improve_permanent(PROCEDURAL_DATASET, user)


async def forget_procedure(data_id: str, user: User):
    return await forget_permanent(data_id, PROCEDURAL_DATASET, user)
