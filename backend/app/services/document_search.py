"""Search bounded excerpts from an account's saved, plain-text originals."""

import re
from pathlib import PurePosixPath
from uuid import UUID

from botocore.exceptions import ClientError

from app.storage.documents import list_documents
from app.storage.seaweedfs import get_bucket, get_s3_client


TEXT_EXTENSIONS = {".md", ".txt", ".csv"}
MAX_DOCUMENTS = 12
MAX_READ_BYTES = 256 * 1024
PASSAGE_LENGTH = 1600
STOP_WORDS = set(
    "about again also answer are can could detail details did does file files find from have how into "
    "its know look me more please project report show some tell than that the their them then there "
    "these they this those uploaded what when where which who why will with would you your".split()
)


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]{3,}", text.casefold())) - STOP_WORDS


def search_text_documents(user_id: str, query: str) -> list[dict[str, str]]:
    uid = str(UUID(user_id))
    terms = _terms(query)
    if not terms:
        return []
    documents = [
        file for file in list_documents(uid)
        if PurePosixPath(file["filename"]).suffix.lower() in TEXT_EXTENSIONS
    ]
    query_lower = query.casefold()

    def title_score(file: dict) -> tuple[bool, int]:
        return file["filename"].casefold() in query_lower, len(_terms(file["filename"]) & terms)

    documents.sort(key=title_score, reverse=True)
    if any(title_score(file)[0] for file in documents):
        documents = [file for file in documents if title_score(file)[0]]
    client, bucket = get_s3_client(), get_bucket()
    matches: list[tuple[int, str, int, str]] = []
    for file in documents[:MAX_DOCUMENTS]:
        filename = file["filename"]
        key = f"users/{uid}/documents/{UUID(file['id'])}/{filename}"
        try:
            response = client.get_object(Bucket=bucket, Key=key, Range=f"bytes=0-{MAX_READ_BYTES - 1}")
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"NoSuchKey", "404", "NotFound"}:
                continue
            raise
        with response["Body"] as body:
            data = body.read(MAX_READ_BYTES)
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        content = data.decode(encoding, errors="replace")
        exact_name, title_matches = title_score(file)
        for offset in range(0, len(content), PASSAGE_LENGTH - 240):
            passage = content[offset:offset + PASSAGE_LENGTH].strip()
            shared = len(_terms(passage) & terms)
            if passage and (exact_name or shared >= min(2, len(terms)) or (shared and title_matches)):
                matches.append((4 * shared + 2 * title_matches, filename, offset, passage))
    matches.sort(key=lambda match: (-match[0], match[1], match[2]))
    return [{"filename": filename, "excerpt": passage} for _, filename, _, passage in matches[:5]]
