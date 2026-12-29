"""Saved code findings retain exact run evidence and current researcher corrections."""

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research.records import task_citation_index
from grammosaic.storage.workspace import ArtifactRow, CodeRunRow, MemoryRow, TaskRow
from tests.fixtures.assistant.actions import action_lab as action_lab  # noqa: F401
from tests.fixtures.assistant.actions import clients as clients


def seal_finding(session, research_id):
    task = session.get(TaskRow, "finding-task")
    session.flush()
    task.payload = {
        **task.payload,
        **task_citation_index(session, research_id, task.id, task.payload["result"]),
    }


@pytest.fixture
def findings(action_lab):
    o = action_lab
    o.root_findings = f"/api/researches/{o.research['id']}/code-runs"
    o.claim_id = "task:finding-task:claim:0"
    with o.service.database.session() as session:
        for run_id in ("old-run", "current-run"):
            session.add(
                CodeRunRow(
                    id=run_id,
                    research_id=o.research["id"],
                    operation_id=run_id,
                    payload={"artifacts": [{"name": "same.html"}]},
                )
            )
        session.add(
            TaskRow(
                id="finding-task",
                research_id=o.research["id"],
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={
                    "created_at": "2026-10-22T00:00:00+00:00",
                    "result": {
                        "claims": [
                            {
                                "text": "Current corrected sample has 459 pairs",
                                "basis": "inference",
                                "qualification": "Intervals were not recalculated",
                                "evidence_refs": ["result:bound"],
                            }
                        ]
                    },
                },
            )
        )
        session.flush()
        session.add(
            ArtifactRow(
                task_id="finding-task",
                ref="result:bound",
                payload={
                    "research_id": o.research["id"],
                    "tool": "code.read",
                    "status": "ok",
                    "data": {"value": {"id": "current-run", "research_id": o.research["id"]}},
                },
            )
        )
        seal_finding(session, o.research["id"])
        session.commit()
    return o


def read(o, run="current-run"):
    response = o.a.get(o.root_findings + f"/{run}/findings")
    assert response.status_code == 200, response.text
    return response.json()


def test_findings_require_exact_run_even_with_same_filename(findings):
    o = findings
    assert read(o, "old-run") == []
    values = read(o)
    assert len(values) == 1
    assert values[0]["source_task"] == "finding-task"
    assert values[0]["claim"]["qualification"] == "Intervals were not recalculated"
    assert o.b.get(o.root_findings + "/current-run/findings").status_code == 404
    assert o.a.get(o.root_findings + "/missing/findings").status_code == 404


def test_findings_do_not_rebuild_unsealed_citations_from_tool_receipts(findings):
    with findings.service.database.session() as session:
        task = session.get(TaskRow, "finding-task")
        task.payload = {
            key: value for key, value in task.payload.items() if key != "citation_locations"
        }
        session.commit()
    assert read(findings) == []


def test_analysis_findings_keep_exact_figure_targets_across_runs(findings):
    from grammosaic.research.analyses import register
    from grammosaic.storage.workspace import ResearchRecord

    o = findings
    first = {"kind": "code", "id": "old-run", "artifact_name": "same.html"}
    second = {"kind": "code", "id": "current-run", "artifact_name": "same.html"}
    with o.service.database.session() as session:
        research = session.get(ResearchRecord, o.research["id"])
        identity = register(research, "code_run_ids", "old-run")
        register(research, "code_run_ids", "current-run", identity)
        records = (("original-figure", [first]), ("combined-figures", [first, second]))
        for revision, (name, targets) in enumerate(records, start=1):
            session.add(MemoryRow(
                id=name, research_id=o.research["id"], revision=revision,
                payload={
                    "id": name,
                    "kind": "evidence",
                    "record_type": "finding",
                    "text": name,
                    "basis": "inference",
                    "targets": targets,
                },
            ))
        session.commit()
    exact = {
        item["id"]: item for item in read(o)
    }
    assert "original-figure" not in exact
    assert exact["combined-figures"]["code_targets"] == [first, second]
    response = o.a.get(o.root_findings + "/current-run/findings?analysis_scope=true")
    assert response.status_code == 200, response.text
    analysis = {item["id"]: item for item in response.json()}
    assert analysis["original-figure"]["code_targets"] == [first]
    assert analysis["combined-figures"]["code_targets"] == [first, second]
    assert o.b.get(o.root_findings + "/current-run/findings?analysis_scope=true").status_code == 404


