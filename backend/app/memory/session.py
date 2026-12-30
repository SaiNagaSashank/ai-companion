"""Short-lived Cognee session memory, scoped to one user and conversation."""

from cognee import QAEntry, recall, remember
from cognee.context_global_variables import set_database_global_context_variables
from cognee.infrastructure.session.get_session_manager import get_session_manager
from cognee.modules.data.methods import get_datasets_by_name
from cognee.modules.users.models import User

from app.memory.common import EPISODIC_DATASET, ensure_memory_dataset, validate_memory_text
from app.secret_masking import mask_chat_secrets


async def remember_session_turn(
    user_message: str,
    assistant_message: str,
    session_id: str,
    user: User,
    *,
    prompt_time: str | None = None,
):
    """Record each completed chat turn in Cognee's session cache."""
    await ensure_memory_dataset(EPISODIC_DATASET, user)
    question = validate_memory_text(mask_chat_secrets(user_message), "User message")
    answer = validate_memory_text(mask_chat_secrets(assistant_message), "Assistant response")
    result = await remember(
        QAEntry(question=question, answer=answer, prompt_time=prompt_time),
        dataset_name=EPISODIC_DATASET,
        session_id=session_id,
        self_improvement=False,
        user=user,
    )
    if result.status != "session_stored":
        raise RuntimeError("Cognee did not save the session turn.")
    return result


async def recall_session(query: str, session_id: str, user: User, top_k: int = 6):
    """Retrieve relevant context from this conversation's session cache."""
    await ensure_memory_dataset(EPISODIC_DATASET, user)
    return await recall(
        validate_memory_text(mask_chat_secrets(query), "Recall query"),
        datasets=[EPISODIC_DATASET],
        session_id=session_id,
        top_k=top_k,
        user=user,
        scope="session",
    )


async def forget_session(session_id: str, user: User) -> bool:
    """Delete this user's cached turns and their vectors from the session's store."""
    datasets = await get_datasets_by_name(EPISODIC_DATASET, user.id)
    if datasets:
        async with set_database_global_context_variables(datasets[0].id, user.id):
            return await get_session_manager().delete_session(user_id=str(user.id), session_id=session_id)
    return await get_session_manager().delete_session(user_id=str(user.id), session_id=session_id)
