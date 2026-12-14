"""Owned path projection, using only isolated saved rows and explicit identities."""

# ruff: noqa: F401,F811
from copy import deepcopy
from types import SimpleNamespace

import pytest

from grammosaic.app.storage import (
    ArtifactRow,
    CodeRunRow,
    CommonSampleRow,
    MemoryRow,
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    ReportRow,
    ResearchRecord,
    TaskRow,
    VisualizationRow,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.path import read, read_selection
from tests.fixtures.workspace import clients, create


@pytest.fixture
def path_lab(clients):
    a, b, _ = clients
    research = create(a)
    service = a.app.state.relationships.research
    owner = a.get("/api/auth/me").json()["id"]
    material = {
        "id": "m",
        "name": "Original measurement",
        "measurement": {"id": "db:one", "sha256": "original"},
        "scope": {"kind": "language"},
    }
    with service.database.session() as s:
        record = s.get(ResearchRecord, research["id"])
        record.payload = {
            **record.payload,
            "materials": [material],
            "analyses": [
                {
                    "id": "analysis",
                    "title": "One analysis",
                    "relationship_plan_ids": ["p1", "p2", "p3"],
                }
            ],
        }
        s.add(
            TaskRow(
                id="task",
                research_id=research["id"],
                kind="assistant",
                status="running",
                version=1,
                generation=1,
                payload={"input": {"id": research["id"]}},
            )
        )
        s.commit()
    return SimpleNamespace(
        a=a, b=b, research=research, service=service, owner=owner, material=material
    )


def model(o, suffix, *, input_id=None, status="succeeded", reason=None, candidates=()):
    rid = o.research["id"]
    pid, iid, run, result = "p" + suffix, "i" + suffix, "run" + suffix, "r" + suffix
    content = input_id or "input" + suffix
    method = {
        "id": "method" + suffix,
        "title": "Saved model " + suffix,
        "variables": [o.material, *candidates],
        "definition": {"y_id": o.material["measurement"]["id"], "terms": []},
        "choice_reasons": [reason] if reason else [],
    }
    frozen = {"id": pid, "research_id": rid, "revision": 1, "workspace_plan": method}
    with o.service.database.session() as s:
        s.add(RelationshipPlanRow(id=pid, research_id=rid, revision=1, payload=frozen))
        s.flush()
        s.add(
            RelationshipJobRow(
                id=iid,
                research_id=rid,
                plan_id=pid,
                kind="input",
                status="ready",
                generation=1,
                binding={"plan": frozen},
                payload={"revision": 1, "input_id": content, "created_at": "2026-01-01"},
            )
        )
        s.add(
            RelationshipJobRow(
                id=run,
                research_id=rid,
                plan_id=pid,
                kind="run",
                status=status,
                generation=1,
                binding={"plan": frozen},
                payload={
                    "revision": 1,
                    "input_job_id": iid,
                    "input_id": content,
                    "content_result_id": "content" + suffix,
                    "result_handle": result if status == "succeeded" else None,
                    "created_at": "2026-01-02",
                    "error": "Original failure" if status == "failed" else None,
                },
            )
        )
        s.flush()
        if status == "succeeded":
            s.add(
                RelationshipResultRow(
                    id=result,
                    run_id=run,
                    payload={
                        "generation": 1,
                        "input_job_id": iid,
                        "input_id": content,
                        "content_result_id": "content" + suffix,
                    },
                )
            )
        s.commit()
    return {"result_id": result, "input_id": content, "content_result_id": "content" + suffix}


def artifact(o, ref, tool, args, value=None, task_id="task"):
    data = {"value": value or {}}
    request = args
    if tool == "analysis.result":
        request = {"result_id": args["result_id"]}
        data["binding"] = {
            "analysis_result": args["result_id"],
            "analysis_input_id": args["input_id"],
            "analysis_content_result_id": args["content_result_id"],
        }
    elif tool == "analysis.model_comparison":
        request = {side: {"result_id": args[side]["result_id"]} for side in ("left", "right")}
        data["value"] = {**data["value"], **args}
    with o.service.database.session() as s:
        s.add(
            ArtifactRow(
                task_id=task_id,
                ref=ref,
                payload={
                    "research_id": o.research["id"],
                    "result_ref": ref,
                    "tool": tool,
                    "status": "ok",
                    "input": request,
                    "data": data,
                },
            )
        )
        s.commit()


def test_empty_research_and_selection_require_owned_access(path_lab):
    o = path_lab
    path = read(o.service, o.owner, o.research["id"])
    assert path.nodes == path.edges == []
    overview = read_selection(o.service, o.owner, o.research["id"])
    assert overview.node is overview.edge is None and overview.nodes == []
    foreign_owner = o.b.get("/api/auth/me").json()["id"]
    with pytest.raises(NotFoundError):
        read(o.service, foreign_owner, o.research["id"])
    with pytest.raises(NotFoundError):
        read_selection(o.service, o.owner, o.research["id"], node_id="missing")


def test_routine_checks_stay_with_judgment_without_extra_path_nodes(path_lab):
    from grammosaic.research.memory_contracts import MemoryEntry

    o = path_lab
    finding = MemoryEntry(
        id="observed",
        kind="evidence",
        record_type="finding",
        text="Observed sample only",
        basis="program_fact",
    )
    change = MemoryEntry(
        id="changed",
        kind="decision",
        record_type="reason",
        text="Material explanation changed",
        operation={"name": "material_adoption_changed"},
    )
    review = MemoryEntry(
        id="reviewed",
        kind="decision",
        record_type="reason",
        text="The original sample statement remains applicable.",
        judgment_review={
            "reviewed_record_id": "observed",
            "trigger_record_ids": ["changed"],
            "outcome": "retain",
            "reason": "The original sample statement remains applicable.",
        },
    )
    with o.service.database.session() as session:
        for revision, item in enumerate([finding, change, review], 1):
            session.add(
                MemoryRow(
                    id=item.id,
                    research_id=o.research["id"],
                    revision=revision,
                    payload=item.model_dump(mode="json"),
                )
            )
        session.commit()
    path = read(o.service, o.owner, o.research["id"])
    assert {node.record_id for node in path.nodes} == {"observed"}
    assert path.nodes[0].judgment_checks[0].record_id == "reviewed"
    assert path.edges == []


def test_input_uses_only_selected_roles_not_other_saved_candidates(path_lab):
    o = path_lab
    unused = {**o.material, "id": "unused", "name": "Candidate", "measurement": {"id": "db:two"}}
    model(o, "1", candidates=[unused])
    path = read(o.service, o.owner, o.research["id"])
    nodes = {n.id: n for n in path.nodes}
    assert [nodes[e.source].title for e in path.edges if e.target == "input:input1"] == [
        o.material["name"]
    ]


def test_old_view_and_remounted_input_keep_their_adopted_version(path_lab):
    o = path_lab
    rid = o.research["id"]
    old = {**o.material, "adoption": {"id": "m", "digest": "a" * 64}}
    new = {**old, "adoption": {"id": "m", "digest": "b" * 64}, "included_codes": ["0"]}
    with o.service.database.session() as s:
        record = s.get(ResearchRecord, rid)
        record.payload = {**record.payload, "materials": [{**new, "name": "Renamed"}]}
        for name, value in (("before", old), ("after", new)):
            s.add(VisualizationRow(id=name, research_id=rid, operation_id=name, payload={
                "title": name, "materials": [value], "created_at": "2026-01-01",
            }))
        s.add(CodeRunRow(id="reuse", research_id=rid, operation_id="reuse", payload={
            "title": "reuse", "status": "succeeded", "files": [{"kind": "run_input"}],
            "resolved_files": [{"kind": "materials", "provenance": {"materials": [old]}}],
        }))
        s.commit()
    path = read(o.service, o.owner, rid)
    nodes = {n.id: n for n in path.nodes}
    inputs = {e.target: nodes[e.source] for e in path.edges if e.kind in {"uses", "available"}}
    assert [e.kind for e in path.edges if e.target == "code:reuse"] == ["available"]
    before, after = inputs["visualization:before"], inputs["visualization:after"]
    assert before.id == inputs["code:reuse"].id != after.id
    assert (before.target.kind, before.target.id) == ("visualization", "before")
    assert (after.target.kind, after.target.id) == ("material", "m")


def test_overview_preserves_cited_exact_sample_without_substituting_its_parent(path_lab):
    from grammosaic.research.history_reading import _question_findings
    from grammosaic.research.memory_contracts import MemoryEntry

    o = path_lab
    rid = o.research["id"]
    ref = "sample:" + "a" * 64
    exact = ref + "/exact_glottocode"
    finding = MemoryEntry(
        id="count", kind="evidence", record_type="finding", text="Observed counts",
        title="Paired sample", summary="Compare full and exact matches",
        evidence_objects=[
            {"kind": "common_sample", "id": key}
            for key in [exact, ref, ref + "/unknown", "absent"]
        ],
    )
    with o.service.database.session() as s:
        s.add(CommonSampleRow(research_id=rid, ref=ref, members=b"never read", basis={
            "unit": "language_society_pair",
            "counts": {"all": {"count": 110}, "exact_glottocode": {"count": 81}},
        }))
        s.flush()
        study = s.get(ResearchRecord, rid)
        overview, _ = _question_findings(s, study, {}, [], {}, [finding])
        assert [(e.target.id, e.title) for e in overview.findings[0].evidence] == [
            (exact, "精确匹配的共同样本"), (ref, "共同样本")
        ]


def test_remounted_common_sample_keeps_selection_and_input_weights(path_lab):
    o = path_lab
    rid = o.research["id"]
    ref = "sample:" + "a" * 64
    exact = ref + "/exact_glottocode"
    with o.service.database.session() as s:
        s.add(CommonSampleRow(research_id=rid, ref=ref, members=b"never read", basis={
            "unit": "language_society_pair",
            "counts": {"all": {"count": 110}, "exact_glottocode": {"count": 81}},
        }))
        for name, kind in (("first", "common_sample"), ("second", "run_input")):
            s.add(CodeRunRow(id=name, research_id=rid, operation_id=name, payload={
                "title": name, "status": "succeeded", "files": [{"kind": kind}],
                "resolved_files": [{"kind": "common_sample", "provenance": {
                    "sample_ref": sample, "weighting": weighting,
                }} for sample, weighting in ((ref, "members"), (exact, "equal_language"))],
            }))
        s.commit()
    path = read(o.service, o.owner, rid)
    targets = {n.target.id: n for n in path.nodes if n.target and n.target.kind == "common_sample"}
    for sample, count, detail in ((ref, 110, "每个样本成员"), (exact, 81, "每种语言")):
        assert str(count) in targets[sample].summary
        links = [e for e in path.edges if e.source == targets[sample].id]
        assert {e.target for e in links} == {"code:first", "code:second"}
        assert all(detail in e.reason and e.kind == "available" for e in links)
    assert targets[exact].target.sample_reading.weighting == "equal_language"


def test_shared_original_material_branches_to_distinct_inputs_and_explicit_reason(path_lab):
    o = path_lab
    left = model(o, "1")
    artifact(o, "result:first", "analysis.result", left)
    reason = {
        "field": "plan",
        "reason": "Original group diagnostic motivates a baseline contrast",
        "evidence_refs": ["result:first#/data/value/diagnostic"],
        "origin": {"actor": "assistant", "task_id": "task"},
    }
    model(o, "2", reason=reason)
    model(o, "3", status="failed")
    # Today's edited material and method must not replace any frozen execution.
    with o.service.database.session() as s:
        r = s.get(ResearchRecord, o.research["id"])
        r.payload = {
            **r.payload,
            "materials": [{**o.material, "measurement": {"id": "db:changed", "sha256": "new"}}],
            "plans": [{"id": "method1", "title": "Changed unsaved meaning"}],
        }
        s.commit()
    path = read(o.service, o.owner, o.research["id"])
    models = [n for n in path.nodes if n.id.startswith("model:")]
    assert len(models) == 3 and {n.analysis_id for n in models} == {"analysis"}
    assert {n.role for n in models} == {"analysis"}
    assert len([n for n in path.nodes if n.id.startswith("input:")]) == 3
    material = next(n for n in path.nodes if n.title == "Original measurement")
    assert len([e for e in path.edges if e.source == material.id]) == 3
    assert material.target.kind == "job"  # The original input, never today's edited material.
    assert not any("Changed" in n.title for n in path.nodes)
    failed = next(n for n in models if n.status == "failed")
    assert failed.summary == "Original failure"
    reason_node = next(n for n in path.nodes if n.role == "reason")
    assert len([n for n in path.nodes if n.role == "reason"]) == 1
    assert reason_node.record_id is not None
    assert reason_node.summary == reason["reason"]
    assert reason_node.role == "reason"
    assert material.role == "material"
    motivations = [e for e in path.edges if e.kind == "motivates"]
    assert len(motivations) == 1  # The frozen input/run copies share one research reason.
    motivation = motivations[0]
    assert next(n for n in models if n.id == motivation.target).target.id == "run2"
    assert motivation.source == reason_node.id and motivation.reason == reason["reason"]
    assert any(
        e.target == reason_node.id and e.reason == reason["evidence_refs"][0] for e in path.edges
    )
    assert not any(
        e.source in {n.id for n in models} and e.target in {n.id for n in models}
        for e in path.edges
    )


def test_same_actual_input_is_shared_and_run_generation_does_not_add_nodes(path_lab):
    o = path_lab
    model(o, "1", input_id="exact-shared")
    model(o, "2", input_id="exact-shared")
    before = read(o.service, o.owner, o.research["id"])
    with o.service.database.session() as s:
        job = s.get(RelationshipJobRow, "run1")
        job.generation += 1
        job.status = "running"
        s.commit()
    after = read(o.service, o.owner, o.research["id"])
    assert {n.id for n in before.nodes} == {n.id for n in after.nodes}
    assert len([n for n in after.nodes if n.id.startswith("input:")]) == 1
    assert len([e for e in after.edges if e.label == "使用原输入"]) == 2


@pytest.mark.parametrize("reference", ["result:comparison", "result:reopened"])
def test_comparison_and_report_join_exact_results_and_selection_is_one_hop(path_lab, reference):
    o = path_lab
    left, right = model(o, "1"), model(o, "2")
    artifact(o, "result:comparison", "analysis.model_comparison", {"left": left, "right": right})
    artifact(
        o, "result:reopened", "evidence.result", {"result_ref": "result:comparison#/data/value"}
    )
    with o.service.database.session() as s:
        s.add(
            ReportRow(
                id="report",
                research_id=o.research["id"],
                payload={
                    "title": "Synthesis",
                    "created_at": "2026-01-03",
                    "materials": {
                        "results": [
                            {
                                "result_handle": r["result_id"],
                                "input_id": r["input_id"],
                                "content_result_id": r["content_result_id"],
                            }
                            for r in (left, right)
                        ],
                        "records": [],
                        "evidence": [
                            {
                                "reference": reference,
                                "value": {"huge_scientific_array": []},
                            }
                        ],
                    },
                },
            )
        )
        s.commit()
    p = read(o.service, o.owner, o.research["id"])
    comparison = next(n for n in p.nodes if n.id.startswith("comparison:"))
    assert comparison.role == "comparison"
    assert next(n for n in p.nodes if n.id == "report:report").role == "report"
    comparison_inputs = {e.source for e in p.edges if e.target == comparison.id}
    assert comparison_inputs == {
        n.id
        for n in p.nodes
        if n.target and n.target.kind == "job" and n.target.id in {"run1", "run2"}
    }
    assert len(comparison_inputs) == 2
    assert any(
        e.source == comparison.id and e.target == "report:report" and e.reason == reference
        for e in p.edges
    )
    selected = read_selection(o.service, o.owner, o.research["id"], node_id=comparison.id)
    assert selected.node.id == comparison.id and selected.edge is None
    assert {n.id for n in selected.nodes} == {
        e.source if e.target == comparison.id else e.target for e in selected.edges
    }
    assert all(not n.id.startswith("input:") for n in selected.nodes)
    edge = selected.edges[0]
    selected_edge = read_selection(o.service, o.owner, o.research["id"], edge_id=edge.id)
    assert selected_edge.edge == edge and {n.id for n in selected_edge.nodes} == {
        edge.source,
        edge.target,
    }


@pytest.mark.parametrize("mutation", ["run_input", "result_input", "evidence_input"])
def test_inconsistent_original_input_bindings_are_not_merged(path_lab, mutation):
    o = path_lab
    result = model(o, "1")
    if mutation == "evidence_input":
        artifact(o, "result:bad", "analysis.result", {**result, "input_id": "other-input"})
    else:
        with o.service.database.session() as s:
            row = s.get(
                RelationshipJobRow if mutation == "run_input" else RelationshipResultRow,
                "run1" if mutation == "run_input" else "r1",
            )
            row.payload = {**row.payload, "input_id": "other-input"}
            s.commit()
    if mutation == "result_input":
        path = read(o.service, o.owner, o.research["id"])
        assert all(not n.target or n.target.result_id != "r1" for n in path.nodes)
        assert all(n.role != "comparison" for n in path.nodes)
        return
    with pytest.raises(ConflictError):
        read(o.service, o.owner, o.research["id"])


def test_foreign_reference_cannot_create_an_edge_even_when_researches_share_owner(path_lab):
    o = path_lab
    foreign = create(o.a)
    with o.service.database.session() as s:
        s.add(
            TaskRow(
                id="foreign-task",
                research_id=foreign["id"],
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={},
            )
        )
        s.add(
            CodeRunRow(
                id="local",
                research_id=o.research["id"],
                operation_id="local",
                payload={
                    "title": "Local work",
                    "status": "failed",
                    "error": "Kept failure",
                    "source_refs": [{"reference": "result:foreign"}],
                    "files": [],
                },
            )
        )
        s.add(
            CodeRunRow(
                id="foreign",
                research_id=foreign["id"],
                operation_id="foreign",
                payload={"title": "Other research", "status": "succeeded"},
            )
        )
        s.flush()
        s.add(
            ArtifactRow(
                task_id="foreign-task",
                ref="result:foreign",
                payload={
                    "research_id": foreign["id"],
                    "result_ref": "result:foreign",
                    "status": "ok",
                    "tool": "code.read",
                    "input": {"run_id": "foreign"},
                },
            )
        )
        s.commit()
    p = read(o.service, o.owner, o.research["id"])
    assert len(p.nodes) == 1 and p.nodes[0].summary == "Kept failure"
    assert p.edges == []


def test_published_finding_keeps_exact_refs_and_correction_status_after_task_failure(path_lab):
    o = path_lab
    with o.service.database.session() as s:
        s.add(
            CodeRunRow(
                id="code",
                research_id=o.research["id"],
                operation_id="code",
                payload={
                    "title": "Saved code work",
                    "artifacts": [{"name": "plot.view.json", "sha256": "original"}],
                    "status": "succeeded",
                    "source_refs": [],
                    "files": [],
                },
            )
        )
        s.commit()
    artifact(o, "result:code", "code.read", {"run_id": "code"})
    refs = ["result:code#/data/value/a", "result:code#/data/value/b"]
    with o.service.database.session() as s:
        s.add(
            MemoryRow(
                id="saved-finding",
                research_id=o.research["id"],
                revision=1,
                payload={
                    "id": "saved-finding",
                    "kind": "evidence",
                    "record_type": "finding",
                    "source_task": "task",
                    "created_at": "2026-01-03",
                    "text": "Saved claim",
                    "content": "Saved claim",
                    "basis": "inference",
                    "qualification": "Original sample only",
                    "evidence_refs": refs,
                    "targets": [{"kind": "code", "id": "code", "artifact_name": "plot.view.json"}],
                },
            )
        )
        s.commit()
    with o.service.database.session() as s:
        s.get(TaskRow, "task").status = "failed"
        s.commit()
    p = read(o.service, o.owner, o.research["id"])
    finding = next(n for n in p.nodes if n.id == "finding:saved-finding")
    assert finding.status == "active" and finding.summary == "Saved claim"
    assert finding.qualification == "Original sample only"
    assert finding.role == "finding"
    assert next(n for n in p.nodes if n.id == "code:code").role == "analysis"
    assert finding.target.artifact_name == "plot.view.json"
    edges = [e for e in p.edges if e.target == finding.id]
    assert len(edges) == 1 and all(ref in edges[0].reason for ref in refs)
    with o.service.database.session() as s:
        s.add(
            MemoryRow(
                id="retire",
                research_id=o.research["id"],
                revision=2,
                payload={
                    "id": "retire",
                    "kind": "researcher_note",
                    "status": "active",
                    "text": "Retired",
                    "content": "Original claim is unsuitable",
                    "action": "retire",
                    "supersedes": "saved-finding",
                    "source_task": "task",
                    "evidence_refs": refs,
                },
            )
        )
        s.commit()
    corrected = read(o.service, o.owner, o.research["id"])
    original = next(n for n in corrected.nodes if n.id == finding.id)
    replacement = next(n for n in corrected.nodes if n.id == "finding:retire")
    assert original.status == "superseded"
    assert replacement.record_id == "retire"
    assert replacement.title == original.title  # The shared reader inherits the original title.
    assert replacement.target == original.target
    assert replacement.qualification == "Original sample only"
    assert replacement.status == "retired"
    assert not any(
        edge.kind == "motivates" and edge.source in {original.id, replacement.id}
        for edge in corrected.edges
    )


def test_code_roles_require_real_saved_outcomes_not_titles_references_or_file_suffixes(path_lab):
    o = path_lab
    view = {
        "title": "Declared analysis view",
        "chart": {
            "kind": "bar",
            "source": {"artifact_name": "values.csv"},
            "x": "category",
            "y": "value",
        },
    }
    runs = {
        "read": [],
        "suffix": [{"name": "looks-scientific.view.json"}],
        "view": [{"name": "chart.view.json", "view": view}, {"name": "values.csv"}],
        "missing-source": [{"name": "chart.view.json", "view": view}],
        "adopted": [{"name": "table.csv"}],
        "not-adopted": [{"name": "other.csv"}],
        "measurement": [{"name": "derived.measurement.json", "sha256": "saved-output"}],
        "wrong-checksum": [{"name": "derived.measurement.json", "sha256": "different"}],
    }
    with o.service.database.session() as s:
        for identity, outputs in runs.items():
            s.add(
                CodeRunRow(
                    id=identity,
                    research_id=o.research["id"],
                    operation_id=identity,
                    payload={
                        "title": "Analysis comparison result",
                        "status": "succeeded",
                        "artifacts": outputs,
                        "source_refs": [{"reference": "result:any"}],
                        "files": [],
                    },
                )
            )
        record = s.get(ResearchRecord, o.research["id"])
        record.payload = {
            **record.payload,
            "products": [
                {
                    "method": {
                        "kind": "code",
                        "run_id": identity,
                        "artifact_name": "derived.measurement.json",
                        "artifact_sha256": "saved-output",
                    }
                }
                for identity in ("measurement", "wrong-checksum")
            ],
        }
        s.add(
            ReportRow(
                id="outcomes",
                research_id=o.research["id"],
                payload={
                    "title": "Saved research report",
                    "materials": {
                        "results": [],
                        "records": [],
                        "evidence": [{"reference": "result:read", "value": {}}],
                        "narrative": {
                            "findings": [
                                {
                                    "title": "Research finding",
                                    "claim": {"text": "Actual declared outcome"},
                                    "artifacts": [
                                        {"run_id": "adopted", "name": "table.csv"},
                                        {"run_id": "not-adopted", "name": "missing.csv"},
                                    ],
                                }
                            ]
                        },
                    },
                },
            )
        )
        s.commit()
    with o.service.database.session() as s:
        s.add(MemoryRow(
            id="inspection-reason", research_id=o.research["id"], revision=1,
            payload={
                "id": "inspection-reason", "kind": "evidence", "record_type": "reason",
                "source_task": "task", "created_at": "2026-01-03",
                "text": "Inspect saved output before interpreting it", "basis": "inference",
                "targets": [{"kind": "code", "id": "read"}],
                "motivates": [{"kind": "code", "id": "suffix"}],
            },
        ))
        s.commit()
    artifact(o, "result:read", "code.read", {"run_id": "read"})
    path = read(o.service, o.owner, o.research["id"])
    roles = {n.target.id: n.role for n in path.nodes if n.kind == "work" and n.target and n.target.kind == "code"}
    assert {identity for identity, role in roles.items() if role == "analysis"} == {
        "view",
        "adopted",
        "measurement",
    }
    assert all(
        roles[identity] == "record"
        for identity in ("read", "suffix", "missing-source", "not-adopted", "wrong-checksum")
    )
    assert all(
        n.role in {"analysis", "comparison", "report", "reason", "finding", "record", "material"}
        for n in path.nodes
    )


def test_full_json_paths_preserve_values_without_serializing_intermediate_materials(path_lab):
    from sqlalchemy import event, select

    from grammosaic.research.path import _fields, _unpack

    o = path_lab
    values = {
        "title": 'Quoted "title" and 中文',
        "count": 3,
        "flag": False,
        "null_value": None,
        "array": [{"original": True}],
        "object": {"saved": [1, 2]},
    }
    with o.service.database.session() as session:
        session.add(
            ReportRow(
                id="projected-report",
                research_id=o.research["id"],
                payload={
                    "title": "Original report",
                    "created_at": "2026-01-01",
                    "materials": {"values": values, "large_original": "NOT_GRAPH_CONTENT" * 100000},
                },
            )
        )
        session.commit()
        paths = {key: "materials.values." + key for key in [*values, "missing"]}
        new = select(*_fields(ReportRow, paths)).where(ReportRow.id == "projected-report")
        old = select(*(ReportRow.payload["materials"]["values"][key] for key in paths)).where(
            ReportRow.id == "projected-report"
        )
        assert tuple(_unpack(session.execute(new).mappings().one()).values()) == tuple(
            session.execute(old).one()
        )
        compiled = str(new.compile(dialect=session.bind.dialect))
        assert compiled.upper().count("JSON_EXTRACT(") == 1
        assert "JSON_EXTRACT(JSON_QUOTE(" not in compiled.upper()
    statements = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if "workspace_reports.payload" in statement:
            statements.append(statement)

    event.listen(o.service.database.engine, "before_cursor_execute", observe)
    try:
        graph = read(o.service, o.owner, o.research["id"])
    finally:
        event.remove(o.service.database.engine, "before_cursor_execute", observe)
    assert any(node.id == "report:projected-report" for node in graph.nodes)
    assert len(statements) == 1
    assert all("JSON_EXTRACT(JSON_QUOTE(" not in sql.upper() for sql in statements)
    assert "NOT_GRAPH_CONTENT" not in graph.model_dump_json()


@pytest.mark.parametrize(
    "mutation",
    [
        "result_identity",
        "missing_result_binding",
        "comparison_identity",
        "comparison_input",
        "foreign_result",
    ],
)
def test_single_handle_reads_reject_response_binding_mismatch_without_request_fallback(
    path_lab, mutation
):
    o = path_lab
    left, right = model(o, "1"), model(o, "2")
    comparison = mutation.startswith("comparison")
    ref = "result:current-single-handle"
    artifact(
        o,
        ref,
        "analysis.model_comparison" if comparison else "analysis.result",
        {"left": left, "right": right} if comparison else left,
    )
    with o.service.database.session() as session:
        row = session.get(ArtifactRow, ("task", ref))
        payload = deepcopy(row.payload)
        if mutation == "result_identity":
            payload["data"]["binding"]["analysis_result"] = right["result_id"]
        elif mutation == "missing_result_binding":
            payload["data"].pop("binding")
            payload["input"] = (
                left  # Old extra request fields cannot replace a missing saved response.
            )
        elif mutation == "foreign_result":
            payload["input"]["result_id"] = "foreign-owned-result"
            payload["data"]["binding"]["analysis_result"] = "foreign-owned-result"
        elif mutation == "comparison_identity":
            payload["data"]["value"]["left"] = right
        else:
            payload["data"]["value"]["left"]["input_id"] = "wrong-input"
        row.payload = payload
        session.commit()
    with pytest.raises(ConflictError):
        read(o.service, o.owner, o.research["id"])


def test_unmapped_report_artifact_is_excluded_but_expansion_edges_remain(path_lab):
    o = path_lab
    left, right = model(o, "1"), model(o, "2")
    artifact(o, "result:comparison", "analysis.model_comparison", {"left": left, "right": right})
    artifact(o, "result:expanded", "evidence.result", {"result_ref": "result:comparison"})
    before = read(o.service, o.owner, o.research["id"])
    artifact(
        o,
        "result:large-report",
        "workspace.report.read",
        {},
        {"materials": {"original_rows": "NOT_GRAPH_INPUT" * 100000}},
    )
    after = read(o.service, o.owner, o.research["id"])
    assert after == before


def test_record_artifact_directory_reads_original_leaf_identities_directly(path_lab):
    from sqlalchemy import event

    from grammosaic.research.records import _artifact_directory

    o = path_lab
    value = {
        "id": "original",
        "run_id": "run",
        "name": "Saved",
        "research_id": o.research["id"],
        "plan": {"id": "plan", "revision": 2, "specification": {"version": "original-method"}},
        "job": {"id": "job", "input_id": "input"},
        "input_binding": {"exact": "binding"},
        "unused_science": "NOT_DIRECTORY_INPUT" * 100000,
    }
    artifact(o, "result:directory", "workspace.plan.read", {}, value)
    queries = []

    def observe(_connection, _cursor, statement, _parameters, _context, _many):
        if "workspace_task_artifacts" in statement:
            queries.append(statement)

    event.listen(o.service.database.engine, "before_cursor_execute", observe)
    try:
        with o.service.database.session() as session:
            directory = _artifact_directory(
                session, o.research["id"], {("task", "result:directory")}
            )
    finally:
        event.remove(o.service.database.engine, "before_cursor_execute", observe)
    expected = {key: item for key, item in value.items() if key != "unused_science"}
    assert directory["task"]["result:directory"]["data"]["value"] == expected
    assert queries and all("JSON_EXTRACT(JSON_QUOTE(" not in sql.upper() for sql in queries)


def test_selected_neighborhood_reads_only_its_nodes_and_original(path_lab, monkeypatch):
    from grammosaic.research import activities, path

    o = path_lab
    rid = o.research["id"]
    root = f"/api/researches/{rid}"
    with o.service.database.session() as session:
        for name, sources in [("original", []), ("use", [
            {"kind": "artifact", "run_id": "original", "artifact_name": "one.csv"},
            {"kind": "artifact", "run_id": "original", "artifact_name": "two.csv"},
        ]), ("unrelated", [])]:
            session.add(CodeRunRow(id=name, research_id=rid, operation_id=name, payload={
                "title": name, "status": "succeeded", "files": sources,
                "resolved_files": [{"kind": "artifact", "provenance": {
                    "run_id": source["run_id"], "artifact": {"name": source["artifact_name"]},
                }} for source in sources],
            }))
        session.commit()
    full = read(o.service, o.owner, rid)
    relation, = full.edges
    assert relation.reason.splitlines() == ["one.csv", "two.csv"]
    built = []
    original_node = path.PathNode

    def build_node(**fields):
        built.append(fields["id"])
        return original_node(**fields)

    def unrelated(*args, **kwargs):
        pytest.fail("selected reads must not assemble activity or source directories")

    monkeypatch.setattr(path, "PathNode", build_node)
    monkeypatch.setattr(path, "activity_readings", unrelated)
    monkeypatch.setattr(activities, "_catalog", unrelated)

    selected = o.a.post(root + "/references/read", json={"kind": "research_path", "node_id": "code:use"})
    assert selected.status_code == 200
    selection = path.PathSelection.model_validate(selected.json()["value"])
    assert selection.edges == [relation]
    assert selection.node == next(n for n in full.nodes if n.id == "code:use")
    assert selection.nodes == [n for n in full.nodes if n.id == "code:original"]
    assert sorted(built) == ["code:original", "code:use"]

    selected_edge = {"kind": "research_path", "edge_id": relation.id}
    assert o.a.post(root + "/references/read", json=selected_edge).status_code == 200
    assert o.b.post(root + "/references/read", json=selected_edge).status_code in (403, 404)
    assert o.a.get(root + "/activities/sources/code/original").json()["title"] == "original"
    assert o.b.get(root + "/activities/sources/code/original").status_code in (403, 404)
