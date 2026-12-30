# Architecture overview

The Vite frontend proxies `/api` to FastAPI. The API authenticates users through Cognee’s account and session routes and handles chat, conversations, memory, and uploads.

| Component | Responsibility |
| --- | --- |
| `frontend/src/` | React screens for Chat, Memory, Library, and Data Sources |
| `backend/app/main.py` | FastAPI entry point, conversation routes, and worker lifecycle |
| `backend/app/agent.py` and `cognee_tools.py` | Strands chat agent, Bedrock Mantle client, and private retrieval tools |
| `backend/app/memory/` | Session memory, durable background jobs, recaps, and feedback-based retrieval personalization |
| `backend/app/services/ingestion.py` | Document ingestion and index status |
| `backend/app/storage/` | SeaweedFS S3 access for conversation transcripts and uploaded originals |

A chat request is authenticated, checked for common credential patterns, and saved to the user’s transcript. The agent can retrieve prior turns, permanent memory, and private indexed documents before generating an answer. A completed turn is saved to session memory and queued for background extraction and graph updates. Uploads store the original in SeaweedFS and send an eligible copy to Cognee for indexing.

See the [data flow](DATA_FLOW.md), [memory lifecycle](MEMORY_ARCHITECTURE.md), and [database layout](DATABASE_ARCHITECTURE.md).
