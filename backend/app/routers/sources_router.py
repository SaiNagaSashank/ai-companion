"""Ingest browser-selected files and manage their user-owned originals."""

import asyncio
from io import BytesIO
import logging
from typing import Any
from uuid import UUID
from weakref import WeakValueDictionary

import cognee
from cognee.modules.users.get_fastapi_users import get_fastapi_users
from cognee.modules.users.models import User as CogneeUser
from cognee.modules.pipelines.utils import iter_ingestion_entries
from cognee.tasks.ingestion.data_item import DataItem
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from app.memory.automatic import queue_graph_improvement
from app.memory.common import MEMORY_DATASET, ensure_memory_dataset
from app.services.ingestion import find_by_hash, list_provenance, mark_indexed, record_provenance, remove_provenance
from app.storage.documents import (
    MAX_DOCUMENT_BYTES, MAX_DOCUMENTS_PER_UPLOAD, compute_sha256, delete_document, list_documents, store_document,
    validate_document,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/sources", tags=["sources"])
current_active_user = get_fastapi_users().current_user(active=True)
_user_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_index_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


async def ingest_uploads(
    files: list[UploadFile], user: CogneeUser, *, source_type: str, process: bool, deduplicate: bool,
) -> dict[str, Any]:
    payloads: list[tuple[str, bytes]] = []
    try:
        if not 1 <= len(files) <= MAX_DOCUMENTS_PER_UPLOAD:
            raise ValueError(f"Choose between 1 and {MAX_DOCUMENTS_PER_UPLOAD} files per upload.")
        for file in files:
            content = await file.read(MAX_DOCUMENT_BYTES + 1)
            payloads.append((validate_document(file.filename, content), content))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    finally:
        for file in files:
            await file.close()

    uid = str(user.id)
    async with _index_locks.setdefault(uid, asyncio.Lock()):
        stored = []
        skipped = 0
        pending: dict[str, tuple[str, bytes]] = {}
        try:
            async with _user_locks.setdefault(uid, asyncio.Lock()):
                for filename, content in payloads:
                    existing = None
                    if deduplicate:
                        digest = await run_in_threadpool(compute_sha256, content)
                        existing = await run_in_threadpool(find_by_hash, uid, digest, MEMORY_DATASET)
                    if existing is not None:
                        skipped += 1
                        if not existing.get("cognee_processed"):
                            pending[existing["document_id"]] = (existing["filename"], content)
                        continue
                    saved = await run_in_threadpool(store_document, uid, filename, content)
                    await run_in_threadpool(
                        record_provenance, uid, document_id=saved["id"], filename=filename,
                        sha256=saved["sha256"], object_key=saved["object_key"], dataset=MEMORY_DATASET,
                        size=saved["size"], source_type=source_type,
                    )
                    stored.append(saved)
                    pending[saved["id"]] = (filename, content)
        except Exception:
            logger.exception("Could not store uploaded documents")
            raise HTTPException(status_code=503, detail="Could not store all files. Check SeaweedFS and retry.") from None

        error = None
        if process and pending:
            uploads = [UploadFile(BytesIO(content), filename=filename) for filename, content in pending.values()]
            try:
                await ensure_memory_dataset(MEMORY_DATASET, user)
                result = await cognee.add(
                    [DataItem(upload, label="companion-source") for upload in uploads],
                    dataset_name=MEMORY_DATASET, user=user,
                )
                if result.status not in {"PipelineRunCompleted", "PipelineRunAlreadyCompleted"} or any(
                    status == "PipelineRunErrored" for status, _ in iter_ingestion_entries(result.data_ingestion_info)
                ):
                    raise RuntimeError("Cognee add did not complete.")
                await cognee.cognify(datasets=[MEMORY_DATASET], user=user, raise_on_error=True)
                await run_in_threadpool(mark_indexed, uid, set(pending))
            except Exception:
                logger.exception("Could not index uploaded documents")
                error = "Originals were stored. Select the same files to retry indexing."
            else:
                try:
                    await run_in_threadpool(queue_graph_improvement, uid)
                except Exception:
                    logger.exception("Could not queue graph improvement after indexing")
            finally:
                for upload in uploads:
                    await upload.close()
        return {
            "status": "stored", "files": stored, "skipped_duplicates": skipped,
            "indexed": len(pending) if process and error is None else 0,
            "cognee_processed": process and error is None, "cognee_error": error,
        }


@router.post("/ingest-folder")
async def ingest_folder(
    files: list[UploadFile] = File(...), user: CogneeUser = Depends(current_active_user),
    x_source_account: UUID | None = Header(default=None),
) -> dict[str, Any]:
    if x_source_account is not None and x_source_account != user.id:
        raise HTTPException(status_code=403, detail="The signed-in account changed. Reopen Companion to upload.")
    return await ingest_uploads(files, user, source_type="folder", process=True, deduplicate=True)


@router.get("/provenance")
async def get_provenance(user: CogneeUser = Depends(current_active_user)) -> list[dict[str, Any]]:
    uid = str(user.id)
    try:
        documents = await run_in_threadpool(list_documents, uid)
        entries = await run_in_threadpool(list_provenance, uid)
    except Exception:
        logger.exception("Could not list uploaded sources")
        raise HTTPException(status_code=503, detail="Uploaded files are unavailable. Check SeaweedFS.") from None

    tracking = {entry["document_id"]: entry for entry in entries}
    sources = []
    for document in documents:
        entry = tracking.get(document["id"], {})
        sources.append({
            "document_id": document["id"],
            "filename": document["filename"],
            "cognee_processed": entry.get("cognee_processed"),
            "ingested_at": entry.get("ingested_at") or document["uploaded_at"],
            "source_type": entry.get("source_type"),
            "size": document["size"],
        })
    return sources


@router.delete("/documents/{document_id}")
async def remove_document(
    document_id: UUID, confirm: bool = Query(default=False), user: CogneeUser = Depends(current_active_user),
    x_source_account: UUID | None = Header(default=None),
) -> dict[str, Any]:
    if x_source_account is not None and x_source_account != user.id:
        raise HTTPException(status_code=403, detail="The signed-in account changed. Reopen Companion to delete files.")
    if not confirm:
        raise HTTPException(status_code=400, detail="Pass confirm=true to delete this document from SeaweedFS.")
    uid = str(user.id)
    try:
        async with _user_locks.setdefault(uid, asyncio.Lock()):
            deleted = await run_in_threadpool(delete_document, uid, str(document_id))
            await run_in_threadpool(remove_provenance, uid, str(document_id))
    except Exception:
        logger.exception("Could not delete uploaded original")
        raise HTTPException(status_code=503, detail="Could not delete the original. Check SeaweedFS and retry.") from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found in SeaweedFS.")
    return {"status": "deleted", "document_id": str(document_id)}
