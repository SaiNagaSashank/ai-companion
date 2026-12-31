import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from uuid import UUID, uuid4, uuid5
from typing import Annotated, Any, Literal
from collections.abc import AsyncIterator
from weakref import WeakValueDictionary

from app.config import get_settings
import cognee
from cognee.api.v1.users.routers import get_auth_router, get_register_router
from cognee.base_config import get_base_config
from cognee.infrastructure.databases.relational import get_relational_engine
from cognee.modules.users.get_fastapi_users import get_fastapi_users
from cognee.modules.users.models import User as CogneeUser
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from strands.types.content import Messages
from strands.types.exceptions import MaxTokensReachedException

from app.agent import AgentConfigurationError, clear_conversation, format_user_prompt, reply, transcript_history
from app.memory.automatic import (
    chat_was_deleted,
    enqueue_turn,
    initialize_queue,
    mark_chat_deleted,
    memory_job_lock,
    process_graph_jobs,
    process_memory_jobs,
    restore_session_turns,
)
from app.memory.conversation import forget_conversation_memories
from app.memory.personalization import answer_sources, find_feedback_entry, learn_rating, personalization_lock, rebuild_without_session
from app.memory.recaps import finish_session, invalidate_recap, process_session_recaps, seed_saved_recaps
from app.memory.session import forget_session
from app.routers import memory_router, sources_router
from app.secret_masking import SECRET_PLACEHOLDER, mask_chat_secrets
from app.storage.conversations import (
    append_message,
    completed_turns,
    delete_conversation,
    list_conversations,
    load_conversation,
    rename_conversation,
    replace_conversation_prompt,
    save_transcript,
    save_answer_rating,
    search_conversations,
)
from app.storage.documents import list_documents


settings = get_settings()
logger = logging.getLogger(__name__)
_conversation_locks: WeakValueDictionary[tuple[UUID, UUID], asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        await cognee.run_migrations()
    except Exception:
        await get_relational_engine().create_database()
        await cognee.run_migrations()
    await run_in_threadpool(initialize_queue)
    workers = [
        asyncio.create_task(process_memory_jobs()), asyncio.create_task(process_graph_jobs()),
        asyncio.create_task(process_session_recaps()),
    ]
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


app = FastAPI(
    title="AI Companion API",
    version="0.1.0",
    description="Local API for the AI companion application.",
    lifespan=lifespan,
)

current_active_user = get_fastapi_users().current_user(active=True)
app.include_router(get_auth_router(), prefix="/api/auth", tags=["authentication"])
app.include_router(get_register_router(), prefix="/api/auth", tags=["authentication"])


@app.get("/api/account", tags=["authentication"])
async def get_companion_account(user: CogneeUser = Depends(current_active_user)) -> dict[str, str]:
    return {"id": str(user.id), "email": user.email}
app.include_router(memory_router.router)
app.include_router(sources_router.router)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    session_id: UUID | None = None
    attachments: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(default_factory=list, max_length=10)
    attachments_indexed: bool = False
    library_document_ids: list[UUID] = Field(default_factory=list, max_length=10)


class ChatResponse(BaseModel):
    reply: str
    session_id: UUID
    history_saved: bool
    session_memory_saved: bool
    memory_update_queued: bool
    turn_id: UUID | None = None
    can_rate: bool = False
    user_message: str | None = None


class AnswerRating(BaseModel):
    score: Literal[1, 5]


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=20_000)


class ConversationImportRequest(BaseModel):
    messages: list[ConversationMessage] = Field(min_length=1, max_length=200)


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class MessageEditRequest(BaseModel):
    index: int = Field(ge=0)
    original: str = Field(max_length=20_000)
    message: str = Field(min_length=1, max_length=20_000)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5175",
        "http://127.0.0.1:5175",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/chat/status", tags=["chat"])
def chat_status() -> dict[str, bool]:
    return {"llm_configured": bool(settings.aws_bearer_token_bedrock and settings.bedrock_llm_model_id)}


