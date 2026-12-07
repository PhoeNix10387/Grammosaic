"""The graph projects shared records without inventing work or retaining withdrawn support."""

from types import SimpleNamespace

import pytest

from grammosaic.app.storage import CodeRunRow
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.path import read
from grammosaic.research.records import read_records
from tests.fixtures.workspace import clients as clients  # noqa: F401
from tests.fixtures.workspace import create


@pytest.fixture
def record_path(clients, monkeypatch):
    a, _, _ = clients
    research = create(a)
    service = a.app.state.relationships.research
    owner = a.get("/api/auth/me").json()["id"]
    entries = []
    calls = []

    def shared(session, record, discussion_target=None):
        calls.append((record.id, discussion_target))
        return entries

    monkeypatch.setattr("grammosaic.research.records.read_records", shared)
    with service.database.session() as session:
        for identity in ("first", "contrast"):
            session.add(
                CodeRunRow(
                    id=identity,
                    research_id=research["id"],
                    operation_id=identity,
                    payload={
                        "title": identity,
                        "status": "succeeded",
                        "source_refs": [],
                        "files": [],
                        "artifacts": [{"name": "plot.view.json", "sha256": identity}],
                    },
                )
            )
        session.commit()
    return SimpleNamespace(
        service=service,
        owner=owner,
        research=research,
        entries=entries,
        calls=calls,
        shared_reader=read_records,
    )


def entry(identity, **values):
    return MemoryEntry(id=identity, kind="evidence", text="Full original explanation", **values)


def test_closure_stored_as_finding_remains_a_reason_in_historical_graph(record_path):
    lab = record_path
    lab.entries.extend([
        entry("current", record_type="finding", summary="Current scoped finding"),
        entry("closed", record_type="finding", summary="Delivery scope",
              related_record_ids=["current"],
              closure_review={"outcome": "evidence_limited", "answer": "Scoped answer",
                              "stop_reason": "No further in-scope check is needed."}),
        entry("old", record_type="finding", status="superseded", superseded_by="current"),
    ])
    nodes = {node.record_id: node for node in read(lab.service, lab.owner, lab.research["id"]).nodes
             if node.record_id}
    assert nodes["closed"].role == "reason"
    assert nodes["current"].role == "finding" and nodes["current"].status == "active"
    assert nodes["old"].status == "superseded"


def test_shared_record_identity_title_summary_targets_and_related_basis(record_path):
    lab = record_path
    finding = entry(
        "original",
        title="发现局部不足",
        summary="实际样本中仍有不足",
        qualification="只适用于原样本",
        limitations=["完整解释中保留的科学限制"],
        targets=[{"kind": "code", "id": "first", "artifact_name": "plot.view.json"}],
        evidence_objects=[{"kind": "code", "id": "first", "artifact_name": "plot.view.json", "selection_ids": ["group-A"]}],
    )
    reason = entry(
        "why-contrast",
        record_type="reason",
        title="检查解释差异",
        summary="针对同一样本的解释进行检查",
        related_record_ids=[finding.id],
        targets=[{"kind": "code", "id": "contrast"}],
        motivates=[{"kind": "code", "id": "contrast"}],
    )
    lab.entries.extend([finding, reason])
    graph = read(lab.service, lab.owner, lab.research["id"])
    nodes = {node.id: node for node in graph.nodes}
    assert lab.calls == [(lab.research["id"], None)]
    assert nodes["finding:original"].record_id == finding.id
    assert nodes["finding:original"].title == finding.title
    assert nodes["finding:original"].summary == finding.summary
    assert nodes["finding:original"].qualification == finding.qualification
    assert nodes["finding:original"].limitations == finding.limitations
    assert "Full original" not in nodes["finding:original"].summary
    assert nodes["finding:original"].target.artifact_name == "plot.view.json"
    assert nodes["finding:original"].target.selection_ids == ["group-A"]
    assert nodes["finding:why-contrast"].role == "reason"
    assert nodes["code:contrast"].role == "record"
    assert any(
        edge.source == "finding:original"
        and edge.target == "finding:why-contrast"
        and edge.kind == "basis"
        for edge in graph.edges
    )
    assert any(
        edge.source == "finding:why-contrast"
        and edge.target == "code:contrast"
        and edge.kind == "motivates"
        for edge in graph.edges
    )
    assert not any(
        edge.source == "code:contrast" and edge.target == "finding:why-contrast"
        for edge in graph.edges
    )


