# Data flow

```mermaid
sequenceDiagram
  actor User
  participant UI as React frontend
  participant API as FastAPI
  participant S3 as SeaweedFS
  participant Cognee
  participant AWS as AWS Bedrock

  User->>UI: Attach files and enter a question
  UI->>API: POST /api/documents/upload
  API->>S3: Save original files
  API->>Cognee: Index selected files
  Cognee->>AWS: Extract and embed document text
  API-->>UI: Return upload and indexing results
  UI->>API: POST /api/chat
  API->>S3: Append the user message
  opt The agent needs stored context
    API->>Cognee: Recall memory or search private documents
    Cognee-->>API: Return relevant context
  end
  API->>AWS: Generate reply through the Strands agent
  AWS-->>API: Return reply
  API->>S3: Append the assistant response
  API->>API: Queue memory work in SQLite
  API-->>UI: Return reply and queue status
  Note over API,Cognee: A background worker records the turn in session memory, extracts permanent memories, and queues graph updates
```