@app.post("/api/chat", response_model=ChatResponse, tags=["chat"])
async def chat(request: ChatRequest, user: CogneeUser = Depends(current_active_user)) -> ChatResponse:
    if not request.message.strip():
        raise HTTPException(status_code=422, detail="Enter a message before sending.")
    if request.library_document_ids:
        library_ids = list(dict.fromkeys(str(item) for item in request.library_document_ids))
        if len(request.attachments) + len(library_ids) > 10:
            raise HTTPException(status_code=422, detail="Attach up to 10 files per message.")
        sources = {item["document_id"]: item for item in await sources_router.get_provenance(user)}
        if any(item not in sources for item in library_ids):
            raise HTTPException(status_code=404, detail="A selected Library file is no longer available.")
        request = request.model_copy(update={
            "attachments": [*request.attachments, *(sources[item]["filename"] for item in library_ids)],
            "attachments_indexed": (not request.attachments or request.attachments_indexed)
            and all(sources[item]["cognee_processed"] is True for item in library_ids),
        })
    session_id = request.session_id or uuid4()
    async with _conversation_locks.setdefault((user.id, session_id), asyncio.Lock()):
        if request.session_id and await run_in_threadpool(chat_was_deleted, str(user.id), str(session_id)):
            raise HTTPException(status_code=404, detail="This conversation was deleted. Start a new chat.")
        return await _reply_to_chat(request, session_id, user)


async def _reply_to_chat(
    request: ChatRequest, session_id: UUID, user: CogneeUser, *, history: Messages | None = None,
    saved_turn: tuple[str, str] | None = None,
) -> ChatResponse:
    uid, sid = str(user.id), str(session_id)
    user_message = mask_chat_secrets(request.message)
    attachments = [mask_chat_secrets(name) for name in request.attachments]
    turn_id, prompt_time = saved_turn or (str(uuid4()), datetime.now(timezone.utc).isoformat())
    history_saved = saved_turn is not None
    transcript = None
    headers = {"X-Conversation-Id": sid}
    if not history_saved:
        try:
            archive = await run_in_threadpool(
                append_message, uid, sid, "user", user_message, turn_id, attachments=attachments,
                prompt_time=prompt_time, attachments_indexed=request.attachments_indexed,
            )
            history_saved = archive is not None
            if archive is not None:
                # The last item is the new prompt, which reply() sends separately.
                transcript = archive.get("messages", [])[:-1]
        except Exception:
            logger.exception("Could not save the user message to SeaweedFS")

    prompt = format_user_prompt(user_message, attachments, request.attachments_indexed)
    sources: set[str] = set()
    capture = answer_sources.set(sources if get_base_config().personalization_enabled else None)
    try:
        if not attachments and user_message.replace(SECRET_PLACEHOLDER, "").strip() == "":
            answer = "I hid the secret from this message. If it was an active credential, change it."
            clear_conversation(sid, uid)
        else:
            answer, _ = await run_in_threadpool(reply, prompt, sid, uid, history=history, transcript=transcript)
            masked_answer = mask_chat_secrets(answer)
            if masked_answer != answer:
                clear_conversation(sid, uid)
            answer = masked_answer
        if not answer.strip():
            raise RuntimeError("The companion returned an empty reply.")
    except AgentConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error), headers=headers if history_saved else None) from None
    except Exception as error:
        logger.exception("Companion chat request failed")
        detail = (
            "The reply reached the model’s output limit before it could finish. Try a shorter request."
            if isinstance(error, MaxTokensReachedException) else "The companion could not complete this reply."
        )
        if history_saved:
            try:
                await run_in_threadpool(
                    append_message, uid, sid, "assistant", detail, turn_id, True,
                )
            except Exception:
                logger.exception("Could not save the failed reply to SeaweedFS")
        raise HTTPException(
            status_code=502, detail=detail,
            headers=headers if history_saved else None,
        ) from None
    finally:
        answer_sources.reset(capture)

    if history_saved:
        try:
            evidence = {"memory_node_ids": sorted(sources)[:120]} if sources else {}
            history_saved = await run_in_threadpool(append_message, uid, sid, "assistant", answer, turn_id, **evidence) is not None
        except Exception:
            history_saved = False
            logger.exception("Could not save the assistant message to SeaweedFS")
    memory_update_queued = False
    try:
        await run_in_threadpool(
            enqueue_turn, turn_id, uid, sid, prompt_time, user_message, answer, False,
        )
        memory_update_queued = True
    except Exception:
        logger.exception("Could not queue automatic memory for turn %s", turn_id)
    return ChatResponse(
        reply=answer, session_id=session_id, history_saved=history_saved, session_memory_saved=False,
        memory_update_queued=memory_update_queued, turn_id=UUID(turn_id), can_rate=bool(sources and history_saved),
        user_message=user_message,
    )


