"""List stored Cognee memory without running a model or a similarity search."""

import logging
from datetime import timezone
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
import cognee
from cognee.api.v1.session.session import get_session
from cognee.infrastructure.files.utils.open_data_file import open_data_file
from cognee.infrastructure.session.get_session_manager import get_session_manager
from cognee.modules.users.models import User

from app.memory.common import MEMORY_DATASET, MEMORY_LABEL_PREFIX, MEMORY_PREFIXES
from app.secret_masking import mask_chat_secrets


logger = logging.getLogger(__name__)
RECENT_LIMIT = 8
PREVIEW_LENGTH = 360


def estimate_tokens(text: str) -> int:
    return (len(text.encode("utf-8")) + 3) // 4


async def memory_overview(user: User, current_session_id: str | None = None) -> dict[str, Any]:
    recent: dict[str, list[dict[str, Any]]] = {name: [] for name in ("session", *MEMORY_PREFIXES)}
    manager = get_session_manager()
    tokens = {"session": 0, "permanent": 0, "current_session": 0 if manager.is_available else None}
    sessions = []
    incomplete = False
    for session_id in await manager.list_session_ids(user_id=str(user.id)):
        turns = await get_session(session_id=session_id, user=user)
        previews = []
        for entry in turns:
            turn_tokens = estimate_tokens(entry.question) + estimate_tokens(entry.answer)
            tokens["session"] += turn_tokens
            if session_id == current_session_id and tokens["current_session"] is not None:
                tokens["current_session"] += turn_tokens
            previews.append({
                "id": entry.qa_id or f"{session_id}:{entry.time}",
                "session_id": session_id,
                "created_at": entry.time,
                "text": mask_chat_secrets(entry.question)[:PREVIEW_LENGTH],
                "answer": mask_chat_secrets(entry.answer)[:PREVIEW_LENGTH],
            })
        if previews:
            previews.sort(key=lambda item: item["created_at"], reverse=True)
            sessions.append({
                "session_id": session_id,
                "created_at": previews[0]["created_at"],
                "turn_count": len(previews),
                "turns": previews[:RECENT_LIMIT],
            })
            recent["session"].extend(previews[:RECENT_LIMIT])
            recent["session"].sort(key=lambda item: item["created_at"], reverse=True)
            del recent["session"][RECENT_LIMIT:]
    sessions.sort(key=lambda session: session["created_at"], reverse=True)

    datasets = await cognee.datasets.list_datasets(user=user)
    for dataset in datasets:
        if dataset.name != MEMORY_DATASET or dataset.owner_id != user.id:
            continue
        for item in await cognee.datasets.list_data(dataset.id, user=user):
            if item.owner_id != user.id:
                continue
            label = item.label or ""
            category = label.removeprefix(MEMORY_LABEL_PREFIX) if label.startswith(MEMORY_LABEL_PREFIX) else None
            if category not in MEMORY_PREFIXES:
                category = None
                if item.original_extension not in (None, "txt", ".txt") or label == "companion-source":
                    continue
            stored_count = item.token_count if item.token_count is not None and item.token_count >= 0 else None
            if category and len(recent[category]) >= RECENT_LIMIT and stored_count is not None:
                tokens["permanent"] += stored_count
                continue
            try:
                async with open_data_file(item.raw_data_location) as file:
                    preview = file.read(PREVIEW_LENGTH * 4).decode("utf-8", errors="replace")
                    category = category or next(
                        (name for name, prefix in MEMORY_PREFIXES.items() if preview.startswith(prefix)), None,
                    )
                    if category is None:
                        continue
                    tokens["permanent"] += (
                        stored_count if stored_count is not None
                        else estimate_tokens(preview) + (len(file.read()) + 3) // 4
                    )
            except (OSError, ValueError, TypeError, BotoCoreError, ClientError):
                incomplete = True
                if category is not None and stored_count is not None:
                    tokens["permanent"] += stored_count
                logger.warning("Could not read Cognee memory item %s", item.id)
                continue
            if len(recent[category]) < RECENT_LIMIT:
                created_at = item.created_at
                if created_at is not None and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                recent[category].append({
                    "id": str(item.id),
                    "created_at": created_at.isoformat() if created_at else None,
                    "text": mask_chat_secrets(preview.removeprefix(MEMORY_PREFIXES[category]))[:PREVIEW_LENGTH],
                    "session_id": (getattr(item, "external_metadata", None) or {}).get("companion_session_id"),
                    "is_recap": bool((getattr(item, "external_metadata", None) or {}).get("companion_session_recap")),
                })
    return {
        "recent": recent,
        "sessions": sessions[:RECENT_LIMIT],
        "tokens": tokens,
        "current_session_id": current_session_id,
        "session_available": manager.is_available,
        "incomplete": incomplete,
    }
