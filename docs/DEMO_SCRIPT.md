# AI Companion demo script

**Run time:** About 12–15 minutes, plus questions. Quoted text is the talk track. The **Show** lines are presenter cues.

## Before the demo

- Start SeaweedFS, FastAPI, and Vite using the [README](../README.md). Open `http://127.0.0.1:5175` and send a disposable chat message. The status endpoint confirms model configuration. A real reply confirms Bedrock access.
- Sign in to two disposable accounts in separate browser profiles. Keep account A in the main window and account B ready for the isolation demo. Use synthetic content throughout.
- Create a folder containing `aurora-brief.md` and a second harmless text file. Put this in the brief: “Project Aurora inventory pilot. The rollout readiness threshold is 97% of inventory items correctly matched. The operations team owns the pilot.” Keep a third file outside that folder so you can add it during autosync.
- Rehearse indexing and cross-chat recall. Keep an already indexed copy and a completed demo conversation with a recap available in case the live background jobs take longer. Use a separate disposable conversation for editing and deletion.

## 1. Why I built it · 1 minute

**Show** the signed-in workspace with Chat, Memory, Data Sources, and Library.

> I built Companion around a simple problem. When I come back to a chat assistant, I often have to repeat my preferences, explain my project again, or upload the same document. I wanted a workspace where I could resume a conversation, carry useful information into a new chat, and ask questions about files I’ve already added. I also wanted to see what the app had remembered, remove it when I chose, and keep accounts separate even on the same installation.
>
> The interface runs locally. FastAPI handles the account and workspace operations, Strands runs the chat agent, and Cognee provides memory and document retrieval. SeaweedFS stores the original uploads and saved transcripts. AWS Bedrock generates replies and handles extraction and embeddings.

## 2. Chat history and session continuity · 2 minutes

**Show** a new chat in account A. Send “For future answers, I prefer a short summary followed by a checklist.” Follow with “Give me a simple plan for an inventory pilot.” Rename the chat to “Aurora planning.” Open another conversation, then reopen this one and ask “What did we just discuss?”

> This conversation gets one session ID. The user messages and assistant replies accumulate under that ID. The saved transcript is what I see when I reopen a chat. The API writes it to SeaweedFS and also records completed question-and-answer pairs in Cognee’s session cache using the account and conversation ID.
>
> Those two records serve different purposes. The transcript preserves the visible conversation and lets the server rebuild the agent’s history after a restart. The Cognee session cache lets the agent look up relevant turns from this conversation. When I rename the chat, the title changes and the conversation keeps the same ID.

**Show, if time allows** edit a user message in the disposable chat. Explain that saving an edit replaces the conversation from that point onward and generates a fresh reply from the retained history. Use the same disposable chat for deletion later.

## 3. Long-term memory · 2–3 minutes

**Show** the Memory screen. Point to the session and permanent token estimates and the category filters. Start a new conversation, then ask “How do I prefer my answers to be structured?” If the preference job is still running, switch to the prepared example.

> While we chat, a background worker looks for useful, lasting information in what I say. It can save a preference like the one I just gave as semantic memory. A repeatable process belongs in procedural memory. A specific event or decision belongs in episodic memory. General holds durable notes that don’t fit those categories. These categories can stay empty until there’s something worth saving.
>
> Starting or switching away from a chat also queues an episodic recap. Signing out or leaving the conversation idle for 15 minutes can do the same. If I continue that conversation and leave it again, the recap can be updated. Permanent extraction, recaps, and graph maintenance run separately from the reply. The SQLite job queue records progress and allows failed work to retry.
>
> The new chat has a new session ID. It can still recall the preference because permanent memory belongs to my account. The token counts show estimated sizes for the current session, all sessions, and permanent memory. They indicate how much is stored. The agent retrieves relevant context for a reply rather than loading all stored memory into every prompt.

**Optional prepared examples:** “Every Friday, I review stock exceptions, confirm the owner of each issue, and send a summary” for a routine. “Yesterday we approved the Aurora pilot after reviewing the inventory baseline” for an event. Show entries after the worker has processed them.