@app.post("/api/conversations/{session_id}/turns/{turn_id}/rating", tags=["conversations"])
async def rate_answer(
    session_id: UUID, turn_id: UUID, request: AnswerRating, user: CogneeUser = Depends(current_active_user),
) -> dict[str, int]:
    if not get_base_config().personalization_enabled:
        raise HTTPException(status_code=409, detail="Personalized memory is disabled.")
    uid, sid, tid = str(user.id), str(session_id), str(turn_id)
    async with _conversation_locks.setdefault((user.id, session_id), asyncio.Lock()), memory_job_lock(uid, sid):
        try:
            if await run_in_threadpool(chat_was_deleted, uid, sid):
                raise HTTPException(status_code=404, detail="Conversation was not found.")
            record = await run_in_threadpool(load_conversation, uid, sid)
            turn = next(((q, a) for _, q, a in completed_turns(record["messages"])
                         if a.get("turn_id") == tid), None) if record else None
            if turn is None or not turn[1].get("memory_node_ids"):
                raise HTTPException(status_code=404, detail="This reply has no memory sources to rate.")
            question, answer = turn
            if answer.get("feedback_score") == request.score:
                return {"score": request.score}
            if answer.get("feedback_score") is not None:
                raise HTTPException(status_code=409, detail="You already rated this reply.")
            entry = await find_feedback_entry(user, sid, question, answer)
            if entry is None:
                raise HTTPException(status_code=409, detail="Session memory for this reply is unavailable. If you just received the reply, try again shortly.")
            if entry.feedback_score is not None and entry.feedback_score != request.score:
                raise HTTPException(status_code=409, detail="You already rated this reply.")
            async with personalization_lock(uid):
                learned = await learn_rating(user, sid, entry, answer["memory_node_ids"], request.score)
                if not learned or not await run_in_threadpool(save_answer_rating, uid, sid, tid, request.score):
                    raise RuntimeError("Could not save answer rating.")
        except HTTPException:
            raise
        except Exception:
            logger.exception("Could not save personalized answer feedback")
            raise HTTPException(status_code=503, detail="Could not save feedback. Try again.") from None
    return {"score": request.score}


@app.get("/api/conversations", tags=["conversations"])
async def get_conversations(
    search: str | None = Query(default=None),
    user: CogneeUser = Depends(current_active_user),
) -> list[dict[str, Any]]:
    try:
        if search and search.strip():
            return await run_in_threadpool(search_conversations, str(user.id), search.strip())
        conversations = await run_in_threadpool(list_conversations, str(user.id))
    except Exception:
        logger.exception("Could not list conversations from SeaweedFS")
        raise HTTPException(status_code=503, detail="Conversation history is unavailable. Check SeaweedFS.") from None
    try:
        await run_in_threadpool(seed_saved_recaps, str(user.id), conversations)
    except Exception:
        logger.exception("Could not queue episodic recaps for existing conversations")
    return conversations


@app.post("/api/conversations/{session_id}/end", status_code=204, response_class=Response, tags=["conversations"])
async def end_conversation(session_id: UUID, user: CogneeUser = Depends(current_active_user)) -> Response:
    await run_in_threadpool(finish_session, str(user.id), str(session_id))
    return Response(status_code=204)


