# API Reference

Workspace endpoints require an authenticated Cognee session cookie. The login,
registration, refresh, and chat status endpoints support the sign-in screen.

| Method and path | Behavior |
| --- | --- |
| `GET /api/chat/status` | Model configuration flag for the composer |
| `GET /api/account` | Read the signed-in account ID and email |
| `POST /api/chat` | Send `message`, optional `session_id`, and optional attachment metadata. Returns history, session-memory, and automatic memory queue status |
| `GET /api/conversations?search=...` | List or search saved conversations |
| `GET /api/conversations/{session_id}` | Read a saved conversation |
| `PATCH /api/conversations/{session_id}` | Rename a saved conversation |
| `POST /api/conversations/{session_id}/end` | Queue the selected chat’s episodic recap while preserving its session ID |
| `DELETE /api/conversations/{session_id}?confirm=true` | Remove conversation history, session memory, and permanent memories linked to its turns |
| `POST /api/conversations/{session_id}/edit` | Replace a user message by `index` and `original` text, discard the replaced branch, and generate a reply to `message` |
| `POST /api/conversations/{session_id}/turns/{turn_id}/rating` | Rate an eligible answer with a `score` of `1` or `5` |
| `POST /api/conversations/import` | Import a transcript |
| `GET /api/documents` | List originals in Library |
| `POST /api/documents/upload` | Store multipart `files` and index them when `process_with_cognee` is true |
| `POST /api/sources/ingest-folder` | Store and index multipart `files` selected in a browser, retrying pending files while reusing their originals |
| `GET /api/sources/provenance` | List tracked originals and their indexing state |
| `DELETE /api/sources/documents/{document_id}?confirm=true` | Remove a library original |
| `GET /api/memory/overview` | Recent memory by category, estimated token totals, and pending automatic updates |
| `DELETE /api/memory/{data_id}?confirm=true` | Delete a permanent memory |

Auth routes are `POST /api/auth/register`, `POST /api/auth/login`,
`POST /api/auth/refresh`, `POST /api/auth/logout`, and `GET /api/auth/me`.
