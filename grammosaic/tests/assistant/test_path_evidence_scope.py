"""The selected graph node, its neighbors and a question's answers have distinct scopes."""

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest

from grammosaic.research.files import save_upload
from grammosaic.research.path import read_selection
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.inquiry import comparison_analysis, decide, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


@pytest.fixture
def shared(action_lab, saved_csv):
    client, service, owner, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    files = {
        name: save_upload(
            service, owner, study, BytesIO(f"site,value\n0002,{name}\n".encode()),
            "survey.csv", "data", uuid4().hex,
        )
        for name in ("a", "b")
    }
    # Same filename, same run, but each output declares a different original.
    with service.database.session() as session:
        saved = session.get(CodeRunRow, run.id)
        saved.payload = {
            **saved.payload,
            "resolved_files": [
                dict(name=name, path=name + ".csv", kind="upload", format="csv",
                     size=item["size"], sha256=item["sha256"], provenance={"upload": item})
                for name, item in files.items()
            ],
            "science_choices": dict(
                estimand="counts", sample_selection="all", weighting="equal", method="count",
                calculation_inputs=[
                    {"output": "data.csv", "name": "a"}, {"output": "stdout", "name": "b"},
                ],
            ),
        }
        session.commit()
    analysis = comparison_analysis(client, action_lab.root, run.id)
    row = dict(kind="code", id=run.id, artifact_name="data.csv")
    first = {**row, "row_indices": [0]}
    other = dict(kind="code", id=run.id, pointer="/stdout")
    seed(service, study, "first", [first])
    seed(service, study, "second", [{**row, "row_indices": [1]}])
    seed(service, study, "other-output", [other])
    return SimpleNamespace(
        client=client, service=service, owner=owner, root=action_lab.root, study=study,
        log=log, run=run.id, analysis=analysis["id"], first=first, other=other,
        a=files["a"]["id"], b=files["b"]["id"],
    )


def finding(key):
    return {"kind": "research_path", "node_id": "finding:" + key}


def question(study, key):
    q = save(study.client, study.root, dict(
        kind="question", text="核对 " + key,
        uses=[dict(analysis_id=study.analysis, purpose="比较")],
    ))["id"]
    decide(study.client, study.root, "apply", question_id=q, record_id=key)
    return q


def opening(study, **arguments):
    turn = study.log.ask("这项判断依据哪份原表？", **arguments)
    frame = context(study.log.requests[-1])
    inquiry = frame["inquiry"]
    files = {s["read"]["arguments"]["file_id"] for s in inquiry.get("source_tables", [])}
    records = {e["id"]: e for e in frame["research_memory"]["entries"]}
    return turn, inquiry, files, records


def test_selected_finding_does_not_inherit_whole_neighboring_run(shared):
    _, _, files, records = opening(shared, references=[finding("first")])
    assert files == {shared.a}
    assert set(records) == {"first"}
    _, _, files, records = opening(shared, references=[dict(
        kind="code", run_id=shared.run, artifact_name="data.csv", row_indices=[1],
    )])
    assert files == {shared.a}
    assert set(records) == {"second"}


def test_primary_graph_link_does_not_hide_another_cited_output(shared):
    seed(shared.service, shared.study, "both", [shared.first, shared.other])
    _, _, files, records = opening(shared, references=[finding("both")])
    assert files == {shared.a, shared.b}
    assert "both" in records and "second" not in records


def test_selected_edge_keeps_both_endpoints(shared):
    seed(shared.service, shared.study, "derived", [shared.other], parents=["first"])
    path = read_selection(shared.service, shared.owner, shared.study, node_id="finding:derived")
    edge, = [e for e in path.edges if e.source == "finding:first"]
    _, _, files, records = opening(shared, references=[dict(kind="research_path", edge_id=edge.id)])
    assert files == {shared.a, shared.b}
    assert {"first", "derived"} <= records.keys()
    assert "second" not in records


@pytest.mark.parametrize(("key", "file"), [("first", "a"), ("other-output", "b")])
def test_basis_edge_keeps_the_cited_position_instead_of_the_whole_run(shared, key, file):
    path = read_selection(shared.service, shared.owner, shared.study, node_id="finding:" + key)
    edge, = [e for e in path.edges if e.kind == "basis" and e.source == "code:" + shared.run]
    _, _, files, records = opening(shared, references=[dict(kind="research_path", edge_id=edge.id)])
    assert files == {getattr(shared, file)}
    assert set(records) == {key}


def test_switch_question_with_same_analysis_reopens_only_its_own_basis(shared):
    left = question(shared, "first")
    right = question(shared, "other-output")
    parent, inquiry, files, records = opening(shared, inquiry_id=left)
    assert inquiry["focus"] == left and files == {shared.a}
    assert set(records) == {"first"}
    shared.log.lose = True
    _, inquiry, files, records = opening(shared, inquiry_id=right, parent_id=parent)
    assert inquiry["focus"] == right and files == {shared.b}
    assert set(records) == {"other-output"}


def test_question_change_on_delivery_does_not_carry_the_old_attachment_into_the_new_basis(shared):
    left = question(shared, "first")
    right = question(shared, "other-output")
    shared.log.steps = [{
        "kind": "finish", "disposition": "answer", "text": "已切到右问题。",
        "direction": {"action": "focus", "question_id": right},
    }]
    parent = shared.log.ask(
        "这条是左问题的原判断，请切到右问题。",
        inquiry_id=left, references=[finding("first")],
        scope=dict(mode="research", target="右问题", products=[], forbid=[]),
    )
    shared.log.lose = True
    _, inquiry, files, _ = opening(shared, parent_id=parent)
    assert inquiry["focus"] == right
    assert {item["id"] for item in inquiry["findings"]} == {"other-output"}
    assert files == {shared.b}


def test_reading_a_second_question_without_switching_offers_its_own_source_table(shared):
    left = question(shared, "first")
    right = question(shared, "other-output")
    shared.log.read = lambda req: {
        "tool": "workspace.read", "arguments": {"part": "judgments", "question_id": right},
    }
    shared.log.ask("另一问依据哪张表？", inquiry_id=left)
    before, after = shared.log.requests
    assert context(before)["inquiry"]["focus"] == left
    judgments = reading(after)["judgments"]
    assert judgments["question_id"] == right
    [table] = judgments["source_tables"]
    assert table["read"] == {
        "tool": "research.files", "arguments": {"file_id": shared.b},
    }
    assert "research__files" in {tool["name"] for tool in after["tools"]}


def test_explicit_finding_retains_its_own_question_but_shared_row_does_not_import_it(shared):
    left = question(shared, "first")
    right = question(shared, "second")
    _, inquiry, _, records = opening(shared, inquiry_id=left, references=[finding("second")])
    assert inquiry["focus"] == left
    assert {item["id"] for item in inquiry["findings"]} == {"first"}
    assert {u["question_id"] for u in records["second"]["question_uses"]} == {right}
    assert records["second"]["reading_role"] == "context"
    assert records["second"]["question_scope"]
    _, inquiry, _, records = opening(shared, inquiry_id=left, references=[dict(
        kind="code", run_id=shared.run, artifact_name="data.csv", row_indices=[1],
    )])
    assert inquiry["focus"] == left and "second" not in records
    assert {item["id"] for item in inquiry["findings"]} == {"first"}
