"""Final delivery follows a mandate's saved report and closure."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.app.storage import (
    MemoryRow,
    ReportRow,
    ResearchRecord,
)
from tests.fixtures.workspace import clients, create


@pytest.fixture
def delivery_lab(clients):
    a, b, _ = clients
    rid = create(a)["id"]
    service = a.app.state.relationships.research
    closure = {
        "outcome": "evidence_limited",
        "answer": "Saved answer",
        "stop_reason": "Evidence unavailable",
        "remaining_uncertainties": ["Missing source"],
    }
    entry = {
        "id": "closure",
        "kind": "decision",
        "text": "Original closure",
        "closure_review": closure,
    }
    with service.database.session() as s:
        research = s.get(ResearchRecord, rid)
        research.payload = {
            **research.payload,
            "delegations": [
                {
                    "id": "mandate",
                    "deliverable": "research",
                    "status": "completed",
                    "created_at": "2026-11-01",
                    "updated_at": "2026-11-04",
                }
            ],
        }
        s.add(
            ReportRow(
                id="final",
                research_id=rid,
                payload={
                    "final_for_delegation_id": "mandate",
                    "title": "Final",
                    "created_at": "2026-11-02",
                    "html": "large unused body",
                    "materials": {
                        "closure_record_id": "closure",
                        "records": [entry],
                        "results": [],
                    },
                },
            )
        )
        s.add(
            ReportRow(
                id="newest",
                research_id=rid,
                payload={"title": "New interim", "created_at": "2026-11-04", "materials": {}},
            )
        )
        s.add(MemoryRow(id="closure", research_id=rid, revision=1, payload=entry))
        s.commit()
    return a, b, rid, service, closure


def test_actual_final_report_without_tool_receipt_and_ownership(delivery_lab):
    a, b, rid, _, closure = delivery_lab
    response = a.get(f"/api/researches/{rid}/delivery")
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["report_id"] == "final"
    assert value["latest_report"] == {
        "id": "newest",
        "title": "New interim",
        "created_at": "2026-11-04",
    }
    assert value["closure"] == closure
    assert value["closure_status"] == "active"
    assert "materials" not in value and "html" not in value
    assert b.get(f"/api/researches/{rid}/delivery").status_code == 404


def test_new_mandate_suppresses_old_delivery(delivery_lab):
    a, _, rid, service, _ = delivery_lab
    with service.database.session() as s:
        r = s.get(ResearchRecord, rid)
        r.payload = {
            **r.payload,
            "delegations": [
                *r.payload["delegations"],
                {
                    "id": "new",
                    "deliverable": "research",
                    "created_at": "2026-11-03",
                    "updated_at": "2026-11-03",
                    "status": "active",
                },
            ],
        }
        s.commit()
    assert a.get(f"/api/researches/{rid}/delivery").json() is None


@pytest.mark.parametrize("action,status", [(None, "needs_review"), ("retire", "retired")])
def test_current_change_preserves_saved_closure(delivery_lab, action, status):
    a, _, rid, service, closure = delivery_lab
    with service.database.session() as s:
        row = s.get(MemoryRow, "closure")
        row.payload = {
            **row.payload,
            "status": "needs_review",
            "action": action,
            "closure_review": {**closure, "answer": "Current changed answer"},
        }
        s.commit()
    value = a.get(f"/api/researches/{rid}/delivery").json()
    assert value["closure"] == closure
    assert value["closure_status"] == status


def test_no_bound_report_does_not_guess(delivery_lab):
    a, _, rid, service, _ = delivery_lab
    with service.database.session() as s:
        row = s.get(ReportRow, "final")
        row.payload = {
            key: value for key, value in row.payload.items() if key != "final_for_delegation_id"
        }
        s.commit()
    assert a.get(f"/api/researches/{rid}/delivery").json() is None


def test_saved_artifacts_keep_original_targets(delivery_lab):
    from grammosaic.app.storage import (
        CodeRunRow,
        RelationshipJobRow,
        RelationshipPlanRow,
        RelationshipResultRow,
    )

    a, _, rid, service, _ = delivery_lab
    with service.database.session() as s:
        s.add(CodeRunRow(id="code", research_id=rid, operation_id="op", payload={}))
        s.add(RelationshipPlanRow(id="plan", research_id=rid, revision=1, payload={}))
        s.flush()
        seal = {"input_id": "input", "input_job_id": "source", "content_result_id": "content"}
        s.add(RelationshipJobRow(id="source", kind="input", status="ready", generation=1, research_id=rid,
                                 plan_id="plan", binding={}, payload={"input_id": "input"}))
        s.add(
            RelationshipJobRow(
                id="run",
                research_id=rid,
                plan_id="plan",
                kind="run",
                status="succeeded",
                generation=1,
                payload={**seal, "result_handle": "result"},
                binding={},
            )
        )
        s.flush()
        s.add(
            RelationshipResultRow(
                id="result",
                run_id="run",
                payload={**seal, "generation": 1},
            )
        )
        row = s.get(ReportRow, "final")
        row.payload = {
            **row.payload,
            "materials": {
                **row.payload["materials"],
                "results": [
                    {"result_handle": "result", "input_id": "input", "content_result_id": "content"}
                ],
                "narrative": {
                    "findings": [
                        {
                            "artifacts": [
                                {
                                    "run_id": "code",
                                    "name": "figure.svg",
                                    "caption": "Original figure",
                                },
                                {"run_id": "foreign", "name": "secret.svg"},
                            ]
                        }
                    ]
                },
            },
        }
        s.commit()
    artifacts = a.get(f"/api/researches/{rid}/delivery").json()["artifacts"]
    assert artifacts == [
        {
            "label": "Original figure",
            "target": {"kind": "code", "id": "code", "artifact_name": "figure.svg"},
        },
        {"label": "原分析结果", "target": {"kind": "job", "id": "run", "artifact_name": None}},
    ]


def test_superseded_closure_retains_saved_answer(delivery_lab):
    a, _, rid, service, closure = delivery_lab
    with service.database.session() as s:
        s.add(
            MemoryRow(
                id="replacement",
                research_id=rid,
                revision=2,
                payload={
                    "id": "replacement",
                    "kind": "decision",
                    "text": "Replacement",
                    "action": "correct",
                    "supersedes": "closure",
                },
            )
        )
        s.commit()
    value = a.get(f"/api/researches/{rid}/delivery").json()
    assert value["closure"] == closure
    assert value["closure_status"] == "superseded"
    assert value["replacement_record_id"] == "replacement"


def test_mandate_cannot_read_foreign_report(delivery_lab):
    a, _, rid, service, _ = delivery_lab
    other = create(a)["id"]
    with service.database.session() as s:
        row = s.get(ReportRow, "final")
        row.research_id = other
        s.commit()
    assert a.get(f"/api/researches/{rid}/delivery").json() is None


def test_latest_saved_report_is_strictly_later_and_owned(delivery_lab):
    a, _, rid, service, closure = delivery_lab
    other = create(a)["id"]
    with service.database.session() as s:
        s.get(ReportRow, "newest").research_id = other
        s.add(
            ReportRow(
                id="same-time",
                research_id=rid,
                payload={
                    "title": "Same timestamp",
                    "created_at": "2026-11-02",
                    "materials": {},
                },
            )
        )
        s.add(
            ReportRow(
                id="older",
                research_id=rid,
                payload={
                    "title": "Old report",
                    "created_at": "2026-11-01",
                    "materials": {},
                },
            )
        )
        s.commit()
    value = a.get(f"/api/researches/{rid}/delivery").json()
    assert value["latest_report"] is None
    assert value["report_id"] == "final"
    assert value["closure"] == closure


def test_latest_saved_report_only_projects_identity_without_inheriting_closure(delivery_lab):
    a, _, rid, service, closure = delivery_lab
    with service.database.session() as s:
        for identity in ("later-a", "later-z"):
            s.add(
                ReportRow(
                    id=identity,
                    research_id=rid,
                    payload={
                        "title": identity,
                        "created_at": "2026-11-05",
                        "html": "large unpublished reading body",
                        "materials": {
                            "closure_record_id": "different",
                            "records": [],
                            "evidence": [{"large": [1] * 10000}],
                        },
                    },
                )
            )
        s.commit()
    value = a.get(f"/api/researches/{rid}/delivery").json()
    assert value["latest_report"] == {
        "id": "later-z",
        "title": "later-z",
        "created_at": "2026-11-05",
    }
    assert value["report_id"] == "final"
    assert value["delegation_id"] == "mandate"
    assert value["closure_record_id"] == "closure"
    assert value["closure"] == closure
    assert value["artifacts"] == []


def test_result_delivery_uses_saved_mandate_and_published_generation(delivery_lab):
    from grammosaic.app.storage import (
        RelationshipJobRow,
        RelationshipPlanRow,
        RelationshipResultRow,
    )
    from grammosaic.research.delivery import research_deliveries

    _, _, rid, service, _ = delivery_lab
    with service.database.session() as session:
        research = session.get(ResearchRecord, rid)
        research.payload = {**research.payload, "delegations": [
            {"deliverable": "analysis_result", "task_id": task, "plan": {"title": "Frozen comparison"},
             "result": {"kind": "result", "result_handle": handle}}
            for task, handle in [("explainer", "published"), ("earlier", "old")]
        ]}
        session.add(RelationshipPlanRow(id="spec", research_id=rid, revision=1, payload={}))
        session.flush()
        session.add(RelationshipJobRow(id="prepared", research_id=rid, plan_id="spec", kind="input",
                    status="ready", generation=1, binding={}, payload={"input_id": "input-id"}))
        published = {
            "input_job_id": "prepared", "input_id": "input-id", "content_result_id": "sealed",
        }
        session.add(RelationshipJobRow(id="fit", research_id=rid, plan_id="spec", kind="run",
                    status="running", generation=2, binding={},
                    payload={"result_handle": "published", **published}))
        session.flush()
        for identity, generation in [("old", 1), ("published", 2)]:
            session.add(RelationshipResultRow(id=identity, run_id="fit",
                        payload={"generation": generation, **published}))
        session.flush()
        products = research_deliveries(session, research).by_task
        assert "earlier" not in products
        item, = products["explainer"]
        assert (item.label, item.target.id, item.target.result_id) == ("Frozen comparison", "fit", "published")
        row = session.get(RelationshipResultRow, "published")
        row.payload = {**row.payload, "input_id": "changed"}
        assert "explainer" not in research_deliveries(session, research).by_task


def test_corrected_finding_opens_the_cited_figure_from_an_earlier_run(delivery_lab):
    from grammosaic.app.storage import CodeRunRow
    from grammosaic.research.delivery import research_deliveries

    _, _, rid, service, _ = delivery_lab
    with service.database.session() as session:
        research = session.get(ResearchRecord, rid)
        session.add(CodeRunRow(id="figures", operation_id="draw", research_id=rid, payload={
            "status": "succeeded", "artifacts": [
                {"name": name, "view": {"title": name}} for name in ("one", "two")
            ],
        }))
        session.add(MemoryRow(id="correction", research_id=rid, revision=2, payload={
            "source_task": "follow-up", "record_type": "finding", "supersedes": "original",
            "targets": [{"kind": "code", "id": "figures", "artifact_name": "two"}],
        }))
        session.flush()
        item, = research_deliveries(session, research).by_task["follow-up"]
        assert (item.target.kind, item.target.id, item.target.artifact_name) == ("code", "figures", "two")
        assert item.artifact_category == "figure"


def test_task_product_types_follow_original_metadata_even_when_names_suggest_otherwise(delivery_lab):
    from grammosaic.app.storage import CodeRunRow
    from grammosaic.research.delivery import research_deliveries

    _, _, rid, service, _ = delivery_lab
    with service.database.session() as session:
        research = session.get(ResearchRecord, rid)
        session.add(CodeRunRow(id="unclear-names", operation_id="save", research_id=rid, payload={
            "status": "succeeded", "source_task": "source", "title": "Sample checks", "artifacts": [
                {"name": "frequencies.png", "media_type": "text/csv"},
                {"name": "distribution.csv", "media_type": "image/webp"},
                {"name": "pairing.json", "media_type": "application/json", "pairing_counts": {}},
            ],
        }))
        session.flush()
        products = research_deliveries(session, research).by_task["source"]
        assert {item.target.artifact_name: item.artifact_category for item in products} == {
            "frequencies.png": "table", "distribution.csv": "figure", "pairing.json": "work",
        }


def test_reply_file_citation_resolves_across_turns_without_reassigning_delivery(clients):
    from urllib.parse import quote

    from grammosaic.app.storage import CodeRunRow
    from grammosaic.assistant.tasks.session import new_turn

    client, other, _ = clients
    study = create(client)
    rid = study["id"]
    service = client.app.state.relationships.research
    base = f"/api/researches/{rid}/code-runs/original/files/"
    public, private = "data/语言 名单.csv", "internal/private.csv"
    href = "\u200b" + base + quote(public)
    with service.database.session() as session:
        research = session.get(ResearchRecord, rid)
        source = new_turn(session, research, owner=research.owner_id, question="原分析", resources={})
        source.status = "stopped"
        session.add(CodeRunRow(id="original", research_id=rid, operation_id="run",
            payload={"status": "succeeded", "execution_origin": {"task_id": source.id},
                     "artifacts": [{"name": name, "url": base + quote(name),
                                    "media_type": "text/csv", "size": 12} for name in (public, private)]}))
        text = f"[清单]({href}) [私有]({base}{private}) [无原件]({base}absent.csv)"
        followup = new_turn(session, research, owner=research.owner_id, question="核对", resources={},
                            parent_id=source.id, extra={"input": study, "result": {"text": text}})
        followup.status = "succeeded"
        task_id = followup.id
        session.commit()
    root = f"/api/researches/{rid}/tasks"
    for response in (client.get(f"{root}/{task_id}"), client.get(root, params={"view": "workbench"})):
        assert response.status_code == 200, response.text
        value = response.json()
        task = next(t for t in value if t["id"] == task_id) if isinstance(value, list) else value
        link, = task["reply_links"].values()
        assert (link["id"], link["artifact_name"]) == ("original", public)
        assert not task["products"]
    assert other.get(f"{root}/{task_id}").status_code == 404