## 4. Documents, folder sync, and the knowledge graph · 3 minutes

**Show** Data Sources → **Connect folder**. Preview the files, select only `aurora-brief.md`, and upload it. When it shows **Indexed**, show the original in Library. Ask “According to aurora-brief.md, what is the rollout readiness threshold and who owns the pilot?” Expected evidence is **97%** and **the operations team**.

> A folder connection starts with permission from the browser. I can preview eligible files and choose which ones to upload. With autosync enabled, a supported browser checks for new files about every 30 seconds while Companion is open and has access. I can also trigger a sync from the page. The backend receives the selected file contents through uploads. It never has to open a folder path supplied by the browser.
>
> SeaweedFS keeps the original, which is why it appears in Library. The backend records the upload and its indexing status, then calls Cognee’s `add()` and `cognify()`. Cognee extracts and chunks the text, produces embeddings for similarity search, and builds a graph of entities and relationships so retrieval can use how ideas are connected. This project uses Cognee’s default graph extraction.
>
> When I ask about the pilot, Strands can call a Cognee search tool with my account’s dataset. The retrieved evidence is available to the chat model when it generates the answer. Uploading a CV or certificate makes its contents searchable in the same way. The permanent personal memory extractor works from chat messages, so I can state or confirm a detail in chat if I want it remembered as a user fact.

**Show** select the same file again. Point out that its original is reused. Enable autosync and add the third file. If time is tight, use **Sync now** and explain the timer separately.

> The Data Sources upload flow checks a SHA-256 digest of the bytes within this account. Identical content reuses the existing original. If its indexing was pending, selecting it again retries indexing. This helps when the upload succeeded but Bedrock failed during processing.
>
> After changes, Companion batches Cognee’s `improve()` work. It requests conflict review and refreshes the Global Context Index. That index adds document and dataset summaries that can help broad questions, such as “How do these two project documents relate?” Here, global means the scope of the current account’s dataset.

**Optional** rate a reply with **Helpful** or **Not helpful** if the buttons appear. The rating is attached to an eligible answer and its retrieved evidence. Cognee uses it to adjust retrieval ranking for that account. Model weights stay the same.

## 5. Account-to-account isolation · 2–3 minutes

**Show** account A’s Library entry and a Memory entry. Switch to account B in the other browser profile. Show that A’s files, chats, and memory entries are absent. Ask B “Can you look up the rollout threshold in my uploaded file aurora-brief.md?” Keep the answer out of B’s prompt. Return to A and show the source-backed answer.

> Both accounts use the same application, but every protected request starts with the signed-in account. FastAPI resolves the active Cognee user from its login session. The backend uses that user ID when accessing data.
>
> In Cognee, each account gets an owned dataset named `companion`. Account A and account B can see the same dataset name in code, but each resolves to a different dataset ID. When creating or looking up the dataset we check its owner, and we pass the authenticated user into operations such as `add`, `cognify`, `recall`, and `forget`. Cognee’s backend access control uses the user’s dataset permissions and routes graph and vector operations to that dataset’s storage. SQLite holds relational metadata, LanceDB holds vectors, and Ladybug holds the graph. Session cache operations also carry the account identity and conversation ID.
>
> Original uploads and saved transcripts take a separate path. FastAPI builds the SeaweedFS object key from the authenticated user ID. For example, it reads conversations only under `users/<account-id>/conversations/` and files under `users/<account-id>/documents/`. The backend holds the service credentials and scopes the requests to those prefixes. That’s why the same installation can show me my own files and memory without showing the other account’s data.

**Presenter note:** Use visibility in Library, history, and Memory as the direct evidence. One model answer alone is insufficient to establish isolation. For Cognee’s side of the boundary, see [Cognee Security & Privacy](https://docs.cognee.ai/setup-configuration/security).

## 6. Credential masking and forgetting · 1–2 minutes

**Show** a disposable chat. Send `My demo account password is EXAMPLE-NOT-A-REAL-PASSWORD`. Show `[Secret hidden]` in the user bubble. Reopen the conversation and show the masked history.

> The browser masks recognized credential patterns before displaying and sending the message. The backend applies its own check before the text can enter history, the model prompt, or memory. Pattern matching covers common credentials. Uploads keep their original bytes, and relevant chat or document text can be sent to AWS Bedrock for inference or embeddings.

**Show** delete the currently open disposable chat using its history menu. Confirm deletion. Show the blank new chat and the removed history row. If the chat already saved a memory, show that it remains in Memory.

> Deleting a chat removes its transcript from history and cancels pending memory jobs for that conversation. Saved session and permanent memories remain available. I can remove individual permanent entries from the Memory view. Deleting the open chat takes me straight to a blank conversation.

**Presenter note:** **Delete original** in Data Sources removes the SeaweedFS copy. Previously indexed content remains in Cognee. Mention this distinction if demonstrating document deletion.

## 7. Close · 30 seconds

> The same flow ties the project together. I can bring in a document, ask about it, resume the discussion later, and carry useful preferences into a new chat. I can see what the account has stored and decide which permanent memories to remove. The demo shows how Companion combines an ordinary chat interface with persistent storage and account-scoped retrieval.

## Questions to be ready for

- **Which models handle chat, extraction, and embeddings?** The sample configuration uses NVIDIA Nemotron Super 3 120B for chat through Bedrock Mantle and configures the extraction model separately through Bedrock Runtime, with Nemotron as the sample default. Cognee’s pipeline handles chunking. Amazon Titan Text Embeddings V2 generates 1,024-dimensional vectors in the sample config. Indexing writes those vectors and the extracted graph to their respective stores. [Sample configuration](../backend/.env.example)
- **Does Cognee access SeaweedFS directly?** The app uses its own S3 client for transcripts and originals. Cognee also has a separately configured storage path for its ingestion artifacts. Its relational, graph, and vector databases serve separate roles. [Storage client](../backend/app/storage/seaweedfs.py) · [Database architecture](DATABASE_ARCHITECTURE.md)
- **Did you implement an ontology or memory versioning UI?** The project uses Cognee’s default extraction for graph entities and relations. Memory category labels organize entries. The app requests Cognee conflict review in the background and instructs the agent to prefer current facts when it encounters superseded ones. A custom ontology and a user-facing version history or retirement workflow are outside the current demo scope. [Graph jobs](../backend/app/memory/automatic.py) · [Agent prompt](../backend/app/agent.py)
- **What are the current deployment limits?** The documented setup is one machine and one API worker. AWS Bedrock and network availability affect reply generation and indexing. Background work can take longer than a live demo slot. The app masks common secrets in chat, and previously indexed document text can remain after deleting the original. [Known limitations](KNOWN_LIMITATIONS.md)

## Code to have open

| If asked about | Open |
| --- | --- |
| Authentication and deletion flow | [`main.py`](../backend/app/main.py) |
| Account ownership and recall options | [`memory/common.py`](../backend/app/memory/common.py), [`memory/session.py`](../backend/app/memory/session.py) |
| SeaweedFS object keys | [`storage/conversations.py`](../backend/app/storage/conversations.py), [`storage/documents.py`](../backend/app/storage/documents.py) |
| Permanent memory, recaps, and provenance | [`memory/automatic.py`](../backend/app/memory/automatic.py), [`memory/recaps.py`](../backend/app/memory/recaps.py), [`memory/conversation.py`](../backend/app/memory/conversation.py) |
| Folder sync and document indexing | [`DataSourcesView.tsx`](../frontend/src/components/DataSourcesView.tsx), [`sources_router.py`](../backend/app/routers/sources_router.py) |
| Agent and personalized retrieval | [`agent.py`](../backend/app/agent.py), [`cognee_tools.py`](../backend/app/cognee_tools.py), [`memory/personalization.py`](../backend/app/memory/personalization.py) |
