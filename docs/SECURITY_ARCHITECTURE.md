# Security architecture

- Cognee’s FastAPI Users integration issues HttpOnly session cookies. The local configuration uses loopback HTTP and requires authentication.
- FastAPI uses the active account dependency on workspace routes. Cognee receives the authenticated user for dataset and session operations. SeaweedFS object keys are prefixed with `users/{user_id}/`.
- Uploads validate file size and extension and sanitize filenames. Conversation, document, and memory deletion endpoints require `confirm=true`.
- The chat pipeline masks common credential patterns. Keep actual provider keys and authentication secrets in the ignored `backend/.env` file.
- Chats, files, and memory are stored locally. Relevant prompt text and document text or chunks may be sent to AWS Bedrock for inference and embeddings.
