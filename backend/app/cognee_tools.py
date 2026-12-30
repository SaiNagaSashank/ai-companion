"""Strands tool bindings for user-scoped Cognee memory operations."""

from typing import Any
from uuid import UUID

from strands import tool
from cognee.modules.users.methods import get_user

from app.cognee_service import DEFAULT_DATASET, search_dataset
from app.memory.common import MEMORY_DATASET, recall_permanent, tool_json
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


def make_cognee_tools(session_id: str, user_id: str) -> list[Any]:
    """Bind memory tools to the authenticated user and this conversation."""

    async def authenticated_user():
        return await get_user(UUID(user_id))

    @tool
    async def recall_session_memory(query_text: str) -> str:
        """Recall relevant details from this conversation's short-term memory."""
        results = await recall_session(query_text, session_id, await authenticated_user())
        return tool_json(results)

    @tool
    async def forget_session_memory() -> str:
        """Delete the short-term Cognee memory for this conversation when requested."""
        deleted = await forget_session(session_id, await authenticated_user())
        return tool_json({"deleted": deleted, "session_id": session_id})

    @tool
    async def recall_episodes(query_text: str) -> str:
        """Recall relevant past events and experiences."""
        results = await retrieve_episodes(query_text, await authenticated_user())
        return tool_json(results)

    @tool
    async def improve_episodic_memory() -> str:
        """Improve the user's permanent episodic memory graph."""
        result = await improve_episodes(await authenticated_user())
        return tool_json(result)

    @tool
    async def recall_semantic(query_text: str) -> str:
        """Recall stable facts and preferences about the user."""
        results = await retrieve_semantic_facts(query_text, await authenticated_user())
        return tool_json(results)

    @tool
    async def improve_semantic_memory() -> str:
        """Improve the user's semantic memory graph after durable facts have been saved."""
        result = await improve_facts(await authenticated_user())
        return tool_json(result)

    @tool
    async def recall_procedures(query_text: str) -> str:
        """Recall the user's saved routines, workflows, and standing instructions."""
        results = await retrieve_procedures(query_text, await authenticated_user())
        return tool_json(results)

    @tool
    async def recall_general_notes(query_text: str) -> str:
        """Recall saved project notes, ongoing goals, and open issues."""
        return tool_json(await recall_permanent(query_text, MEMORY_DATASET, await authenticated_user(), category="general"))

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
    async def search_knowledge(query_text: str) -> str:
        """Search the user's saved documents and permanent memory for source details or project-wide context."""
        results = await search_dataset(
            query=query_text,
            dataset_name=DEFAULT_DATASET,
            query_type="AUTO",
            top_k=8,
            user=await authenticated_user(),
        )
        return tool_json(results)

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
        search_knowledge,
    ]
