# AI Companion

AI Companion is a personal chat workspace that remembers useful details from past conversations and answers questions about your uploaded files. The browser, API, and data stores run locally. Chat generation, memory extraction, and embeddings use AWS Bedrock.

## Features

| Workspace | What you can do |
| --- | --- |
| Chat | Start and resume conversations, search and rename saved chats, edit a message to generate a new reply, and rate eligible answers. |
| Memory | Inspect recent chat turns, episodic recaps, facts and preferences, routines, and general notes. Delete individual permanent entries and see estimated memory token counts. |
| Library | See the original files uploaded from Chat and Data Sources. |
| Data Sources | Upload individual files or a folder for private search. Select a stored file again to retry indexing. |

Supported uploads are `.md`, `.pdf`, `.csv`, `.docx`, `.xlsx`, `.xls`, `.xlsm`, and `.txt`, up to 25 MiB per file. A background worker saves useful details from user messages and retries failed memory writes.

## Requirements

- Windows x64 and PowerShell for the supplied local startup script.
- Python 3.14 and Node.js 24 with npm. These are the runtime versions used for this project.
- SeaweedFS for Windows x64 with the `weed mini` command. The local setup uses SeaweedFS 4.59. [Official releases](https://github.com/seaweedfs/seaweedfs/releases/tag/4.59)
- An AWS Bedrock API key with access to the configured chat, extraction, and embedding models in your AWS region. The sample uses Nemotron Super 3 120B and Titan Text Embeddings V2. [Bedrock API keys](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html)

## Run locally

### 1. Install dependencies

From PowerShell, clone the repo and install the Python and frontend dependencies.

```powershell
git clone https://github.com/SaiNagaSashank/ai-companion.git
Set-Location ai-companion
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
```

### 2. Configure Bedrock and local storage

```powershell
$projectRoot = (Get-Location).Path.Replace('\', '/')
(Get-Content backend\.env.example -Raw).Replace('C:/path/to/ai-companion', $projectRoot) |
    Set-Content -Encoding UTF8 backend\.env
New-Item -ItemType Directory -Force tools\seaweedfs
```

Extract `weed.exe` from the official Windows amd64 SeaweedFS archive and place it at `tools\seaweedfs\weed.exe`. Then edit `backend\.env`.

| Setting | Value |
| --- | --- |
| `AWS_BEARER_TOKEN_BEDROCK` | Your Bedrock API key. The sample also passes it to Cognee for extraction and embeddings. |
| `AWS_DEFAULT_REGION` and model IDs | Choose a region and models available to your AWS account. Set `LLM_MODEL` separately if Cognee extraction uses a different Bedrock Runtime model from the Mantle chat model. Keep `EMBEDDING_DIMENSIONS` aligned with the embedding model. |
| `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` | A locally generated credential pair for SeaweedFS. The startup script configures SeaweedFS with these same values. |
| `COMPANION_ROOT` | The absolute path to your clone. The command above fills it in for Cognee’s local databases. |
| `FASTAPI_USERS_*_SECRET` | Three separate random values for stable authentication tokens across restarts. |

To generate a random value, run `.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"` once for each secret or local credential value. The real `.env` and `data/` directory contain credentials or private application data. Git ignores both.

### 3. Start the services

Start SeaweedFS from the project root, then start the API in the same terminal. The storage script launches SeaweedFS in the background.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-seaweedfs.ps1
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8002
```

Keep one API worker for the local storage and background processing setup. In a second PowerShell terminal at the project root, start Vite.

```powershell
npm.cmd --prefix frontend run dev
```

Open <http://127.0.0.1:5175>, create an account, then sign in. The interactive API reference is at <http://127.0.0.1:8002/docs>.

## Architecture

```mermaid
flowchart LR
    UI["React + TypeScript · Vite :5175"] -->|"/api proxy"| API["FastAPI :8002"]
    API -->|"Chat"| Agent["Strands agent"]
    Agent -->|"Generate replies"| Mantle["AWS Bedrock Mantle"]
    API -->|"Transcripts and original files"| S3["SeaweedFS S3 :8333"]
    API -->|"Auth, ingestion, and memory jobs"| Cognee["Cognee"]
    Agent -->|"Recall and document search"| Cognee
    Cognee --> Stores["SQLite · LanceDB · Ladybug"]
    Cognee -->|"Extraction and embeddings"| Runtime["AWS Bedrock Runtime"]
```

The API scopes conversation history, files, and memory to the signed-in account. FastAPI handles authentication, uploads, and conversation operations. Strands uses Cognee tools to retrieve relevant context during chat. Cognee uses SQLite for relational metadata, LanceDB for vectors, and Ladybug for the knowledge graph. The API runs background workers for permanent memory, graph updates, and conversation recaps. See the [architecture overview](docs/ARCHITECTURE.md) and [memory lifecycle](docs/MEMORY_ARCHITECTURE.md).

## Development and troubleshooting

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests
npm.cmd --prefix frontend run build
```

- If the browser cannot reach the API, check that FastAPI is running on port `8002`. Vite proxies `/api` to that port.
- If uploads or chat history fail, check SeaweedFS at `127.0.0.1:8333`, confirm the credentials in `backend/.env`, and inspect `data/seaweedfs/seaweedfs-error.log`.
- If chat or indexing fails with a Bedrock error, check key permissions, region, and model access. `GET /api/chat/status` reports whether the chat model settings are present.

See the [user guide](docs/USER_GUIDE.md), [API reference](docs/API_REFERENCE.md), [security architecture](docs/SECURITY_ARCHITECTURE.md), and [known limitations](docs/KNOWN_LIMITATIONS.md).
