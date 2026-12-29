"""Helpers for commands against the research inquiry HTTP API."""

from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.records import revision
from grammosaic.storage.workspace import MemoryRow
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


def answers(client, root, question, mode="current"):
    view = ok(client.get(f"{root}/inquiry/{question}/judgments", params={"mode": mode}))
    return {a["record_id"]: a for a in view["answers"]}


def seed(service, study, identity, addresses, parents=(), scope_basis="frozen"):
    entry = MemoryEntry(
        id=identity,
        kind="evidence",
        text=identity,
        record_type="finding",
        scope_basis=scope_basis,
        summary=identity,
        related_record_ids=list(parents),
    )
    with service.database.session() as s:
        s.add(
            MemoryRow(
                id=identity,
                research_id=study,
                revision=revision(s, study) + 1,
                payload={**entry.model_dump(mode="json"), "cited_locations": addresses},
            )
        )
        s.commit()


def comparison_analysis(client, root, *runs):
    return ok(client.post(root + "/analyses", json=op(title="同题比较", code_run_ids=list(runs))))


def question_with_tables(analysis, *locations):
    return {
        "kind": "question",
        "text": "语系内的趋势如何？",
        "uses": [
            dict(analysis_id=analysis["id"], purpose=purpose, role=role, table=table)
            for purpose, role, table in locations
        ],
    }
