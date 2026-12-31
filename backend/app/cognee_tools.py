"""Strands tool bindings for user-scoped Cognee memory operations."""

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
import logging
from time import monotonic
from typing import Any
from uuid import UUID

from anyio import to_thread
from strands import tool
from cognee.modules.users.methods import get_user

from app.cognee_service import DEFAULT_DATASET, search_dataset
from app.memory.common import MEMORY_DATASET, forget_permanent, recall_permanent, tool_json
from app.memory.episodic import (
    forget_episode as forget_episode_item,
    improve_episodic_memory as improve_episodes,
    recall_episodes as retrieve_episodes,
)
from app.memory.procedural import (
    forget_procedure as forget_procedure_item,
    improve_procedural_memory as improve_procedures,
    recall_procedures as retrieve_procedures,
)
from app.memory.semantic import (
    forget_semantic_fact as forget_semantic_item,
    improve_semantic_memory as improve_facts,
    recall_semantic_facts as retrieve_semantic_facts,
)
from app.memory.session import forget_session, recall_session
from app.services.document_search import search_text_documents


RECALL_TIMEOUT_SECONDS = 15
recall_deadline: ContextVar[float | None] = ContextVar("recall_deadline", default=None)
logger = logging.getLogger(__name__)


async def retrieve_context(operation: Callable[..., Awaitable[Any]], *args: Any, **kwargs: Any) -> str:
    deadline = recall_deadline.get()
    remaining = RECALL_TIMEOUT_SECONDS if deadline is None else deadline - monotonic()
    if remaining > 0:
        try:
            async with asyncio.timeout(remaining):
                return tool_json(await operation(*args, **kwargs))
        except TimeoutError:
            logger.warning("Cognee lookup timed out (%s)", operation.__name__)
    return tool_json({
        "status": "temporarily_unavailable",
        "message": "The lookup timed out. Do not retry it in this reply. If it is needed, tell the user the saved context is temporarily unavailable.",
    })


def make_cognee_tools(session_id: str, user_id: str) -> list[Any]:
    """Bind memory tools to the authenticated user and this conversation."""

    async def authenticated_user():
        return await get_user(UUID(user_id))

    @tool
    async def recall_session_memory(query_text: str) -> str:
        """Recall relevant details from this conversation's short-term memory."""
        return await retrieve_context(recall_session, query_text, session_id, await authenticated_user())

    @tool
    async def forget_session_memory() -> str:
        """Delete the short-term Cognee memory for this conversation when requested."""
        deleted = await forget_session(session_id, await authenticated_user())
        return tool_json({"deleted": deleted, "session_id": session_id})

    @tool
    async def recall_episodes(query_text: str) -> str:
        """Recall relevant past events and experiences."""
        return await retrieve_context(retrieve_episodes, query_text, await authenticated_user())

    @tool
    async def improve_episodic_memory() -> str:
        """Improve the user's permanent episodic memory graph."""
        result = await improve_episodes(await authenticated_user())
        return tool_json(result)

    @tool
    async def recall_semantic(query_text: str) -> str:
        """Recall stable facts and preferences about the user."""
        return await retrieve_context(retrieve_semantic_facts, query_text, await authenticated_user())

    @tool
    async def improve_semantic_memory() -> str:
        """Improve the user's semantic memory graph after durable facts have been saved."""
        result = await improve_facts(await authenticated_user())
        return tool_json(result)

    @tool
    async def recall_procedures(query_text: str) -> str:
        """Recall the user's saved routines, workflows, and standing instructions."""
        return await retrieve_context(retrieve_procedures, query_text, await authenticated_user())

    @tool
    async def recall_general_notes(query_text: str) -> str:
        """Recall saved project notes, ongoing goals, and open issues."""
        return await retrieve_context(recall_permanent, query_text, MEMORY_DATASET, await authenticated_user(), category="general")

    @tool
    async def improve_procedural_memory() -> str:
        """Improve the user's procedural memory graph after reusable instructions are saved."""
        result = await improve_procedures(await authenticated_user())
        return tool_json(result)

    @tool
    async def forget_episode_memory(data_id: str) -> str:
        """Forget one episodic memory using its Cognee data ID from a recall result."""
        result = await forget_episode_item(data_id, await authenticated_user())
        return tool_json(result)

    @tool
    async def forget_semantic_memory(data_id: str) -> str:
        """Forget one semantic memory using its Cognee data ID from a recall result."""
        result = await forget_semantic_item(data_id, await authenticated_user())
        return tool_json(result)

    @tool
    async def forget_procedural_memory(data_id: str) -> str:
        """Forget one procedural memory using its Cognee data ID from a recall result."""
        result = await forget_procedure_item(data_id, await authenticated_user())
        return tool_json(result)

    @tool
    async def forget_general_memory(data_id: str) -> str:
        """Forget one general memory using its Cognee data ID from a recall result."""
        return tool_json(await forget_permanent(data_id, MEMORY_DATASET, await authenticated_user()))

    @tool
    async def search_knowledge(query_text: str) -> str:
        """Search saved documents for source details. Include the project name, topic, or exact filename."""
        try:
            async with asyncio.timeout(4):
                excerpts = await to_thread.run_sync(search_text_documents, user_id, query_text, abandon_on_cancel=True)
            if excerpts:
                return tool_json({"source": "saved_file_excerpts", "results": excerpts})
        except Exception as error:
            logger.warning("Local document search unavailable (%s)", type(error).__name__)
        return await retrieve_context(
            search_dataset,
            query=query_text,
            dataset_name=DEFAULT_DATASET,
            query_type="AUTO",
            top_k=8,
            user=await authenticated_user(),
        )

    return [
        recall_session_memory,
        forget_session_memory,
        recall_episodes,
        improve_episodic_memory,
        recall_semantic,
        improve_semantic_memory,
        recall_procedures,
        recall_general_notes,
        improve_procedural_memory,
        forget_episode_memory,
        forget_semantic_memory,
        forget_procedural_memory,
        forget_general_memory,
        search_knowledge,
    ]
