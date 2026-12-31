"""Regression checks for the reduced workspace and its storage boundaries."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID, uuid4, uuid5

from botocore.exceptions import ClientError
from fastapi import UploadFile
from fastapi.testclient import TestClient
from strands.types.exceptions import MaxTokensReachedException

from app import agent, cognee_service, cognee_tools, main
from app.memory import automatic, common, conversation, overview, personalization, recaps
from app.routers import sources_router
from app.services import ingestion
from app.secret_masking import SECRET_PLACEHOLDER, mask_chat_secrets
from app.storage import conversations
from app.storage.documents import clean_filename, compute_sha256, validate_document


class DocumentSecurityAndValidationTests(unittest.TestCase):
    def test_uploaded_sources_include_legacy_library_files_and_exclude_stale_tracking(self):
        user = SimpleNamespace(id=uuid4())
        known_id, legacy_id, missing_id = (str(uuid4()) for _ in range(3))
        files = [
            {"id": known_id, "filename": "indexed.md", "size": 123, "uploaded_at": None},
            {"id": legacy_id, "filename": "legacy.pdf", "size": 456, "uploaded_at": "2026-12-29T00:00:00+00:00"},
        ]
        tracking = [
            {"document_id": known_id, "cognee_processed": True, "source_type": "chat_upload"},
            {"document_id": missing_id, "cognee_processed": True},
        ]
        main.app.dependency_overrides[sources_router.current_active_user] = lambda: user
        try:
            with patch.object(sources_router, "list_documents", return_value=files) as originals, patch.object(
                sources_router, "list_provenance", return_value=tracking,
            ) as provenance:
                response = TestClient(main.app).get("/api/sources/provenance")
                self.assertEqual(response.status_code, 200)
                indexed, legacy = response.json()
                self.assertEqual(indexed["document_id"], known_id)
                self.assertIs(indexed["cognee_processed"], True)
                self.assertEqual(legacy["document_id"], legacy_id)
                self.assertEqual(legacy["filename"], "legacy.pdf")
                self.assertEqual(legacy["ingested_at"], files[1]["uploaded_at"])
                self.assertIsNone(legacy["cognee_processed"])
                originals.assert_called_once_with(str(user.id))
                provenance.assert_called_once_with(str(user.id))
        finally:
            main.app.dependency_overrides.pop(sources_router.current_active_user)

    def test_clean_filename_strips_path_traversal(self) -> None:
        self.assertEqual(clean_filename("../../etc/passwd"), "passwd")
        self.assertEqual(clean_filename("C:\\Users\\test\\notes.md"), "notes.md")
        self.assertEqual(clean_filename(".."), "document")

    def test_validate_document_accepts_supported_extensions(self) -> None:
        self.assertEqual(validate_document("report.pdf", b"%PDF-1.4"), "report.pdf")
        self.assertEqual(validate_document("notes.md", b"# Hello"), "notes.md")

    def test_validate_document_rejects_unsupported_and_empty(self) -> None:
        with self.assertRaises(ValueError):
            validate_document("malware.exe", b"MZ")
        with self.assertRaises(ValueError):
            validate_document("empty.txt", b"")

    def test_sha256_is_deterministic(self) -> None:
        self.assertEqual(compute_sha256(b"cognee"), compute_sha256(b"cognee"))
        self.assertNotEqual(compute_sha256(b"cognee"), compute_sha256(b"cognee2"))


class RecallTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_recall_times_out_and_later_tools_share_the_deadline(self):
        started = asyncio.Event()

        async def slow_lookup():
            started.set()
            await asyncio.Future()

        token = cognee_tools.recall_deadline.set(cognee_tools.monotonic() + 0.05)
        try:
            result = await cognee_tools.retrieve_context(slow_lookup)
            self.assertTrue(started.is_set())
            self.assertEqual(json.loads(result)["status"], "temporarily_unavailable")
            next_lookup = AsyncMock()
            result = await cognee_tools.retrieve_context(next_lookup)
            self.assertEqual(json.loads(result)["status"], "temporarily_unavailable")
            next_lookup.assert_not_awaited()
        finally:
            cognee_tools.recall_deadline.reset(token)


class ConversationTests(unittest.TestCase):
    def test_secret_only_chat_is_masked_before_transcript_or_memory_and_skips_model(self):
        user = SimpleNamespace(id=uuid4())
        session = str(uuid4())
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with patch.object(main, "append_message", return_value={}) as save, patch.object(
                main, "reply",
            ) as model, patch.object(main, "chat_was_deleted", return_value=False), patch.object(
                main, "enqueue_turn",
            ) as queue:
                response = TestClient(main.app).post("/api/chat", json={
                    "message": "My account password for the demo is ExampleOnly42!",
                    "session_id": session,
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["user_message"], SECRET_PLACEHOLDER)
                model.assert_not_called()
                self.assertEqual(save.call_args_list[0].args[3], SECRET_PLACEHOLDER)
                self.assertEqual(queue.call_args.args[4], SECRET_PLACEHOLDER)
        finally:
            main.app.dependency_overrides.pop(main.current_active_user)

    def test_saved_transcript_masks_legacy_messages_and_automatically_derived_titles(self):
        user, session = str(uuid4()), str(uuid4())
        message = "My account password for the demo is ExampleOnly42!\nPlease keep the project note."
        raw_record = {"title": message.replace("\n", " ")[:72], "messages": [{"role": "user", "text": message}]}
        storage = Mock()
        storage.get_object.return_value = {"Body": BytesIO(json.dumps(raw_record).encode("utf-8"))}
        with patch.object(conversations, "get_s3_client", return_value=storage), patch.object(
            conversations, "get_bucket", return_value="test",
        ):
            restored = conversations.load_conversation(user, session)
        self.assertEqual(restored["title"], f"{SECRET_PLACEHOLDER} Please keep the project note.")
        self.assertEqual(restored["messages"][0]["text"], f"{SECRET_PLACEHOLDER}\nPlease keep the project note.")
        self.assertEqual(mask_chat_secrets("Can you explain password managers?"), "Can you explain password managers?")
        self.assertEqual(mask_chat_secrets('{"password": "ExampleOnly42!"}'), SECRET_PLACEHOLDER)

    def test_output_limit_continues_the_same_turn_and_keeps_visible_text(self):
        session, user = str(uuid4()), str(uuid4())
        model = Mock()
        model.messages = [{"role": "assistant", "content": [
            {"reasoningContent": {"reasoningText": {"text": "Internal draft"}}},
            {"text": "Start with purchasing."},
            {"text": "The selected tool search's tool use was incomplete due to maximum token limits being reached."},
        ]}]
        model.side_effect = [MaxTokensReachedException("Output limit"), "Then practice invoice matching."]
        with patch.object(agent, "_make_agent", return_value=model):
            text, resumed_id = agent.reply("Help me learn SAP", session, user, transcript=[])
        self.assertEqual(text, "Start with purchasing.\n\nThen practice invoice matching.")
        self.assertEqual(resumed_id, session)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(model.call_args_list[0].args, ("Help me learn SAP",))
        self.assertIn("remaining text", model.call_args_list[1].args[0])
        self.assertNotIn(f"{user}:{session}", agent._sessions)

    def test_second_output_limit_returns_labeled_partial_reply(self):
        session, user = str(uuid4()), str(uuid4())
        model = Mock()
        model.messages = []

        def stream(_prompt):
            model.messages.append({"role": "assistant", "content": [{"text": f"Part {len(model.messages) + 1}"}]})
            raise MaxTokensReachedException("Output limit")

        model.side_effect = stream
        with patch.object(agent, "_make_agent", return_value=model):
            text, _ = agent.reply("Help me learn SAP", session, user, transcript=[])
        self.assertEqual(text, "Part 1\n\nPart 2\n\n_This reply reached the output limit._")
        self.assertEqual(model.call_count, 2)

    def test_feedback_only_uses_the_signed_in_users_saved_turn(self):
        user = SimpleNamespace(id=uuid4())
        session, turn, node = (str(uuid4()) for _ in range(3))
        record = {"messages": [
            {"role": "user", "turn_id": turn, "text": "Question"},
            {"role": "assistant", "turn_id": turn, "text": "Answer", "memory_node_ids": [node]},
        ]}
        entry = SimpleNamespace(qa_id="qa", feedback_score=None)
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with patch.object(main, "get_base_config", return_value=SimpleNamespace(personalization_enabled=True)), patch.object(
                main, "chat_was_deleted", return_value=False,
            ), patch.object(main, "load_conversation", side_effect=[None, record]) as load, patch.object(
                main, "find_feedback_entry", new_callable=AsyncMock, return_value=entry,
            ), patch.object(main, "learn_rating", new_callable=AsyncMock, return_value=True) as learn, patch.object(
                main, "save_answer_rating", return_value=True,
            ) as store:
                client = TestClient(main.app)
                url = f"/api/conversations/{session}/turns/{turn}/rating"
                self.assertEqual(client.post(url, json={"score": 5}).status_code, 404)
                learn.assert_not_awaited()
                response = client.post(url, json={"score": 5})
                self.assertEqual(response.json(), {"score": 5})
                load.assert_called_with(str(user.id), session)
                learn.assert_awaited_once_with(user, session, entry, [node], 5)
                store.assert_called_once_with(str(user.id), session, turn, 5)
        finally:
            main.app.dependency_overrides.pop(main.current_active_user)

    def test_parallel_renames_and_appends_keep_messages_and_deleted_turn_stays_deleted(self):
        objects = {}
        client = Mock()

        def get_object(**request):
            key = request["Key"]
            if key not in objects:
                raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
            return {"Body": BytesIO(objects[key])}

        client.get_object.side_effect = get_object
        client.put_object.side_effect = lambda **request: objects.update({request["Key"]: request["Body"]})
        client.delete_object.side_effect = lambda **request: objects.pop(request["Key"])
        user, session = str(uuid4()), str(uuid4())
        with TemporaryDirectory() as temp, patch.object(conversations, "_lock_directory", Path(temp)), patch.object(
            conversations, "get_s3_client", return_value=client,
        ), patch.object(
            conversations, "get_bucket", return_value="test",
        ):
            conversations.append_message(user, session, "user", "First", "first")
            with ThreadPoolExecutor(max_workers=8) as pool:
                writes = [pool.submit(conversations.append_message, user, session, "user", str(i)) for i in range(30)]
                writes.append(pool.submit(conversations.rename_conversation, user, session, "Renamed"))
                for write in writes:
                    write.result()
            conversations.append_message(user, session, "assistant", "Reply", "first")
            record = conversations.load_conversation(user, session)
            self.assertEqual(record["title"], "Renamed")
            self.assertEqual(len(record["messages"]), 32)
            self.assertEqual(record["messages"][1]["text"], "Reply")
            self.assertTrue(conversations.delete_conversation(user, session))
            self.assertIsNone(conversations.append_message(user, session, "assistant", "Late reply", "first"))
            self.assertIsNone(conversations.load_conversation(user, session))

    def test_retired_routes_are_absent_and_folder_api_requires_uploads(self):
        client = TestClient(main.app)
        routes = client.get("/openapi.json").json()["paths"]
        for prefix in ("/api/datasets", "/api/graph", "/api/ops", "/api/health"):
            self.assertFalse(any(route.startswith(prefix) for route in routes))
        main.app.dependency_overrides[sources_router.current_active_user] = lambda: SimpleNamespace(id=uuid4())
        try:
            response = client.post("/api/sources/ingest-folder", json={"folder_path": "unused"})
            self.assertEqual(response.status_code, 422)
        finally:
            main.app.dependency_overrides.pop(sources_router.current_active_user)

    def test_folder_upload_rejects_a_changed_browser_account(self):
        user = SimpleNamespace(id=uuid4())
        main.app.dependency_overrides[sources_router.current_active_user] = lambda: user
        try:
            with patch.object(sources_router, "ingest_uploads", new_callable=AsyncMock, return_value={}) as ingest:
                client = TestClient(main.app)
                files = {"files": ("notes.txt", b"Folder contents", "text/plain")}
                mismatch = client.post("/api/sources/ingest-folder", files=files, headers={"X-Source-Account": str(uuid4())})
                self.assertEqual(mismatch.status_code, 403)
                ingest.assert_not_awaited()
                match = client.post("/api/sources/ingest-folder", files=files, headers={"X-Source-Account": str(user.id)})
                self.assertEqual(match.status_code, 200)
                ingest.assert_awaited_once()
        finally:
            main.app.dependency_overrides.pop(sources_router.current_active_user)

    def test_chat_autosaves_transcript_and_queues_scoped_session_turn(self):
        user = SimpleNamespace(id=uuid4())
        session = uuid4()
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with patch.object(main, "append_message", return_value={}) as append, patch.object(
                main, "reply", return_value=("Answer", str(session)),
            ) as reply, patch.object(
                main, "enqueue_turn",
            ) as queue, patch.object(main, "chat_was_deleted", return_value=False):
                response = TestClient(main.app).post("/api/chat", json={
                    "session_id": str(session), "message": "Question", "attachments": ["notes.txt"],
                    "attachments_indexed": True,
                })
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()["history_saved"])
                self.assertFalse(response.json()["session_memory_saved"])
                question, answer = append.call_args_list
                self.assertEqual(question.args[:4], (str(user.id), str(session), "user", "Question"))
                self.assertEqual(question.kwargs["attachments"], ["notes.txt"])
                self.assertEqual(answer.args[:4], (str(user.id), str(session), "assistant", "Answer"))
                self.assertEqual(question.args[4], answer.args[4])
                self.assertIn("notes.txt", reply.call_args.args[0])
                queued = queue.call_args.args
                self.assertEqual(queued[:3], (question.args[4], str(user.id), str(session)))
                self.assertEqual(queued[4:], ("Question", "Answer", False))
                self.assertTrue(response.json()["memory_update_queued"])
        finally:
            main.app.dependency_overrides.pop(main.current_active_user)

    def test_chat_rebuilds_model_history_from_saved_turns_after_cache_loss(self):
        user = SimpleNamespace(id=uuid4())
        session = str(uuid4())
        uid = str(user.id)
        objects = {}
        storage = Mock()
        storage.get_object.side_effect = lambda **request: {"Body": BytesIO(objects[request["Key"]])}
        storage.put_object.side_effect = lambda **request: objects.update({request["Key"]: request["Body"]})
        model = Mock(return_value="Follow-up reply")
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with TemporaryDirectory() as temp, patch.object(conversations, "_lock_directory", Path(temp)), patch.object(
                conversations, "get_s3_client", return_value=storage,
            ), patch.object(conversations, "get_bucket", return_value="test"), patch.object(
                main, "chat_was_deleted", return_value=False,
            ), patch.object(main, "enqueue_turn"), patch.object(agent, "_make_agent", return_value=model) as create_agent:
                conversations.save_transcript(uid, session, [
                    {"role": "user", "text": "The project is Cedar."},
                    {"role": "assistant", "text": "Got it."},
                ])
                conversations.append_message(uid, session, "user", "Check the notes.", "attached",
                                             attachments=["notes.md"], attachments_indexed=True)
                conversations.append_message(uid, session, "assistant", "I've checked them.", "attached")
                conversations.append_message(uid, session, "user", "Failed question", "failed")
                conversations.append_message(uid, session, "assistant", "Server error", "failed", failed=True)
                conversations.append_message(uid, session, "user", "Interrupted question", "pending")

                client = TestClient(main.app)
                response = client.post("/api/chat", json={"session_id": session, "message": "What is its name?"})
                self.assertEqual(response.status_code, 200)
                create_agent.assert_called_once()
                created_session, created_user, history = create_agent.call_args.args
                self.assertEqual((created_session, created_user), (session, uid))
                self.assertEqual([item["role"] for item in history], ["user", "assistant", "user", "assistant"])
                texts = [item["content"][0]["text"] for item in history]
                self.assertEqual(texts[:2], ["The project is Cedar.", "Got it."])
                self.assertIn("notes.md", texts[2])
                self.assertEqual(texts[3], "I've checked them.")
                model.assert_called_once_with("What is its name?")

                response = client.post("/api/chat", json={"session_id": session, "message": "Still here?"})
                self.assertEqual(response.status_code, 200)
                create_agent.assert_called_once()

                agent.clear_conversation(session, uid)
                response = client.post("/api/chat", json={"session_id": session, "message": "Continue."})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(create_agent.call_count, 2)
                history = create_agent.call_args.args[2]
                self.assertEqual([item["content"][0]["text"] for item in history[-4:]], [
                    "What is its name?", "Follow-up reply", "Still here?", "Follow-up reply",
                ])
        finally:
            agent.clear_conversation(session, uid)
            main.app.dependency_overrides.pop(main.current_active_user)

    def test_edit_rewinds_only_removed_turns_and_regenerates_with_retained_context(self):
        user = SimpleNamespace(id=uuid4())
        session = uuid4()
        stamp = "2026-01-01T12:00:00+00:00"
        messages = [
            {"role": "user", "text": "Keep", "turn_id": "kept", "created_at": stamp},
            {"role": "assistant", "text": "Kept reply", "turn_id": "kept"},
            {"role": "user", "text": "Change", "turn_id": "removed", "attachments": ["notes.pdf"]},
            {"role": "assistant", "text": "Old reply", "turn_id": "removed"},
        ]
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with patch.object(main, "settings", SimpleNamespace(aws_bearer_token_bedrock=True, bedrock_llm_model_id=True)), patch.object(
                main, "chat_was_deleted", return_value=False,
            ), patch.object(main, "load_conversation", return_value={"messages": messages}), patch.object(
                main, "forget_conversation_memories", new_callable=AsyncMock,
            ) as forget, patch.object(main, "invalidate_recap"), patch.object(main, "forget_session", new_callable=AsyncMock), patch.object(
                main, "restore_session_turns",
            ) as restore, patch.object(main, "replace_conversation_prompt", return_value={"messages": []}) as replace, patch.object(
                main, "clear_conversation",
            ), patch.object(main, "_reply_to_chat", new_callable=AsyncMock, return_value=main.ChatResponse(
                reply="New reply", session_id=session, history_saved=True,
                session_memory_saved=True, memory_update_queued=True,
            )) as regenerate:
                response = TestClient(main.app).post(f"/api/conversations/{session}/edit", json={
                    "index": 2, "original": "Change", "message": "Edited",
                })
                self.assertEqual(response.status_code, 200)
                forget.assert_awaited_once_with(user, str(session), {"removed"})
                restore.assert_called_once_with(str(user.id), str(session), [("kept", stamp, "Keep", "Kept reply")])
                self.assertEqual(replace.call_args.args[:4], (str(user.id), str(session), 2, "Edited"))
                self.assertEqual(regenerate.call_args.args[0].attachments, ["notes.pdf"])
                self.assertEqual(regenerate.call_args.kwargs["history"][1]["content"], [{"text": "Kept reply"}])
                self.assertEqual(regenerate.call_args.kwargs["saved_turn"], replace.call_args.args[4:])
        finally:
            main.app.dependency_overrides.pop(main.current_active_user)

    def test_deleted_conversation_keeps_memory_and_rejects_stale_chat_requests(self):
        user = SimpleNamespace(id=uuid4())
        session_id = str(uuid4())
        main.app.dependency_overrides[main.current_active_user] = lambda: user
        try:
            with TemporaryDirectory() as temp, patch.object(automatic, "QUEUE_PATH", Path(temp) / "queue.db"), patch.object(
                main, "forget_conversation_memories", new_callable=AsyncMock,
            ) as forget, patch.object(
                main, "forget_session", new_callable=AsyncMock,
            ) as cache, patch.object(main, "rebuild_without_session", new_callable=AsyncMock) as rebuild, patch.object(
                main, "delete_conversation", return_value=True,
            ) as remove:
                automatic.initialize_queue()
                automatic.enqueue_turn(str(uuid4()), str(user.id), session_id, "2027-01-01T00:00:00+00:00", "Question", "Answer", False)
                client = TestClient(main.app)
                deleted = client.delete(f"/api/conversations/{session_id}?confirm=true")
                self.assertEqual(deleted.status_code, 200)
                remove.assert_called_once_with(str(user.id), session_id)
                self.assertEqual(automatic.pending_jobs(str(user.id)), 0)
                forget.assert_not_awaited()
                cache.assert_not_awaited()
                rebuild.assert_not_awaited()
                stale = client.post("/api/chat", json={"session_id": session_id, "message": "Late message"})
                self.assertEqual(stale.status_code, 404)
        finally:
            main.app.dependency_overrides.pop(main.current_active_user)


class MemoryAndIngestionTests(unittest.IsolatedAsyncioTestCase):
    async def test_knowledge_capture_credits_only_nodes_returned_to_this_answer(self):
        node = str(uuid4())
        user = SimpleNamespace(id=uuid4())
        collected = set()
        token = personalization.answer_sources.set(collected)
        try:
            with patch.object(cognee_service.cognee, "search", new_callable=AsyncMock, return_value=[{
                "text_result": ["A grounded answer"],
                "objects_result": {"entities": [{"id": node}]},
                "context_result": "Internal search context",
            }]) as search:
                result = await cognee_service.search_dataset("Give me an overview", common.MEMORY_DATASET, "AUTO", 8, user)
                self.assertEqual(collected, {node})
                self.assertIs(search.await_args.kwargs["user"], user)
                self.assertEqual(result["results"], [{"search_result": ["A grounded answer"]}])
        finally:
            personalization.answer_sources.reset(token)

    async def test_rating_updates_the_owners_dataset_and_never_global_weights(self):
        user, dataset = SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())
        session, other_session, qa, node = (str(uuid4()) for _ in range(4))
        manager = SimpleNamespace(
            update_qa=AsyncMock(return_value=True), list_session_ids=AsyncMock(return_value=[session, other_session]),
        )
        with patch.object(personalization, "get_session_manager", return_value=manager), patch.object(
            personalization, "get_datasets_by_name", new_callable=AsyncMock, return_value=[dataset],
        ) as datasets, patch.object(personalization, "add_feedback", new_callable=AsyncMock, return_value=True) as feedback, patch.object(
            personalization, "update_user_preferences", new_callable=AsyncMock,
        ) as improve:
            self.assertTrue(await personalization.learn_rating(user, session, SimpleNamespace(qa_id=qa), [node], 5))
            datasets.assert_awaited_once_with(common.MEMORY_DATASET, user.id)
            manager.update_qa.assert_awaited_once_with(
                user_id=str(user.id), session_id=session, qa_id=qa, used_graph_element_ids={"node_ids": [node]},
            )
            feedback.assert_awaited_once_with(session_id=session, qa_id=qa, feedback_score=5, user=user)
            improve.assert_awaited_once_with(session_ids=[session, other_session], dataset=dataset.id, user=user)

    async def test_project_context_uses_supported_retrievers_and_keeps_exact_and_count_search(self):
        user = SimpleNamespace(id=uuid4())
        queries = {
            "What is the overall plan for the SAP project?": "HYBRID_COMPLETION",
            "How are the monitoring domains related? And what depends on the database?": "HYBRID_COMPLETION_DECOMPOSITION",
            "How many monitoring domains are there?": "BROAD",
            'Find the exact filename "project_documentation.md"': "CHUNKS_LEXICAL",
        }
        with patch.object(cognee_service.cognee, "search", new_callable=AsyncMock, return_value=[]) as search:
            for query, expected in queries.items():
                with self.subTest(query=query):
                    result = await cognee_service.search_dataset(query, common.MEMORY_DATASET, "AUTO", 8, user)
                    self.assertEqual(result["strategy"], expected)
                    kwargs = search.await_args.kwargs
                    self.assertEqual(kwargs["datasets"], [common.MEMORY_DATASET])
                    self.assertIs(kwargs["user"], user)
                    if expected.startswith("HYBRID_COMPLETION"):
                        self.assertTrue(kwargs["retriever_specific_config"]["include_global_context_index"])
                    else:
                        self.assertNotIn("retriever_specific_config", kwargs)

    async def test_permanent_recall_requests_global_context_for_the_signed_in_user(self):
        user = SimpleNamespace(id=uuid4())
        with patch.object(common, "ensure_memory_dataset", new_callable=AsyncMock), patch.object(
            common.cognee, "recall", new_callable=AsyncMock, return_value=[],
        ) as recall:
            await common.recall_permanent("What have we decided?", common.MEMORY_DATASET, user)
            recall.assert_awaited_once_with(
                "What have we decided?", datasets=[common.MEMORY_DATASET], top_k=8, user=user,
                retriever_specific_config={"include_global_context_index": True},
            )

    async def test_one_recap_job_per_session_tracks_new_turns_and_end(self):
        user = SimpleNamespace(id=uuid4(), is_active=True)
        uid, session_id = str(user.id), str(uuid4())
        with TemporaryDirectory() as temp, patch.object(automatic, "QUEUE_PATH", Path(temp) / "queue.db"), patch.object(
            recaps, "get_user", new_callable=AsyncMock, return_value=user,
        ), patch.object(recaps, "_summarize", new_callable=AsyncMock, side_effect=["Reviewed SAP monitoring.", "Reviewed SAP monitoring and chose a test."]) as summarize, patch.object(
            recaps, "_store_recap", new_callable=AsyncMock,
        ) as store:
            automatic.initialize_queue()
            for question in ("Review the SAP project", "Summarize it in two lines"):
                automatic.enqueue_turn(str(uuid4()), uid, session_id, "2026-12-30T01:00:00+00:00", question, "Reply", True)
            self.assertEqual(recaps._read_recap(uid, session_id)["version"], 2)
            self.assertIsNone(recaps._next_recap())
            recaps.finish_session(str(uuid4()), session_id)
            self.assertIsNone(recaps._next_recap())
            recaps.finish_session(uid, session_id)
            await recaps._process_recap(uid, session_id)
            await recaps._process_recap(uid, session_id)
            summarize.assert_awaited_once_with(user, session_id)
            store.assert_awaited_once_with(user, session_id, "Reviewed SAP monitoring.")
            automatic.enqueue_turn(str(uuid4()), uid, session_id, "2026-12-30T01:01:00+00:00", "What should we test?", "Reply", True)
            recaps.finish_session(uid, session_id)
            await recaps._process_recap(uid, session_id)
            store.assert_awaited_with(user, session_id, "Reviewed SAP monitoring and chose a test.")
            self.assertEqual(recaps._read_recap(uid, session_id)["completed_version"], 3)

    async def test_recap_is_episodic_and_updates_the_same_cognee_document(self):
        user = SimpleNamespace(id=uuid4())
        session_id = str(uuid4())
        dataset = SimpleNamespace(id=uuid4())
        recap_id = uuid5(UUID(session_id), "companion:session-recap")
        with patch.object(recaps, "ensure_memory_dataset", new_callable=AsyncMock), patch.object(
            recaps, "get_datasets_by_name", new_callable=AsyncMock, return_value=[dataset],
        ), patch.object(recaps.cognee.datasets, "list_data", new_callable=AsyncMock, side_effect=[[], [SimpleNamespace(id=recap_id, owner_id=user.id)]]), patch.object(
            recaps.cognee, "remember", new_callable=AsyncMock, return_value=SimpleNamespace(status="completed"),
        ) as remember, patch.object(recaps.cognee, "update", new_callable=AsyncMock, return_value={"status": "incremental"}) as update, patch.object(
            recaps, "queue_graph_improvement",
        ):
            await recaps._store_recap(user, session_id, "Reviewed monitoring.")
            await recaps._store_recap(user, session_id, "Reviewed monitoring and selected a test.")
            item = remember.call_args.args[0]
            self.assertEqual(item.data_id, recap_id)
            self.assertEqual(item.label, "companion-memory-episodic")
            self.assertEqual(item.external_metadata, {"companion_session_id": session_id, "companion_session_recap": True})
            self.assertEqual(update.call_args.args[0], recap_id)
            self.assertEqual(update.call_args.args[1].data, "Episodic event: Reviewed monitoring and selected a test.")

    async def test_same_source_can_retry_indexing_without_saving_another_original(self):
        uid, doc_id = uuid4(), str(uuid4())
        user = SimpleNamespace(id=uid)
        original = {"id": doc_id, "sha256": compute_sha256(b"example"), "object_key": "original", "size": 7}
        success = SimpleNamespace(status="PipelineRunCompleted", data_ingestion_info=[])
        with TemporaryDirectory() as temp, patch.object(ingestion, "OPS_DIR", Path(temp)), patch.object(
            ingestion, "PROVENANCE_INDEX", Path(temp) / "index.json",
        ), patch.object(sources_router, "store_document", return_value=original) as store, patch.object(
            sources_router, "ensure_memory_dataset", new_callable=AsyncMock,
        ), patch.object(sources_router.cognee, "add", new_callable=AsyncMock, return_value=success), patch.object(
            sources_router.cognee, "cognify", new_callable=AsyncMock, side_effect=[RuntimeError("test failure"), None],
        ), patch.object(sources_router, "queue_graph_improvement") as queue_graph, self.assertLogs(sources_router.logger, level="ERROR"):
            for expected in (False, True):
                response = await sources_router.ingest_uploads(
                    [UploadFile(BytesIO(b"example"), filename="notes.txt")],
                    user, source_type="folder", process=True, deduplicate=True,
                )
                self.assertEqual(response["cognee_processed"], expected)
                self.assertEqual(ingestion.list_provenance(str(uid))[0]["cognee_processed"], expected)
            store.assert_called_once()
            queue_graph.assert_called_once_with(str(uid))

    async def test_automatic_memory_retries_without_reextracting_or_duplicating_session(self):
        user = SimpleNamespace(id=uuid4(), is_active=True)
        uid, sid, turn_id = str(user.id), str(uuid4()), str(uuid4())
        submitted_at = "2026-01-01T12:00:00+00:00"
        extracted = automatic.Candidates(memories=[
            automatic.Candidate(category="semantic", text="Prefers metric units", evidence="I prefer metric units"),
            automatic.Candidate(category="episodic", text="Visited Kyoto last Friday", evidence="Visited Kyoto last Friday"),
            automatic.Candidate(category="procedural", text="Review logs every Monday", evidence="Review logs every Monday"),
            automatic.Candidate(category="general", text="Keep the blue notebook", evidence="Keep the blue notebook"),
        ])
        with TemporaryDirectory() as temp, patch.object(automatic, "QUEUE_PATH", Path(temp) / "queue.db"), patch.object(
            automatic, "get_user", new_callable=AsyncMock, return_value=user,
        ), patch.object(automatic, "get_session", new_callable=AsyncMock, return_value=[
            SimpleNamespace(prompt_time=submitted_at, question="Question", answer="Answer"),
        ]), patch.object(
            automatic, "remember_session_turn", new_callable=AsyncMock,
        ) as session_write, patch.object(automatic, "extract_memories", new_callable=AsyncMock, return_value=extracted) as extract, patch.object(
            automatic, "ensure_memory_dataset", new_callable=AsyncMock,
        ), patch.object(automatic.cognee, "remember", new_callable=AsyncMock, side_effect=[RuntimeError("test failure"), SimpleNamespace(status="completed")]) as write:
            automatic.initialize_queue()
            automatic.enqueue_turn(turn_id, uid, sid, submitted_at, "Question", "Answer", False)
            with self.assertLogs(automatic.logger, level="WARNING"):
                await automatic._process_job(turn_id)
            self.assertEqual(automatic.pending_jobs(uid), 1)
            self.assertIsNone(automatic._next_job())
            await automatic._process_job(turn_id)
            self.assertIsNone(automatic._load_job(turn_id))
            self.assertEqual(automatic.pending_jobs(uid), 1)
            extract.assert_awaited_once_with("Question")
            session_write.assert_not_awaited()
            self.assertEqual(write.await_count, 2)
            first_items = write.await_args_list[0].args[0]
            self.assertEqual(first_items, write.await_args_list[1].args[0])
            self.assertEqual([item.label for item in first_items], [
                "companion-memory-semantic", "companion-memory-episodic",
                "companion-memory-procedural", "companion-memory-general",
            ])
            self.assertEqual([item.node_set for item in first_items], [[item.label] for item in first_items])
            self.assertTrue(all(item.external_metadata == {"companion_session_id": sid, "companion_turn_id": turn_id}
                                for item in first_items))
            self.assertEqual(len({item.data_id for item in first_items}), 4)

    async def test_routine_and_general_recall_use_only_the_requested_node_set(self):
        user = SimpleNamespace(id=uuid4())
        with patch.object(common, "ensure_memory_dataset", new_callable=AsyncMock), patch.object(
            common.cognee, "recall", new_callable=AsyncMock, return_value=[],
        ) as recall:
            for category in ("procedural", "general"):
                await common.recall_permanent("What did I save?", common.MEMORY_DATASET, user, category=category)
                recall.assert_awaited_with(
                    "What did I save?", datasets=[common.MEMORY_DATASET], top_k=8, user=user,
                    query_type=common.cognee.SearchType.HYBRID_COMPLETION, scope="graph",
                    node_name=[f"companion-memory-{category}"],
                )

    async def test_forgetting_a_chat_preserves_documents_other_chats_and_unlinked_memories(self):
        user = SimpleNamespace(id=uuid4())
        other_user = uuid4()
        dataset = SimpleNamespace(name="companion", id=uuid4(), owner_id=user.id)
        sid, alternate = str(uuid4()), str(uuid4())
        linked = SimpleNamespace(id=uuid4(), owner_id=user.id, label="companion-memory-semantic",
                                 external_metadata={"companion_session_id": sid, "companion_turn_id": "turn"})
        unrelated = [
            SimpleNamespace(id=uuid4(), owner_id=user.id, label=linked.label, external_metadata=None),
            SimpleNamespace(id=uuid4(), owner_id=user.id, label=linked.label, external_metadata={"companion_session_id": alternate}),
            SimpleNamespace(id=uuid4(), owner_id=user.id, label="companion-source", external_metadata=linked.external_metadata),
            SimpleNamespace(id=uuid4(), owner_id=other_user, label=linked.label, external_metadata=linked.external_metadata),
        ]
        with patch.object(conversation.cognee.datasets, "list_datasets", new_callable=AsyncMock, return_value=[dataset]), patch.object(
            conversation.cognee.datasets, "list_data", new_callable=AsyncMock, return_value=[linked, *unrelated],
        ), patch.object(conversation.cognee, "forget", new_callable=AsyncMock) as forgot, patch.object(
            conversation, "discard_session_jobs",
        ) as discard, patch.object(conversation, "queue_graph_improvement"):
            self.assertEqual(await conversation.forget_conversation_memories(user, sid, {"other-turn"}), 0)
            self.assertEqual(await conversation.forget_conversation_memories(user, sid), 1)
            discard.assert_called_with(str(user.id), sid, None)
            forgot.assert_awaited_once_with(data_id=linked.id, dataset_id=dataset.id, reason="user_request", user=user)

    async def test_graph_improvement_batches_changes_retries_and_preserves_new_updates(self):
        user = SimpleNamespace(id=uuid4(), is_active=True)
        dataset = SimpleNamespace(name="companion", id=uuid4(), owner_id=user.id)
        shared = SimpleNamespace(name="companion", id=uuid4(), owner_id=uuid4())
        uid = str(user.id)
        clock = Mock(return_value=1000.0)
        completed = SimpleNamespace(status="completed", stage_summary=lambda: "global_context_index=completed")

        async def queue_during_improve(**kwargs):
            automatic.queue_graph_improvement(uid)
            return completed

        with TemporaryDirectory() as temp, patch.object(automatic, "QUEUE_PATH", Path(temp) / "queue.db"), patch.object(
            automatic, "time", SimpleNamespace(time=clock),
        ), patch.object(automatic, "get_user", new_callable=AsyncMock, return_value=user), patch.object(
            automatic.cognee.datasets, "list_datasets", new_callable=AsyncMock, return_value=[shared, dataset],
        ), patch.object(automatic.cognee, "improve", new_callable=AsyncMock) as improve:
            automatic.initialize_queue()
            automatic.queue_graph_improvement(uid)
            clock.return_value = 1010.0
            automatic.queue_graph_improvement(uid)
            self.assertEqual(automatic.pending_jobs(uid), 1)
            self.assertEqual(automatic.pending_jobs(str(shared.owner_id)), 0)
            self.assertIsNone(automatic._next_graph_job())

            clock.return_value = 1030.0
            first = automatic._next_graph_job()
            self.assertEqual(first["generation"], 2)
            improve.return_value = SimpleNamespace(status="errored")
            with self.assertLogs(automatic.logger, level="WARNING"):
                await automatic._improve_graph(first)
            self.assertIsNone(automatic._next_graph_job())
            self.assertEqual(automatic.pending_jobs(uid), 1)

            clock.return_value = 1060.0
            improve.side_effect = queue_during_improve
            await automatic._improve_graph(automatic._next_graph_job())
            self.assertEqual(automatic.pending_jobs(uid), 1)
            self.assertIsNone(automatic._next_graph_job())

            clock.return_value = 1090.0
            next_job = automatic._next_graph_job()
            self.assertEqual(next_job["generation"], 3)
            self.assertEqual(next_job["completed_generation"], 2)
            improve.side_effect = None
            improve.return_value = completed
            await automatic._improve_graph(next_job)
            self.assertEqual(automatic.pending_jobs(uid), 0)
            improve.assert_awaited_with(
                dataset=dataset.id, review_conflicts=True, build_global_context_index=True, user=user,
            )

    async def test_extractor_skips_credentials_and_requires_user_evidence(self):
        generated = automatic.Candidates(memories=[
            automatic.Candidate(category="semantic", text="Prefers metric units", evidence="I prefer metric units"),
            automatic.Candidate(category="semantic", text="Uses a personal server", evidence="my personal server"),
        ])
        with patch.object(automatic.LLMGateway, "acreate_structured_output", new_callable=AsyncMock, return_value=generated) as model:
            secret = await automatic.extract_memories("My API key is example-token")
            self.assertEqual(secret.memories, [])
            model.assert_not_awaited()
            facts = await automatic.extract_memories("I prefer metric units.")
            self.assertEqual([item.text for item in facts.memories], ["Prefers metric units"])

    async def test_overview_scopes_memory_to_current_user(self):
        user = SimpleNamespace(id=uuid4())
        dataset = SimpleNamespace(id=uuid4(), name="companion", owner_id=user.id)
        item = SimpleNamespace(
            id=uuid4(), owner_id=user.id, label="companion-memory-procedural", token_count=12,
            created_at=datetime.now(timezone.utc), raw_data_location="trusted",
        )
        ignored = SimpleNamespace(id=uuid4(), owner_id=uuid4())
        qa = SimpleNamespace(qa_id="note", question="Note", answer="Reply", time="2020-01-01T00:00:00Z")
        older = SimpleNamespace(qa_id="older", question="Other query", answer="Other answer", time="2019-01-01T00:00:00Z")
        manager = SimpleNamespace(is_available=True, list_session_ids=AsyncMock(return_value=["session", "older-session"]))
        with patch.object(overview, "get_session_manager", return_value=manager), patch.object(
            overview, "get_session", new_callable=AsyncMock, side_effect=[[qa], [older], [qa], [older]],
        ) as session_read, patch.object(overview.cognee.datasets, "list_datasets", new_callable=AsyncMock, return_value=[dataset]), patch.object(
            overview.cognee.datasets, "list_data", new_callable=AsyncMock, return_value=[item, ignored],
        ), patch.object(overview, "open_data_file") as read:
            read.return_value.__aenter__.return_value = BytesIO(b"Procedural instruction: Review weekly")
            result = await overview.memory_overview(user, "session")
            self.assertEqual(session_read.await_count, 2)
            self.assertTrue(all(call.kwargs["user"] is user for call in session_read.await_args_list))
            self.assertEqual(result["current_session_id"], "session")
            self.assertEqual(result["tokens"], {"session": 9, "permanent": 12, "current_session": 3})
            self.assertEqual(result["recent"]["procedural"][0]["text"], "Review weekly")
            other = await overview.memory_overview(user, "unowned-session")
            self.assertEqual(other["tokens"]["current_session"], 0)
            self.assertNotIn("unowned-session", [call.kwargs["session_id"] for call in session_read.await_args_list])


if __name__ == "__main__":
    unittest.main()