def test_mid_turn_correction_removes_superseded_reason_from_active_support(record_path):
    lab = record_path
    original = entry(
        "old",
        record_type="reason",
        summary="原推进理由",
        targets=[{"kind": "code", "id": "first"}],
        motivates=[{"kind": "code", "id": "contrast"}],
    )
    lab.entries.append(original)
    before = read(lab.service, lab.owner, lab.research["id"])
    assert any(edge.source == "finding:old" and edge.kind == "motivates" for edge in before.edges)
    original.status = "superseded"
    correction = entry(
        "corrected",
        record_type="expert_guidance",
        summary="专家纠正了原解释",
        action="correct",
        supersedes=original.id,
        targets=original.targets,
        related_record_ids=[original.id],
    )
    lab.entries.append(correction)
    after = read(lab.service, lab.owner, lab.research["id"])
    nodes = {node.id: node for node in after.nodes}
    assert nodes["finding:old"].status == "superseded"
    assert nodes["finding:corrected"].target.id == "first"
    assert nodes["finding:corrected"].summary == correction.summary
    assert not any(edge.source == "finding:old" and edge.kind != "revises" for edge in after.edges)
    assert any(
        edge.source == "finding:old"
        and edge.target == "finding:corrected"
        and edge.kind == "revises"
        for edge in after.edges
    )
    assert next(node for node in before.nodes if node.id == "finding:old").status == "active"


def test_suggested_work_and_unexecuted_plan_never_manufacture_a_work_node(record_path):
    from grammosaic.app.storage import RelationshipJobRow, RelationshipPlanRow
    from grammosaic.research.objects import WorkspacePlan

    lab = record_path
    with lab.service.database.session() as session:
        research = lab.service.owned(session, lab.owner, lab.research["id"])
        research.payload = {
            **research.payload,
            "plans": [
                WorkspacePlan(id="not-executed", version=1, scope=None).model_dump(mode="json")
            ],
            "analyses": [
                {"id": "growing-analysis", "title": "相关研究", "code_run_ids": ["first"]}
            ],
        }
        session.commit()
    lab.entries.append(
        entry(
            "pending",
            record_type="reason",
            summary="值得继续检查",
            targets=[{"kind": "plan", "id": "not-executed"}],
            motivates=[{"kind": "plan", "id": "not-executed"}],
        )
    )
    lab.entries.append(
        entry(
            "group-note",
            summary="关于整项分析的内容关联",
            targets=[{"kind": "analysis", "id": "growing-analysis"}],
            motivates=[{"kind": "analysis", "id": "growing-analysis"}],
        )
    )
    graph = read(lab.service, lab.owner, lab.research["id"])
    reason = next(node for node in graph.nodes if node.record_id == "pending")
    assert reason.target.kind == "plan" and reason.target.id == "not-executed"
    assert not any(node.id in {"code:not-started", "plan:not-executed"} for node in graph.nodes)
    assert not any(edge.kind == "motivates" for edge in graph.edges)
    assert not any(edge.target == "finding:group-note" for edge in graph.edges)

    # The same mutable plan/group later acquires real work. That does not make
    # an earlier content association evidence or a reason for those exact runs.
    with lab.service.database.session() as session:
        research = lab.service.owned(session, lab.owner, lab.research["id"])
        method = {**research.payload["plans"][0], "version": 2}
        research.payload = {
            **research.payload,
            "plans": [method],
            "analyses": [
                {
                    **research.payload["analyses"][0],
                    "code_run_ids": ["first", "later-code"],
                    "relationship_plan_ids": ["later-plan"],
                }
            ],
        }
        frozen = {
            "id": "later-plan",
            "research_id": research.id,
            "revision": 2,
            "workspace_plan": method,
        }
        session.add(
            RelationshipPlanRow(
                id="later-plan", research_id=research.id, revision=2, payload=frozen
            )
        )
        session.flush()
        for identity, kind, payload in [
            ("later-input", "input", {"input_id": "later-data"}),
            ("later-run", "run", {"input_id": "later-data", "input_job_id": "later-input"}),
        ]:
            session.add(
                RelationshipJobRow(
                    id=identity,
                    research_id=research.id,
                    plan_id="later-plan",
                    kind=kind,
                    status="ready" if kind == "input" else "running",
                    generation=1,
                    binding={"plan": frozen},
                    payload={"revision": 2, **payload},
                )
            )
        session.add(
            CodeRunRow(
                id="later-code",
                research_id=research.id,
                operation_id="later",
                payload={
                    "title": "后来开展的工作",
                    "status": "running",
                    "source_refs": [],
                    "files": [],
                    "artifacts": [],
                },
            )
        )
        session.commit()
    later = read(lab.service, lab.owner, lab.research["id"])
    assert any(node.target and node.target.id == "later-run" for node in later.nodes)
    assert any(node.id == "code:later-code" for node in later.nodes)
    assert not any(
        edge.source in {"finding:pending", "finding:group-note"}
        or edge.target in {"finding:pending", "finding:group-note"}
        for edge in later.edges
    )