@pytest.mark.parametrize(
    "tool", ["code.execute", "code.read", "code.artifact", "workspace.report.read"]
)
def test_only_original_code_tool_returns_bind_findings(findings, tool):
    o = findings
    with o.service.database.session() as session:
        row = session.get(ArtifactRow, ("finding-task", "result:bound"))
        row.payload = {
            **row.payload,
            "tool": tool,
            "data": {
                "value": {
                    "id": "current-run",
                    "research_id": o.research["id"],
                    "run_id": "current-run",
                    "name": "same.html",
                }
            },
        }
        seal_finding(session, o.research["id"])
        session.commit()
    assert len(read(o)) == (0 if tool == "workspace.report.read" else 1)


@pytest.mark.parametrize("basis", ["inference", "program_fact"])
def test_current_correction_then_retirement_does_not_resurrect_original(findings, basis):
    o = findings
    with o.service.database.session() as session:
        task = session.get(TaskRow, "finding-task")
        claim = {**task.payload["result"]["claims"][0], "basis": basis}
        task.payload = {**task.payload, "result": {"claims": [claim]}}
        session.add(
            MemoryRow(
                id="correction",
                research_id=o.research["id"],
                revision=1,
                payload={
                    "id": "correction",
                    "kind": "researcher_note",
                    "text": "Corrected interpretation",
                    "content": "Corrected interpretation",
                    "research_question": "What does this contrast answer?",
                    "reconsider_when": "New measurement definitions arrive",
                    "concern": {
                        "question": "Is construction coding comparable?",
                        "why_it_matters": "The contrast depends on definitions",
                        "status": "open",
                        "conclusion_impact": "Interpretation remains limited",
                        "next_step_or_reason": "Check the source definitions",
                    },
                    "action": "correct",
                    "supersedes": o.claim_id,
                },
            )
        )
        session.commit()
    value = read(o)[0]
    assert value["corrected"] is True
    assert value["claim"]["text"] == "Corrected interpretation"
    assert value["research_question"] == "What does this contrast answer?"
    assert value["reconsider_when"] == "New measurement definitions arrive"
    assert value["concern"]["status"] == "open"
    assert value["concern"]["next_step_or_reason"] == "Check the source definitions"
    assert value["claim"]["qualification"] == "Intervals were not recalculated"
    with o.service.database.session() as session:
        session.add(
            MemoryRow(
                id="retired",
                research_id=o.research["id"],
                revision=2,
                payload={
                    "id": "retired",
                    "kind": "researcher_note",
                    "text": "No longer applicable",
                    "action": "retire",
                    "supersedes": "correction",
                },
            )
        )
        session.commit()
    assert read(o) == []


def test_artifact_name_must_exist_in_bound_run(findings):
    o = findings
    with o.service.database.session() as session:
        row = session.get(ArtifactRow, ("finding-task", "result:bound"))
        row.payload = {
            **row.payload,
            "tool": "code.artifact",
            "data": {"value": {"run_id": "current-run", "name": "unknown.html"}},
        }
        seal_finding(session, o.research["id"])
        session.commit()
    assert read(o) == []


def test_unresolved_claims_remain_needing_review_and_program_facts_are_kept(findings):
    o = findings
    with o.service.database.session() as session:
        row = session.get(TaskRow, "finding-task")
        claim = {
            **row.payload["result"]["claims"][0],
            "basis": "program_fact",
            "citation_status": "unresolved",
        }
        row.payload = {**row.payload, "result": {"claims": [claim]}}
        seal_finding(session, o.research["id"])
        session.commit()
    assert read(o)[0]["status"] == "needs_review"


def test_artifact_evidence_from_another_research_cannot_bind(findings):
    o = findings
    with o.service.database.session() as session:
        row = session.get(ArtifactRow, ("finding-task", "result:bound"))
        row.payload = {**row.payload, "research_id": "another-research"}
        seal_finding(session, o.research["id"])
        session.commit()
    assert read(o) == []


def test_claim_reference_fragment_reads_original_artifact(findings):
    o = findings
    with o.service.database.session() as session:
        row = session.get(TaskRow, "finding-task")
        claim = {
            **row.payload["result"]["claims"][0],
            "evidence_refs": ["result:bound#/data/value"],
        }
        row.payload = {**row.payload, "result": {"claims": [claim]}}
        seal_finding(session, o.research["id"])
        session.commit()
    assert len(read(o)) == 1


def test_findings_do_not_build_full_research_memory(findings, monkeypatch):
    import grammosaic.assistant.tasks.memory as memory

    monkeypatch.setattr(
        memory, "snapshot", lambda *args, **kwargs: pytest.fail("Full memory must not be read")
    )
    assert len(read(findings)) == 1


def test_partly_unresolved_interpretation_does_not_gain_known_scope_from_one_run(findings):
    o = findings
    with o.service.database.session() as session:
        row = session.get(TaskRow, "finding-task")
        claim = {
            **row.payload["result"]["claims"][0],
            "evidence_refs": ["result:bound", "result:unknown"],
        }
        from grammosaic.assistant.tools.dispatcher import ResearchTools
        from grammosaic.assistant.tools.types import Invocation
        from grammosaic.research.claims import ReplyClaim

        tools = ResearchTools(o.service, o.config)
        ctx = Invocation(o.owner, o.research["id"], o.research, task_id=row.id, task_generation=1)
        ctx.results["result:bound"] = session.get(
            ArtifactRow, ("finding-task", "result:bound")
        ).payload
        actual = ReplyClaim.model_validate(claim)
        tools.validate_claim(ctx, actual)
        assert actual.citation_issues == ["Evidence location is unavailable: result:unknown"]
        row.payload = {**row.payload, "result": {"claims": [actual.model_dump(mode="json")]}}
        seal_finding(session, o.research["id"])
        session.commit()
    assert read(o)[0]["status"] == "needs_review"


@pytest.mark.parametrize("status", ["running", "failed", "succeeded"])
def test_published_finding_is_visible_before_task_finishes_and_stays_with_its_figure(
    findings, status
):
    o = findings
    with o.service.database.session() as session:
        task = session.get(TaskRow, "finding-task")
        task.status = status
        claim = task.payload["result"]["claims"][0]
        task.payload = {**task.payload, "result": None}
        session.add(
            MemoryRow(
                id="published-record",
                research_id=o.research["id"],
                revision=1,
                payload={
                    "id": "published-record",
                    "kind": "evidence",
                    "record_type": "finding",
                    "source_task": task.id,
                    "created_at": "2026-10-24T10:00:00Z",
                    "text": claim["text"],
                    "content": claim["text"],
                    "basis": claim["basis"],
                    "qualification": claim["qualification"],
                    "evidence_refs": claim["evidence_refs"],
                    "targets": [
                        {"kind": "code", "id": "current-run", "artifact_name": "same.html"}
                    ],
                },
            )
        )
        session.commit()
    values = read(o)
    assert len(values) == 1
    assert values[0]["id"] == "published-record"
    assert values[0]["artifact_names"] == ["same.html"]
    assert read(o, "old-run") == []
    assert o.b.get(o.root_findings + "/current-run/findings").status_code == 404
    with o.service.database.session() as session:
        session.add(
            MemoryRow(
                id="withdraw",
                research_id=o.research["id"],
                revision=2,
                payload={
                    "id": "withdraw",
                    "kind": "researcher_note",
                    "text": "Withdrawn interpretation",
                    "action": "retire",
                    "supersedes": "published-record",
                },
            )
        )
        session.commit()
    assert read(o) == []


@pytest.mark.parametrize("binding", ["artifact", "discussion", "run"])
def test_different_figures_keep_their_original_interpretation(findings, binding):
    o = findings
    with o.service.database.session() as session:
        run = session.get(CodeRunRow, "current-run")
        run.payload = {"artifacts": [{"name": "first.view.json"}, {"name": "second.view.json"}]}
        if binding == "artifact":
            artifact = session.get(ArtifactRow, ("finding-task", "result:bound"))
            artifact.payload = {
                **artifact.payload,
                "tool": "code.artifact",
                "data": {"value": {"run_id": "current-run", "name": "first.view.json"}},
            }
        elif binding == "discussion":
            task = session.get(TaskRow, "finding-task")
            task.payload = {
                **task.payload,
                "references": [
                    {
                        "request": {
                            "kind": "code",
                            "run_id": "current-run",
                            "artifact_name": "first.view.json",
                        }
                    }
                ],
            }
        seal_finding(session, o.research["id"])
        session.commit()
    url = o.root_findings + "/current-run/findings?artifact_name="
    first = o.a.get(url + "first.view.json").json()
    second = o.a.get(url + "second.view.json").json()
    assert len(first) == (1 if binding == "artifact" else 0)
    if first:
        assert first[0]["artifact_names"] == ["first.view.json"]
        assert first[0]["claim"]["qualification"] == "Intervals were not recalculated"
    assert second == []
    overall = o.a.get(o.root_findings + "/current-run/findings").json()
    assert len(overall) == 1
    assert overall[0]["claim"]["qualification"] == "Intervals were not recalculated"
    assert o.a.get(url + "missing.view.json").status_code == 400


def test_sealed_table_citation_returns_current_judgment_without_becoming_a_figure_target(findings):
    o = findings
    name = "counts.csv"
    store = o.a.app.state.assistant.store
    tools = ResearchTools(o.service, o.config)
    try:
        ctx = tools.begin(o.owner, o.research["id"])
        run = tools.call(ctx, "code.execute", {
            "title": "Four language counts", "language": "python",
            "code": (
                "from pathlib import Path\n"
                "Path('outputs/counts.csv').write_text('name,n\\nA,1\\nB,2\\nC,3\\nD,4\\n')"
            ),
        })
        assert run.status == "ok" and run.data["value"]["status"] == "succeeded", run
        run_id = run.data["value"]["id"]
        result = tools.call(ctx, "code.artifact", {
            "run_id": run_id, "name": name, "row_indices": [3],
        })
        assert result.status == "ok", result
        observation = result.model_dump(mode="json")
    finally:
        tools.close()
    ref = observation["result_ref"]
    selection = observation["data"]["value"]["selection"]
    assert selection["row_indices"] == [3] and selection["rows"] == [["D", "4"]]
    with o.service.database.session() as session:
        session.get(CodeRunRow, "old-run").payload = {"artifacts": [{"name": name}]}
        task = session.get(TaskRow, "finding-task")
        task.status = "running"
        task.payload = {"created_at": task.payload["created_at"], "origin": "user"}
        session.commit()
    assert store.write(
        "finding-task", 1, "tool_completed", {"tool": "code.artifact", "status": "ok"},
        artifact=observation,
    )
    assert store.write("finding-task", 1, "result", {
        "text": "The fourth table row is evidence.", "disposition": "deliver",
        "claims": [{
            "text": "The fourth table row is evidence.", "basis": "program_fact",
            "evidence_refs": [ref],
        }],
    }, status="succeeded")
    target = {"kind": "code", "id": run_id, "artifact_name": name, "row_indices": [3]}
    with o.service.database.session() as session:
        task = session.get(TaskRow, "finding-task")
        assert task.payload["citation_locations"] == {ref: [target]}
        # A position alone is not proof that the assistant read the record.
        incomplete = {
            **observation,
            "data": {"value": {
                **observation["data"]["value"], "selection": {"row_indices": [3]},
            }},
        }
        index = task_citation_index(
            session, o.research["id"], task.id, task.payload["result"], issued={ref: incomplete},
        )
        assert index["citation_locations"] == {}
        session.delete(session.get(ArtifactRow, ("finding-task", ref)))
        session.commit()

    def table(run):
        response = o.a.get(f"{o.root_findings}/{run}/findings", params={"artifact_name": name})
        assert response.status_code == 200, response.text
        return response.json()

    first, = table(run_id)
    assert first["id"] == o.claim_id
    assert first["code_targets"] == []
    assert first["cited_code_targets"] == [target]
    assert table("old-run") == []
    for revision, action, prior in [(1, "correct", o.claim_id), (2, "retire", "correct")]:
        with o.service.database.session() as session:
            session.add(MemoryRow(
                id=action, research_id=o.research["id"], revision=revision,
                payload={"id": action, "kind": "evidence", "record_type": "finding",
                         "text": action, "content": action, "action": action, "supersedes": prior},
            ))
            session.commit()
        values = table(run_id)
        if action == "correct":
            corrected, = values
            assert corrected["id"] == "correct"
            assert corrected["cited_code_targets"] == first["cited_code_targets"]
        else:
            assert values == []


def test_finding_links_preserve_origin_and_unresolved_challenges_across_correction(findings):
    o = findings
    concern = {
        "question": "Does the measurement support this contrast?",
        "why_it_matters": "The interpretation depends on it",
        "status": "open",
        "conclusion_impact": "Keep interpretation limited",
        "next_step_or_reason": "Read the original definition",
    }
    with o.service.database.session() as session:
        rows = [
            {
                "id": "expert",
                "record_type": "expert_guidance",
                "origin": {"actor": "user", "message_event_id": 42},
            },
            {
                "id": "unadopted",
                "record_type": "expert_guidance",
                "related_record_ids": ["replacement"],
            },
            {
                "id": "replacement",
                "record_type": "finding",
                "action": "correct",
                "supersedes": o.claim_id,
                "origin": {"actor": "assistant", "task_id": "finding-task"},
                "related_record_ids": ["expert"],
            },
            {"id": "current-concern", "concern": concern, "challenges_record_ids": ["replacement"]},
            {"id": "old-concern", "concern": concern, "challenges_record_ids": [o.claim_id]},
            {
                "id": "other-artifact",
                "concern": concern,
                "challenges_record_ids": ["replacement"],
                "targets": [{"kind": "code", "id": "current-run", "artifact_name": "another.html"}],
            },
            {
                "id": "retired-concern",
                "concern": concern,
                "challenges_record_ids": ["replacement"],
                "action": "retire",
            },
            {
                "id": "dismissed",
                "concern": {**concern, "status": "not_applicable"},
                "challenges_record_ids": ["replacement"],
            },
        ]
        for revision, row in enumerate(rows, 1):
            session.add(
                MemoryRow(
                    id=row["id"],
                    research_id=o.research["id"],
                    revision=revision,
                    payload={"kind": "evidence", "text": row["id"], "content": row["id"], **row},
                )
            )
        session.commit()
    value = read(o)[0]
    assert value["id"] == "replacement"
    assert value["supersedes"] == o.claim_id
    assert value["origin"]["actor"] == "assistant"
    assert value["corrected"] is True
    assert value["related_record_ids"] == ["expert"]
    assert [item["id"] for item in value["linked_guidance"]] == ["expert"]
    assert value["linked_guidance"][0]["origin"]["message_event_id"] == 42
    assert {item["id"] for item in value["linked_concerns"]} == {"current-concern", "old-concern"}
    assert all(item["concern"]["status"] == "open" for item in value["linked_concerns"])


@pytest.mark.parametrize("target_kind", ["code", "visualization"])
def test_domain_findings_require_owned_actual_exact_target(findings, target_kind):
    from grammosaic.storage.workspace import VisualizationRow

    o = findings
    target_id = "old-run" if target_kind == "code" else "domain-view"
    other = o.a.post(
        "/api/researches", json={"operation_id": "other-research", "question": "Other"}
    ).json()
    with o.service.database.session() as session:
        session.add(
            VisualizationRow(
                id="domain-view",
                research_id=o.research["id"],
                operation_id="domain-view",
                payload={},
            )
        )
        session.add(
            VisualizationRow(
                id="foreign-view", research_id=other["id"], operation_id="foreign-view", payload={}
            )
        )
        session.add(
            MemoryRow(
                id="domain-finding",
                research_id=o.research["id"],
                revision=1,
                payload={
                    "id": "domain-finding",
                    "kind": "evidence",
                    "record_type": "finding",
                    "text": "The exact saved object's interpretation",
                    "content": "The exact saved object's interpretation",
                    "targets": [{"kind": target_kind, "id": target_id}],
                },
            )
        )
        session.commit()
    endpoint = f"/api/researches/{o.research['id']}/records"
    params = {"target_kind": target_kind, "target_id": target_id}
    response = o.a.get(endpoint, params=params)
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()] == ["domain-finding"]
    assert response.json()[0]["artifact_names"] == []
    assert o.b.get(endpoint, params=params).status_code == 404
    assert o.a.get(endpoint, params={**params, "target_id": "missing"}).status_code == 404
    assert (
        o.a.get(
            endpoint, params={"target_kind": "visualization", "target_id": "foreign-view"}
        ).status_code
        == 404
    )
    assert o.a.get(
        endpoint, params={"target_kind": "visualization", "target_id": "domain-view"}
    ).json() == ([] if target_kind == "code" else response.json())
    assert (
        o.a.get(endpoint, params={"target_kind": "code", "target_id": "current-run"}).status_code
        == 200
    )
    assert all(item["id"] != "domain-finding" for item in read(o))


def test_stdout_receipt_keeps_exact_code_run_when_saved_as_evidence(findings):
    from grammosaic.research.records import _cited_observations, _code_read_runs

    root = "result:excerpt"
    excerpt = {
        "status": "ok", "tool": "evidence.result", "result_ref": root,
        "input": {"result_ref": "result:bound#/data/value/stdout"},
        "data": {"value": "3 observed"},
    }
    with findings.service.database.session() as session:
        original = session.get(ArtifactRow, ("finding-task", "result:bound"))
        original.payload = {**original.payload, "data": {"value": {
            "id": "current-run", "status": "succeeded", "stdout": "3 observed",
        }}}
        session.flush()
        assert _code_read_runs(_cited_observations(session, findings.research["id"], {root: excerpt}, [root])) == {"current-run"}
        assert not _code_read_runs(_cited_observations(session, findings.research["id"], {root: excerpt}, [root + "#/input"]))
        assert not _code_read_runs(_cited_observations(session, "another-study", {root: excerpt}, [root]))


def test_linked_observation_proves_exact_artifact_independently_of_interpretation_status(findings):
    from grammosaic.research.memory_contracts import MemoryEntry
    from grammosaic.research.objects import RecordTarget
    from grammosaic.research.records import _supporting_artifact_reads

    same = RecordTarget(kind="code", id="current-run", artifact_name="same.html")
    other_run = same.model_copy(update={"id": "old-run"})
    other_file = same.model_copy(update={"artifact_name": "other.html"})
    checked = MemoryEntry(
        id=findings.claim_id, kind="evidence", record_type="finding",
        text="A scoped observation.", status="needs_review",
        targets=[same, other_run, other_file], source_task="finding-task",
        evidence_refs=["result:bound"],
    )
    with findings.service.database.session() as session:
        row = session.get(ArtifactRow, ("finding-task", "result:bound"))
        row.payload = {**row.payload, "tool": "code.artifact",
                       "data": {"value": {"run_id": "current-run", "name": "same.html"}}}
        seal_finding(session, findings.research["id"])
        session.flush()

        def reads(record, rid=findings.research["id"]):
            return _supporting_artifact_reads(
                session, rid, [record.model_copy(deep=True)], [same, other_run, other_file],
            )

        assert reads(checked) == [same]
        assert not reads(checked, "other-study")
        assert not reads(checked.model_copy(update={"status": "superseded"}))
        assert not reads(checked.model_copy(update={"targets": [other_file]}))
        assert not reads(checked.model_copy(update={"evidence_refs": ["result:bound#/input"]}))
        assert not reads(checked.model_copy(update={"evidence_refs": []}))
        row.payload = {**row.payload, "status": "error"}
        seal_finding(session, findings.research["id"])
        session.flush()
        assert not reads(checked)
