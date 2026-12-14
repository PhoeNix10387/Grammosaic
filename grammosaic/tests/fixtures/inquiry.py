"""Helpers for commands against the research inquiry HTTP API."""

from tests.fixtures.workspace import op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def save(client, root, content, previous=None):
    version = (
        {"subject_id": previous["id"], "expected_version": previous["version"]} if previous else {}
    )
    return ok(client.post(root + "/inquiry", json=op(content=content, **version)))


def decide(client, root, kind, **fields):
    return ok(
        client.post(
            root + "/judgments", json=op(decision={"kind": kind, **fields}, reason=kind + "理由")
        )
    )