def test_saved_record_and_mid_turn_replacement_are_the_shared_graph_source(
    record_path, monkeypatch
):
    from grammosaic.app.storage import TaskRow
    from grammosaic.research.records import SaveResearchRecord, save
    from tests.fixtures.workspace import op

    lab = record_path
    monkeypatch.setattr("grammosaic.research.records.read_records", lab.shared_reader)
    with lab.service.database.session() as session:
        session.add(
            TaskRow(
                id="recording",
                research_id=lab.research["id"],
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={"input": {"id": lab.research["id"]}},
            )
        )
        session.commit()
    task_context = {"task_id": "recording", "generation": 1}
    reason = save(
        lab.service,
        lab.owner,
        lab.research["id"],
        SaveResearchRecord(
            **op(
                record_type="reason",
                title="检查局部解释",
                summary="对原解释开展针对性对照",
                content="这是有意保留的完整研究理由，不复制原数值。",
                basis="researcher_decision",
                targets=[{"kind": "code", "id": "first"}],
                motivates=[{"kind": "code", "id": "contrast"}],
            )
        ),
        task_context=task_context,
    )
    initial = read(lab.service, lab.owner, lab.research["id"])
    projected = next(node for node in initial.nodes if node.record_id == reason.id)
    with lab.service.database.session() as session:
        research = lab.service.owned(session, lab.owner, lab.research["id"])
        canonical = next(
            entry for entry in read_records(session, research) if entry.id == reason.id
        )
    assert (projected.title, projected.summary) == (canonical.title, canonical.summary)
    assert projected.target.id == "first"
    assert reason.source_task == "recording"
    replacement = save(
        lab.service,
        lab.owner,
        lab.research["id"],
        SaveResearchRecord(
            **op(
                record_type="reason",
                title="更正对照理由",
                summary="专家澄清后限定原对照目的",
                content="保留实际对照，只更正为何开展它的说明。",
                basis="researcher_decision",
                action="correct",
                supersedes=reason.id,
            )
        ),
        task_context=task_context,
    )
    current = read(lab.service, lab.owner, lab.research["id"])
    revised = next(node for node in current.nodes if node.record_id == replacement.id)
    assert revised.title == replacement.title and revised.summary == replacement.summary
    assert revised.target == projected.target
    assert (
        next(node for node in current.nodes if node.record_id == reason.id).status == "superseded"
    )
    assert not any(
        edge.source == projected.id and edge.kind == "motivates" for edge in current.edges
    )
    assert any(
        edge.source == revised.id and edge.target == "code:contrast" and edge.kind == "motivates"
        for edge in current.edges
    )
    assert projected.status == "active"  # The already read projection remains a real snapshot.
    with lab.service.database.session() as session:
        assert session.get(TaskRow, "recording").status == "running"


@pytest.mark.parametrize("judgment_kind", ["hypothesis", "observation", "interpretation"])
def test_path_preserves_judgment_without_inventing_work(record_path, judgment_kind):
    lab = record_path
    lab.entries.append(entry("judgment", judgment_kind=judgment_kind, research_question="Why?"))
    graph = read(lab.service, lab.owner, lab.research["id"])
    saved = next(node for node in graph.nodes if node.record_id == "judgment")
    assert saved.judgment_kind == judgment_kind
    assert saved.status == "active"
    assert not graph.edges


def test_explicit_objection_is_not_support_or_automatic_revision(record_path):
    lab = record_path
    lab.entries.extend(
        [
            entry("answer", status="superseded"),
            entry("question", challenges_record_ids=["answer"], summary="Check scope"),
            entry("new-answer", supersedes="answer", action="correct"),
        ]
    )
    graph = read(lab.service, lab.owner, lab.research["id"])
    assert any(
        e.source == "finding:question" and e.target == "finding:answer" and e.kind == "challenges"
        for e in graph.edges
    )
    assert not any(
        e.source == "finding:question" and e.target == "finding:new-answer" for e in graph.edges
    )
    assert any(
        e.source == "finding:answer" and e.target == "finding:new-answer" and e.kind == "revises"
        for e in graph.edges
    )


