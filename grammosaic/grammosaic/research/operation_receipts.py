"""Identity and replay of an owned research operation."""

import hashlib
import json

from grammosaic.app.storage import ReceiptRecord
from grammosaic.errors import ConflictError


def request_digest(action, research_id, object_id, body):
    return hashlib.sha256(
        json.dumps([action, research_id, object_id, body], sort_keys=True).encode()
    ).hexdigest()


def read_receipt(session, owner, operation_id, digest):
    receipt = session.get(ReceiptRecord, (owner, operation_id))
    if receipt is not None and receipt.request_hash != digest:
        raise ConflictError("操作 ID 已用于不同内容。")
    return receipt.result if receipt is not None else None
