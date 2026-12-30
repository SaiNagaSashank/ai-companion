"""Document provenance and content deduplication for uploaded files."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any
from uuid import UUID

OPS_DIR = Path(__file__).resolve().parents[3] / "data" / "ops"
PROVENANCE_INDEX = OPS_DIR / "provenance_index.json"
_index_lock = Lock()


def _load_index() -> dict[str, list[dict[str, Any]]]:
    if not PROVENANCE_INDEX.exists():
        return {}
    try:
        return json.loads(PROVENANCE_INDEX.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_index(index: dict[str, list[dict[str, Any]]]) -> None:
    OPS_DIR.mkdir(parents=True, exist_ok=True)
    temporary = NamedTemporaryFile(mode="w", encoding="utf-8", dir=OPS_DIR, delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            json.dump(index, temporary, indent=2, ensure_ascii=False)
        os.replace(path, PROVENANCE_INDEX)
    finally:
        path.unlink(missing_ok=True)


def find_by_hash(user_id: str, sha256: str, dataset: str | None = None) -> dict[str, Any] | None:
    uid = str(UUID(user_id))
    with _index_lock:
        entries = _load_index().get(uid, [])
        for entry in entries:
            if entry.get("sha256") == sha256 and (dataset is None or entry.get("dataset") == dataset):
                return dict(entry)
    return None


def record_provenance(
    user_id: str,
    *,
    document_id: str,
    filename: str,
    sha256: str,
    object_key: str,
    dataset: str,
    size: int,
    source_type: str = "upload",
    cognee_processed: bool = False,
) -> dict[str, Any]:
    uid = str(UUID(user_id))
    now = datetime.now(timezone.utc).isoformat()
    record: dict[str, Any] = {
        "document_id": document_id,
        "filename": filename,
        "sha256": sha256,
        "object_key": object_key,
        "dataset": dataset,
        "size": size,
        "source_type": source_type,
        "cognee_processed": cognee_processed,
        "ingested_at": now,
    }
    with _index_lock:
        index = _load_index()
        items = index.setdefault(uid, [])
        items.insert(0, record)
        _save_index(index)
    return record


def list_provenance(user_id: str, dataset: str | None = None) -> list[dict[str, Any]]:
    uid = str(UUID(user_id))
    with _index_lock:
        items = _load_index().get(uid, [])
        if dataset:
            items = [i for i in items if i.get("dataset") == dataset]
        return [dict(i) for i in items]


def remove_provenance(user_id: str, document_id: str) -> bool:
    uid = str(UUID(user_id))
    with _index_lock:
        index = _load_index()
        items = index.get(uid, [])
        filtered = [i for i in items if i.get("document_id") != document_id]
        if len(filtered) == len(items):
            return False
        index[uid] = filtered
        _save_index(index)
        return True


def mark_indexed(user_id: str, document_ids: set[str]) -> None:
    uid = str(UUID(user_id))
    with _index_lock:
        index = _load_index()
        for entry in index.get(uid, []):
            if entry["document_id"] in document_ids:
                entry["cognee_processed"] = True
        _save_index(index)