def test_only_saved_review_treatment_with_real_records_enters_path(record_path):
    from grammosaic.app.storage import TaskRow

    lab = record_path
    lab.entries.extend(
        [
            entry("original", status="superseded"),
            entry(
                "treatment",
                supersedes="original",
                action="correct",
                targets=[{"kind": "code", "id": "first"}],
                summary="Scope narrowed",
            ),
        ]
    )
    with lab.service.database.session() as session:
        for identity, resolution in [
            ("initial-read", None),
            ("retry", None),
            ("no-change", {"record_ids": [], "responses": [], "summary": "No concern"}),
            (
                "missing",
                {
                    "record_ids": ["missing"],
                    "responses": [{"disposition": "revised"}],
                    "summary": "Not present",
                },
            ),
            (
                "meaningful",
                {
                    "record_ids": ["treatment"],
                    "responses": [
                        {
                            "concern_index": 0,
                            "disposition": "revised",
                            "reason": "Restrict interpretation",
                        }
                    ],
                    "summary": "Scope narrowed after checking original claim",
                },
            ),
        ]:
            session.add(
                TaskRow(
                    id=identity,
                    research_id=lab.research["id"],
                    kind="research",
                    status="succeeded",
                    version=1,
                    generation=0,
                    payload={
                        "worker": {
                            "title": "Scope review",
                            "review": {"nodes": {"finding:original": "stamp"}},
                        },
                        "created_at": "2026-11-04T10:00:00Z",
                        "review_resolution": resolution,
                    },
                )
            )
        session.commit()
    graph = read(lab.service, lab.owner, lab.research["id"])
    reviews = [n for n in graph.nodes if n.role == "review"]
    assert len(reviews) == 1
    review = reviews[0]
    assert review.id == "review:meaningful"
    assert review.record_id == "treatment"
    assert review.target.kind == "code" and review.target.id == "first"
    assert any(
        e.source == "finding:original" and e.target == review.id and e.kind == "uses"
        for e in graph.edges
    )
    assert any(
        e.source == review.id and e.target == "finding:treatment" and e.kind == "basis"
        for e in graph.edges
    )
    with lab.service.database.session() as session:
        original = session.get(TaskRow, "meaningful")
        session.add(
            TaskRow(
                id="a-successful-retry",
                research_id=lab.research["id"],
                kind="research",
                status="succeeded",
                version=1,
                generation=0,
                payload={**original.payload, "created_at": "2026-11-04T11:00:00Z"},
            )
        )
        session.commit()
    assert read(lab.service, lab.owner, lab.research["id"]) == graph


def test_report_groups_use_exact_sources_and_keep_original_documents(record_path):
    from grammosaic.app.storage import ReportRow

    lab = record_path
    lab.entries.extend([entry("a"), entry("b")])
    with lab.service.database.session() as session:
        for identity, records, refs, artifact in [
            ("first", ["a", "b"], ["original:1", "original:2"], "plot.view.json"),
            ("copy", ["b", "a"], ["original:2", "original:1"], "plot.view.json"),
            ("changed-record", ["a"], ["original:1", "original:2"], "plot.view.json"),
            ("changed-evidence", ["a", "b"], ["original:3"], "plot.view.json"),
            ("changed-artifact", ["a", "b"], ["original:1", "original:2"], "other.csv"),
        ]:
            session.add(
                ReportRow(
                    id=identity,
                    research_id=lab.research["id"],
                    payload={
                        "title": identity,
                        "created_at": identity,
                        "materials": {
                            "records": [{"id": value} for value in records],
                            "evidence": [{"reference": value} for value in refs],
                            "narrative": {
                                "findings": [
                                    {
                                        "artifacts": [
                                            {
                                                "run_id": "first",
                                                "name": artifact,
                                                "caption": identity,
                                            },
                                        ]
                                    }
                                ]
                            },
                        },
                    },
                )
            )
        session.commit()
    graph = read(lab.service, lab.owner, lab.research["id"])
    reports = {n.target.id: n for n in graph.nodes if n.role == "report"}
    assert len(reports) == 5
    assert reports["first"].report_group == reports["copy"].report_group
    assert len({n.report_group for n in reports.values()}) == 4