@app.patch("/api/conversations/{session_id}", tags=["conversations"])
async def patch_conversation(
    session_id: UUID,
    request: ConversationRenameRequest,
    user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    try:
        updated = await run_in_threadpool(rename_conversation, str(user.id), str(session_id), request.title)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except Exception:
        logger.exception("Could not rename conversation in SeaweedFS")
        raise HTTPException(status_code=503, detail="Conversation history is unavailable. Check SeaweedFS.") from None
    if updated is None:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return updated


@app.delete("/api/conversations/{session_id}", tags=["conversations"])
async def remove_conversation(
    session_id: UUID,
    confirm: bool = Query(default=False),
    user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    if not confirm:
        raise HTTPException(status_code=400, detail="Pass confirm=true to delete this conversation.")
    try:
        async with _conversation_locks.setdefault((user.id, session_id), asyncio.Lock()):
            uid, sid = str(user.id), str(session_id)
            if not await run_in_threadpool(delete_conversation, uid, sid):
                raise HTTPException(status_code=404, detail="Conversation was not found.")
            await run_in_threadpool(mark_chat_deleted, uid, sid)
            clear_conversation(sid, uid)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Could not delete conversation history")
        raise HTTPException(status_code=503, detail="Could not finish deleting this chat. Try again.") from None
    return {"status": "deleted", "session_id": str(session_id)}


@app.post("/api/conversations/{session_id}/edit", tags=["conversations"])
async def edit_conversation_message(
    session_id: UUID, request: MessageEditRequest, user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    edited = mask_chat_secrets(request.message.strip())
    if not edited:
        raise HTTPException(status_code=422, detail="Enter a message before saving.")
    if not settings.aws_bearer_token_bedrock or not settings.bedrock_llm_model_id:
        raise HTTPException(status_code=503, detail="The chat model is unavailable.")
    uid, sid = str(user.id), str(session_id)
    async with _conversation_locks.setdefault((user.id, session_id), asyncio.Lock()):
        try:
            if await run_in_threadpool(chat_was_deleted, uid, sid):
                raise HTTPException(status_code=404, detail="This conversation was deleted.")
            record = await run_in_threadpool(load_conversation, uid, sid)
            if record is None:
                raise HTTPException(status_code=404, detail="Conversation was not found.")
            messages = record["messages"]
            if request.index >= len(messages):
                raise HTTPException(status_code=409, detail="The conversation changed. Reopen it and try again.")
            target = messages[request.index]
            if target["role"] != "user" or target["text"] != mask_chat_secrets(request.original):
                raise HTTPException(status_code=409, detail="The message changed. Reopen the conversation and try again.")
            retained = messages[:request.index]
            removed_turns = {item["turn_id"] for item in messages[request.index:] if item.get("turn_id")}
            retained_turns = []
            for index, question, answer in completed_turns(retained):
                retained_turns.append((
                    question.get("turn_id") or str(uuid5(session_id, f"retained:{index}")),
                    question.get("prompt_time") or question["created_at"], question["text"], answer["text"],
                ))

            async with memory_job_lock(uid, sid):
                await forget_conversation_memories(user, sid, removed_turns)
                await run_in_threadpool(invalidate_recap, uid, sid)
                await forget_session(sid, user)
                if any(message.get("memory_node_ids") for message in messages[request.index:]):
                    async with personalization_lock(uid):
                        await rebuild_without_session(user, sid)
                await run_in_threadpool(restore_session_turns, uid, sid, retained_turns)
                turn_id, prompt_time = str(uuid4()), datetime.now(timezone.utc).isoformat()
                saved = await run_in_threadpool(
                    replace_conversation_prompt, uid, sid, request.index, edited, turn_id, prompt_time,
                )
                if saved is None:
                    raise HTTPException(status_code=404, detail="Conversation was not found.")
                clear_conversation(sid, uid)
                response = await _reply_to_chat(
                    ChatRequest(
                        message=edited, session_id=session_id, attachments=target.get("attachments", []),
                        attachments_indexed=target.get("attachments_indexed", False),
                    ), session_id, user, history=transcript_history(retained), saved_turn=(turn_id, prompt_time),
                )
            updated = await run_in_threadpool(load_conversation, uid, sid)
            return {**response.model_dump(mode="json"), "conversation": updated}
        except HTTPException:
            raise
        except Exception:
            logger.exception("Could not edit conversation and refresh its memory")
            raise HTTPException(status_code=503, detail="Could not finish editing this chat. Try again.") from None


@app.get("/api/conversations/{session_id}", tags=["conversations"])
async def get_conversation(
    session_id: UUID,
    user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    try:
        record = await run_in_threadpool(load_conversation, str(user.id), str(session_id))
    except Exception:
        logger.exception("Could not load a conversation from SeaweedFS")
        raise HTTPException(status_code=503, detail="Conversation history is unavailable. Check SeaweedFS.") from None
    if record is None:
        raise HTTPException(status_code=404, detail="Conversation was not found.")
    return record


@app.post("/api/conversations/import", tags=["conversations"])
async def import_conversation(
    request: ConversationImportRequest,
    user: CogneeUser = Depends(current_active_user),
) -> dict[str, str]:
    session_id = uuid4()
    transcript = [message.model_dump() for message in request.messages]
    try:
        await run_in_threadpool(save_transcript, str(user.id), str(session_id), transcript)
    except Exception:
        logger.exception("Could not import the in-memory conversation to SeaweedFS")
        raise HTTPException(status_code=503, detail="Conversation history is unavailable. Check SeaweedFS.") from None
    return {"session_id": str(session_id)}


@app.get("/api/documents", tags=["documents"])
async def get_documents(user: CogneeUser = Depends(current_active_user)) -> list[dict[str, Any]]:
    try:
        return await run_in_threadpool(list_documents, str(user.id))
    except Exception:
        logger.exception("Could not list documents from SeaweedFS")
        raise HTTPException(status_code=503, detail="Uploaded files are unavailable. Check SeaweedFS.") from None


@app.post("/api/documents/upload", tags=["documents"])
async def upload_documents(
    files: list[UploadFile] = File(...),
    process_with_cognee: bool = Form(default=True),
    user: CogneeUser = Depends(current_active_user),
) -> dict[str, Any]:
    return await sources_router.ingest_uploads(
        files, user, source_type="chat_upload", process=process_with_cognee, deduplicate=True,
    )
