"""User-owned original document objects stored in SeaweedFS."""

import hashlib
import mimetypes
from datetime import timezone
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID, uuid4

from app.storage.seaweedfs import get_bucket, get_s3_client


ALLOWED_DOCUMENT_EXTENSIONS = {".md", ".pdf", ".csv", ".docx", ".xlsx", ".xls", ".xlsm", ".txt"}
MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_DOCUMENTS_PER_UPLOAD = 10


def clean_filename(filename: str | None) -> str:
    normalized = (filename or "document").replace("\\", "/")
    name = PurePosixPath(normalized).name.strip().replace("\x00", "")
    if not name or name in {".", ".."}:
        return "document"
    return name[:240]


def validate_document(filename: str | None, content: bytes) -> str:
    safe_name = clean_filename(filename)
    suffix = PurePosixPath(safe_name).suffix.lower()
    if suffix not in ALLOWED_DOCUMENT_EXTENSIONS:
        raise ValueError("Supported files: .md, .pdf, .csv, .docx, .xlsx, .xls, .xlsm, and .txt.")
    if not content:
        raise ValueError("The selected file is empty.")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("Files must be 25 MiB or smaller.")
    return safe_name


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def store_document(user_id: str, filename: str, content: bytes) -> dict[str, Any]:
    safe_name = validate_document(filename, content)
    digest = compute_sha256(content)

    document_id = str(uuid4())
    key = f"users/{UUID(user_id)}/documents/{document_id}/{safe_name}"
    content_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    get_s3_client().put_object(
        Bucket=get_bucket(),
        Key=key,
        Body=content,
        ContentType=content_type,
        Metadata={"document-id": document_id, "sha256": digest},
    )
    return {
        "id": document_id,
        "filename": safe_name,
        "size": len(content),
        "content_type": content_type,
        "object_key": key,
        "sha256": digest,
    }


def delete_document(user_id: str, document_id: str) -> bool:
    prefix = f"users/{UUID(user_id)}/documents/{UUID(document_id)}/"
    client = get_s3_client()
    bucket = get_bucket()
    response = client.list_objects_v2(Bucket=bucket, Prefix=prefix)
    objects = response.get("Contents", [])
    if not objects:
        return False
    for obj in objects:
        client.delete_object(Bucket=bucket, Key=obj["Key"])
    return True


def list_documents(user_id: str) -> list[dict[str, Any]]:
    prefix = f"users/{UUID(user_id)}/documents/"
    paginator = get_s3_client().get_paginator("list_objects_v2")
    documents = []
    for page in paginator.paginate(Bucket=get_bucket(), Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            modified = item.get("LastModified")
            if modified and modified.tzinfo is None:
                modified = modified.replace(tzinfo=timezone.utc)
            documents.append(
                {
                    "id": key[len(prefix):].split("/", 1)[0],
                    "filename": PurePosixPath(key).name,
                    "size": item.get("Size", 0),
                    "uploaded_at": modified.isoformat() if modified else None,
                }
            )
    return sorted(documents, key=lambda item: item.get("uploaded_at") or "", reverse=True)
