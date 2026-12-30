"""Connect Companion answer feedback to Cognee's per-user ranking."""

import asyncio
from contextvars import ContextVar
from weakref import WeakValueDictionary

from cognee.api.v1.session.session import add_feedback, get_session
from cognee.context_global_variables import set_database_global_context_variables
from cognee.infrastructure.databases.graph import get_graph_engine
from cognee.infrastructure.session.get_session_manager import get_session_manager
from cognee.modules.data.methods import get_datasets_by_name
from cognee.modules.user_preferences import preference_node_id
from cognee.modules.user_preferences.constants import PREFERENCE_TURN_COUNTED_KEY, PREFERENCE_WEIGHTS_APPLIED_KEY
from cognee.modules.user_preferences.update import update_user_preferences

from app.memory.common import MEMORY_DATASET


answer_sources: ContextVar[set[str] | None] = ContextVar("answer_sources", default=None)
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def personalization_lock(user_id: str) -> asyncio.Lock:
    return _locks.setdefault(user_id, asyncio.Lock())


async def find_feedback_entry(user, session_id: str, question: dict, answer: dict):
    entries = await get_session(session_id=session_id, user=user)
    return next((
        entry for entry in entries
        if entry.qa_id and entry.prompt_time == question.get("prompt_time")
        and entry.question == question["text"].strip() and entry.answer == answer["text"].strip()
    ), None)


async def learn_rating(user, session_id: str, entry, node_ids: list[str], score: int) -> bool:
    datasets = await get_datasets_by_name(MEMORY_DATASET, user.id)
    if not datasets:
        return False
    manager = get_session_manager()
    if not await manager.update_qa(
        user_id=str(user.id), session_id=session_id, qa_id=entry.qa_id,
        used_graph_element_ids={"node_ids": node_ids},
    ):
        return False
    if not await add_feedback(session_id=session_id, qa_id=entry.qa_id, feedback_score=score, user=user):
        return False
    sessions = await manager.list_session_ids(user_id=str(user.id))
    await update_user_preferences(session_ids=sessions, dataset=datasets[0].id, user=user)
    return True


async def rebuild_without_session(user, session_id: str) -> None:
    """Remove learned preferences from the discarded session and replay surviving cache entries."""
    datasets = await get_datasets_by_name(MEMORY_DATASET, user.id)
    if not datasets:
        return
    dataset_id = datasets[0].id
    uid = str(user.id)
    manager = get_session_manager()
    sessions = [sid for sid in await manager.list_session_ids(user_id=uid) if sid != session_id]
    async with set_database_global_context_variables(dataset_id, user.id):
        graph = await get_graph_engine()
        await graph.delete_node(str(preference_node_id(uid, str(dataset_id))))
    for sid in sessions:
        for entry in await get_session(session_id=sid, user=user):
            if entry.qa_id:
                await manager.update_qa(
                    user_id=uid, session_id=sid, qa_id=entry.qa_id,
                    memify_metadata={PREFERENCE_TURN_COUNTED_KEY: False, PREFERENCE_WEIGHTS_APPLIED_KEY: False},
                )
    await update_user_preferences(session_ids=sessions, dataset=dataset_id, user=user)
