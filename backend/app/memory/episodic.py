"""Event and conversation-history memory backed by a Cognee graph dataset."""

from cognee.modules.users.models import User

from app.memory.common import (
    EPISODIC_DATASET,
    forget_permanent,
    improve_permanent,
    recall_permanent,
)


async def recall_episodes(query: str, user: User, top_k: int = 8):
    return await recall_permanent(query, EPISODIC_DATASET, user, top_k)


async def improve_episodic_memory(user: User):
    return await improve_permanent(EPISODIC_DATASET, user)


async def forget_episode(data_id: str, user: User):
    return await forget_permanent(data_id, EPISODIC_DATASET, user)
