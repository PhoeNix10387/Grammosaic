"""Identity and replay of an owned research operation."""

import hashlib
import json

from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import ReceiptRecord


def request_digest(action, research_id, object_id, body):
    return hashlib.sha256(
        json.dumps([action, research_id, object_id, body], sort_keys=True).encode()
    ).hexdigest()


def scoped_result(research_id, result):
    """Keep the owning study even when the operation returns only a child object."""
    return {"research_id": research_id, "operation_result": result}


def read_receipt(session, owner, operation_id, digest):
    receipt = session.get(ReceiptRecord, (owner, operation_id))
    if receipt is None:
        return None
    if receipt.request_hash != digest:
        raise ConflictError("操作 ID 已用于不同内容。")
    return receipt.result.get("operation_result", receipt.result)
