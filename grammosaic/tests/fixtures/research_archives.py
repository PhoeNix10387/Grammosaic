"""Shared ZIP upload inputs for HTTP and assistant checks."""

import io
import zipfile
from uuid import uuid4


def packed(*entries):
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as zf:
        for path, data in entries:
            zf.writestr(path, data)
    return body.getvalue()


def send(client, rid, data, operation=None, purpose="auto"):
    return client.post(
        f"/api/researches/{rid}/files/archive",
        params=dict(filename="研究.ZIP", purpose=purpose, operation_id=operation or uuid4().hex),
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )
