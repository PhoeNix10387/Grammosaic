"""Durable reading fixtures shared by citation, discussion and reporting tests."""

from hashlib import sha256
from uuid import uuid4

from grammosaic.assistant.tasks.store import StartTask


def task(host, ctx, store, parent=None):
    row = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=ctx.research["version"],
            question="Check the cited works.",
            parent_id=parent,
        ),
    )
    ctx.task_id, ctx.task_generation = row["id"], row["generation"]
    assert store.write(row["id"], row["generation"], "started", {}, status="running")


def keep(ctx, store, artifact):
    ctx.results[artifact["result_ref"]] = artifact
    assert store.write(
        ctx.task_id,
        ctx.task_generation,
        "tool_completed",
        {"tool": artifact["tool"], "status": "ok", "result_ref": artifact["result_ref"]},
        artifact=artifact,
    )
    return artifact["result_ref"]


def source(ctx, store, tool, value, ref=None, **options):
    return keep(
        ctx,
        store,
        {
            "tool": tool,
            "research_id": ctx.research_id,
            "result_ref": ref or "result:" + uuid4().hex,
            "data": {"value": value},
            "input": {},
            "status": "ok",
            "resource_versions": {},
            "error": None,
            **options,
        },
    )


def web_receipt(url, *, scope="search_snippet", title="Typology overview"):
    # Minimal faithful normalized receipt: provider transport fields stay outside source.
    return {
        "tool": "literature.web",
        "input": {"url": url},
        "data": {
            "value": {
                "source": {
                    "kind": "web",
                    "work_id": "web:" + sha256(url.encode()).hexdigest(),
                    "title": title,
                    "url": url,
                    "authors": [],
                },
                "reading": {"scope": scope},
                "content": {"snippet": "Observed search excerpt"}
                if scope == "search_snippet"
                else {},
                "signature": "private-provider-signature",
                "private_reasoning": "private-provider-reasoning",
            }
        },
    }


def upload_receipt(page=3, purpose="literature"):
    return {
        "tool": "research.files", "status": "ok", "research_id": "study-a",
        "data": {"value": {
            "file": {"id": "upload-a", "filename": "paper.pdf", "sha256": "hash-a",
                     "purpose": purpose},
            "source": {"title": "paper.pdf", "upload_id": "upload-a", "sha256": "hash-a",
                       "purpose": purpose,
                       "url": "/api/researches/study-a/files/upload-a/download",
                       "page_start": page, "page_end": page},
            "format": "pdf", "page": page, "text": "Whole source body must not be duplicated",
        }},
    }
