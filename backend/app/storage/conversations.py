"""Conversation JSON persistence in the user's SeaweedFS object prefix."""

import json
from collections.abc import Iterator
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any
from uuid import UUID

from botocore.exceptions import ClientError
from filelock import FileLock

from app.secret_masking import mask_chat_secrets

from app.storage.seaweedfs import get_bucket, get_s3_client


_lock_directory = Path(__file__).resolve().parents[3] / "data" / "runtime" / "conversation-locks"


def _serialized_write(write):
    @wraps(write)
    def locked(user_id: str, session_id: str, *args, **kwargs):
        _lock_directory.mkdir(parents=True, exist_ok=True)
        shard = UUID(session_id).int % 64
        with FileLock(_lock_directory / f"{shard}.lock"):
            return write(user_id, session_id, *args, **kwargs)

    return locked


def _key(user_id: str, session_id: str) -> str:
    return f"users/{UUID(user_id)}/conversations/{UUID(session_id)}.json"


def is_agent_failure(text: str) -> bool:
    return text.lstrip().startswith("[ERROR: Agent failed (") and "API failed (" in text


def _read(key: str) -> dict[str, Any] | None:
    try:
        response = get_s3_client().get_object(Bucket=get_bucket(), Key=key)
    except ClientError as error:
        code = str(error.response.get("Error", {}).get("Code", ""))
        if code in {"NoSuchKey", "NotFound", "404"}:
            return None
        raise
    with response["Body"] as body:
        record = json.loads(body.read().decode("utf-8"))
    if record.get("title"):
        first = next((message["text"] for message in record.get("messages", []) if message["role"] == "user"), "")
        if first and record["title"] == first.strip().replace("\n", " ")[:72]:
            record["title"] = mask_chat_secrets(first).strip().replace("\n", " ")[:72]
        else:
            record["title"] = mask_chat_secrets(record["title"])
    for message in record.get("messages", []):
        message["text"] = mask_chat_secrets(message["text"])
        if message["role"] == "assistant" and is_agent_failure(message["text"]):
            message["text"] = "The companion could not complete this reply."
            message["failed"] = True
        if message.get("attachments"):
            message["attachments"] = [mask_chat_secrets(name) for name in message["attachments"]]
    return record


def _write(key: str, record: dict[str, Any]) -> None:
    get_s3_client().put_object(
        Bucket=get_bucket(),
        Key=key,
        Body=json.dumps(record, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json; charset=utf-8",
    )


@_serialized_write
def append_message(
    user_id: str, session_id: str, role: str, text: str,
    turn_id: str | None = None, failed: bool = False, *, attachments: list[str] | None = None,
    prompt_time: str | None = None, attachments_indexed: bool = False,
    memory_node_ids: list[str] | None = None,
) -> dict[str, Any] | None:
    if role not in {"user", "assistant"}:
        raise ValueError("Conversation role must be user or assistant.")
    text = mask_chat_secrets(text)
    key = _key(user_id, session_id)
    now = datetime.now(timezone.utc).isoformat()
    record = _read(key)
    if role == "assistant" and record is None:
        return None
    record = record or {
        "session_id": str(UUID(session_id)),
        "title": (text.strip().replace("\n", " ")[:72] or "Conversation") if role == "user" else "Conversation",
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }
    messages = record["messages"]
    message = {"role": role, "text": text, "created_at": now}
    if turn_id:
        message["turn_id"] = turn_id
    if failed:
        message["failed"] = True
    if attachments:
        message["attachments"] = [mask_chat_secrets(name) for name in attachments]
        message["attachments_indexed"] = attachments_indexed
    if prompt_time:
        message["prompt_time"] = prompt_time
    if memory_node_ids:
        message["memory_node_ids"] = memory_node_ids
    if role == "assistant" and turn_id:
        for index, previous in enumerate(messages):
            if previous.get("turn_id") == turn_id and previous["role"] == "user":
                if index + 1 < len(messages) and messages[index + 1].get("turn_id") == turn_id:
                    return record
                messages.insert(index + 1, message)
                break
        else:
            return None
    else:
        messages.append(message)
    record["updated_at"] = now
    _write(key, record)
    return record


@_serialized_write
def save_transcript(user_id: str, session_id: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    messages = [{**item, "text": mask_chat_secrets(item["text"])} for item in messages]
    key = _key(user_id, session_id)
    now = datetime.now(timezone.utc).isoformat()
    record = {
        "session_id": str(UUID(session_id)),
        "title": next(
            (item["text"].strip().replace("\n", " ")[:72] for item in messages if item["role"] == "user"),
            "Conversation",
        ),
        "created_at": now,
        "updated_at": now,
        "messages": [
            {"role": item["role"], "text": item["text"], "created_at": now}
            for item in messages
        ],
    }
    _write(key, record)
    return record


def list_conversations(user_id: str) -> list[dict[str, Any]]:
    prefix = f"users/{UUID(user_id)}/conversations/"
    paginator = get_s3_client().get_paginator("list_objects_v2")
    conversations = []
    for page in paginator.paginate(Bucket=get_bucket(), Prefix=prefix):
        for item in page.get("Contents", []):
            record = _read(item["Key"])
            if record:
                conversations.append(
                    {
                        "session_id": record["session_id"],
                        "title": record.get("title") or "Conversation",
                        "created_at": record.get("created_at"),
                        "updated_at": record.get("updated_at"),
                        "message_count": len(record.get("messages", [])),
                    }
                )
    return sorted(conversations, key=lambda item: item.get("updated_at") or "", reverse=True)


def load_conversation(user_id: str, session_id: str) -> dict[str, Any] | None:
    return _read(_key(user_id, session_id))


def completed_turns(
    messages: list[dict[str, Any]],
) -> Iterator[tuple[int, dict[str, Any], dict[str, Any]]]:
    for index, (question, answer) in enumerate(zip(messages, messages[1:])):
        if question["role"] != "user" or answer["role"] != "assistant" or answer.get("failed"):
            continue
        if question.get("turn_id") != answer.get("turn_id"):
            continue
        if question["text"].strip() and answer["text"].strip():
            yield index, question, answer


@_serialized_write
def save_answer_rating(user_id: str, session_id: str, turn_id: str, score: int) -> bool:
    key = _key(user_id, session_id)
    record = _read(key)
    if record is None:
        return False
    for _, _, answer in completed_turns(record["messages"]):
        if answer.get("turn_id") == turn_id:
            answer["feedback_score"] = score
            _write(key, record)
            return True
    return False


@_serialized_write
def replace_conversation_prompt(
    user_id: str, session_id: str, index: int, text: str, turn_id: str, prompt_time: str,
) -> dict[str, Any] | None:
    key = _key(user_id, session_id)
    record = _read(key)
    if record is None:
        return None
    messages = record["messages"]
    revised = {
        **messages[index], "text": mask_chat_secrets(text), "turn_id": turn_id,
        "created_at": prompt_time, "prompt_time": prompt_time,
    }
    record["messages"] = [*messages[:index], revised]
    record["updated_at"] = prompt_time
    _write(key, record)
    return record


@_serialized_write
def rename_conversation(user_id: str, session_id: str, title: str) -> dict[str, Any] | None:
    clean_title = mask_chat_secrets(title).strip().replace("\n", " ")[:120]
    if not clean_title:
        raise ValueError("Conversation title must not be empty.")
    key = _key(user_id, session_id)
    record = _read(key)
    if record is None:
        return None
    record["title"] = clean_title
    record["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write(key, record)
    return {
        "session_id": record["session_id"],
        "title": record["title"],
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "message_count": len(record.get("messages", [])),
    }


@_serialized_write
def delete_conversation(user_id: str, session_id: str) -> bool:
    key = _key(user_id, session_id)
    existing = _read(key)
    if existing is None:
        return False
    get_s3_client().delete_object(Bucket=get_bucket(), Key=key)
    return True


def search_conversations(user_id: str, query: str) -> list[dict[str, Any]]:
    needle = query.strip().lower()
    if not needle:
        return list_conversations(user_id)
    prefix = f"users/{UUID(user_id)}/conversations/"
    paginator = get_s3_client().get_paginator("list_objects_v2")
    matches = []
    for page in paginator.paginate(Bucket=get_bucket(), Prefix=prefix):
        for item in page.get("Contents", []):
            record = _read(item["Key"])
            if not record:
                continue
            title = record.get("title") or "Conversation"
            matching_messages = [
                msg for msg in record.get("messages", []) if needle in str(msg.get("text", "")).lower()
            ]
            if needle in title.lower() or matching_messages:
                matches.append(
                    {
                        "session_id": record["session_id"],
                        "title": title,
                        "created_at": record.get("created_at"),
                        "updated_at": record.get("updated_at"),
                        "message_count": len(record.get("messages", [])),
                        "match_count": len(matching_messages),
                        "snippet": (matching_messages[0]["text"][:160] if matching_messages else title),
                    }
                )
    return sorted(matches, key=lambda item: item.get("updated_at") or "", reverse=True)
