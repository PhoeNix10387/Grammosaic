"""Read-only file, text and document identities for selected literature assets."""

import hashlib


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def check_block(block, document_id):
    if block["document_id"] != document_id:
        raise ValueError("Chunk document identity mismatch")
    fields = [block[k] for k in ["search_text", "semantic_text", "rerank_text"]]
    if block["role"] != "body" or not block["searchable"]:
        if block["searchable"] or any(fields):
            raise ValueError("Context-only content has retrieval text")
        return None
    if not fields[0].strip() or len(set(fields)) != 1:
        raise ValueError("Empty or inconsistent prose fields")
    return fields[1]
