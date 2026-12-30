# Database architecture

| Layer | Default location | Purpose |
| --- | --- | --- |
| SQLite | `data/cognee/system/databases/cognee_db` | Cognee users, dataset metadata, permissions, and pipeline runs |
| LanceDB | `data/cognee/system/databases/cognee.lancedb` and dataset-specific stores | Vector embeddings and retrieval |
| Ladybug | `data/cognee/system/databases/` | Knowledge graph nodes and relationships |
| SeaweedFS S3 | `http://127.0.0.1:8333`, bucket `companion-cognee-data` | Chat transcripts, uploaded originals, and Cognee's S3 data |
| SQLite job queue | `data/runtime/memory-jobs.sqlite3` | Background work for memory, graph updates, and recaps |

Conversation objects use `users/{user_id}/conversations/{session_id}.json`. Original files use `users/{user_id}/documents/{document_id}/{filename}`. Cognee uses the bucket’s `cognee/` prefix.
