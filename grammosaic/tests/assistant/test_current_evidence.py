"""Real workbench requests. Only the model step is replaced by a recorder."""

from uuid import uuid4

import pytest

from grammosaic.assistant.tasks.discussion_scope import operation_targets
from grammosaic.assistant.tools.native_bindings import has_upload_source
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import CodeRunRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.inquiry import comparison_analysis, decide, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients


def upload(lab, body=b"code,field\n0002,village\n0001,town\n0002,\n"):
    return ok(
        lab.a.post(
            lab.root + "/files",
            params={"filename": "survey.csv", "purpose": "data", "operation_id": uuid4().hex},
            content=body,
            headers={"Content-Type": "application/octet-stream"},
        )
    )


def test_upload_cell_and_its_judgment_survive_loss_but_not_a_new_selection(action_lab):
    log = Discussion(action_lab)
    original = upload(action_lab)
    ref = dict(kind="upload", file_id=original["id"], sha256=original["sha256"])
    cell = dict(
        kind="upload",
        id=original["id"],
        version=original["sha256"],
        row_indices=[0],
        column="field",
    )
    for label, change in [
        ("chosen-cell", {}),
        ("other-row", {"row_indices": [1]}),
        ("other-column", {"column": "code"}),
    ]:
        seed(action_lab.service, action_lab.research["id"], label, [{**cell, **change}])
    parent = log.ask(
        "这个地点是哪里？", references=[{**ref, "row_indices": [0], "column": "field"}]
    )
    assert "chosen-cell" in log.body(0) and "other-row" not in log.body(0)
    parent = log.ask("再确认一下", parent_id=parent)
    assert "previous_subject" in log.body(1) and "chosen-cell" not in log.body(1)
    upload(action_lab, b"code,field\n0002,updated\n")
    log.lose = True
    log.read = lambda req: context(req)["previous_subject"]["readers"][0]
    parent = log.ask("那格具体怎么写的？", parent_id=parent)
    assert "chosen-cell" in log.body(2)
    assert "other-row" not in log.body(2) and "other-column" not in log.body(2)
    trace = reading(log.requests[3])["evidence"]
    assert trace["target"].items() >= cell.items()
    assert trace["original"]["table"]["rows"] == [["0002", "village"]]
    log.lose = True
    log.ask("改看另一行", parent_id=parent, references=[{**ref, "row_indices": [1]}])
    assert "other-row" in log.body(4) and "chosen-cell" not in log.body(4)
    assert "previous_subject" not in context(log.requests[4])


def test_previous_upload_opens_search_by_literal_values_without_discovery(action_lab):
    log = Discussion(action_lab)
    original = upload(action_lab)
    ref = dict(kind="upload", file_id=original["id"], sha256=original["sha256"])
    parent = log.ask("这份表行数多吗？", references=[ref])
    log.lose = True

    def lookup(request):
        [reader] = context(request)["previous_subject"]["readers"]
        assert reader == {"tool": "research.files", "arguments": {"file_id": original["id"]}}
        [tool] = [t for t in request["tools"] if t["name"] == "research__files"]
        assert "lookup_column" in str(tool) and "lookup_values" in str(tool)
        reader["arguments"].update(lookup_column="code", lookup_values=["0002", "2"])
        return reader

    log.read = lookup
    log.ask("查编号 0002 和 2，原文各怎么写？", parent_id=parent)
    value = reading(log.requests[-1])["value"]
    assert value["lookup"]["counts"] == {"0002": 2, "2": 0}
    assert value["rows"] == [["0002", "village"], ["0002", ""]]
    assert value["row_numbers"] == [2, 4]
    assert len(value["reply_row_links"]) == 2


@pytest.mark.parametrize("trial", [False, True])
def test_declared_original_of_selected_output_excludes_other_mounts_and_newer_namesake(
    action_lab,
    saved_csv,
    trial,
):
    _, service, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    original = upload(action_lab)
    other = upload(action_lab, b"code,field\n0002,other\n")
    with service.database.session() as session:
        saved = session.get(CodeRunRow, run.id)
        saved.payload = {
            **saved.payload,
            "resolved_files": [
                dict(
                    name=name,
                    path=name + ".csv",
                    kind="upload",
                    format="csv",
                    size=item["size"],
                    sha256=item["sha256"],
                    provenance={"upload": item},
                )
                for name, item in [("original", original), ("extra", other)]
            ],
            "science_choices": dict(
                estimand="counts",
                sample_selection="all",
                weighting="equal",
                method="count",
                calculation_inputs=[
                    {"output": "data.csv", "name": "original"},
                    {"output": "stdout", "name": "extra"},
                ],
            ),
        }
        session.commit()

    def lookup(request):
        reader = context(request)["inquiry"]["source_tables"][0]["read"]
        return {
            **reader,
            "arguments": {
                **reader["arguments"],
                "lookup_column": "code",
                "lookup_values": ["0002"],
            },
        }

    log.read = lookup
    log.ask(
        "原表是什么？先看原表，再用原表试算。" if trial else "原表是什么？",
        scope=(
            dict(mode="trial", target="核对原表后试算", products=[], forbid=[]) if trial else None
        ),
        viewing=dict(
            kind="code",
            run_id=run.id,
            artifact_name="data.csv",
            row_indices=[1],
        ),
    )
    assert context(log.requests[0])["inquiry"]["source_tables"] == [
        {
            "filename": "survey.csv",
            "read": {"tool": "research.files", "arguments": {"file_id": original["id"]}},
        }
    ]
    assert "research__files" in {t["name"] for t in log.requests[0]["tools"]}
    value = reading(log.requests[1])["value"]
    assert value["file"]["sha256"] == original["sha256"]
    assert value["row_numbers"] == [2, 4]
    if not trial:
        assert "code__execute" not in {t["name"] for t in log.requests[1]["tools"]}
        return
    # The computation tool already offered for an output should be able to bind
    # its declared input too. Reading that input must not change the schema.
    first, second = [
        next(t["parameters"] for t in request["tools"] if t["name"] == "code__execute")
        for request in log.requests
    ]
    assert {"UploadInput", "ArtifactInput"} <= first["$defs"].keys()
    assert first == second


def test_available_input_requires_the_declared_table_in_this_study():
    source = {"tool": "research.files", "arguments": {"file_id": "known"}}
    view = {"source_tables": [{"read": source}]}
    file = {"id": "known", "purpose": "data", "filename": "data.TSV"}
    assert has_upload_source(view, [file])
    assert not has_upload_source(view, [{**file, "id": "namesake"}])
    assert not has_upload_source(view, [{**file, "purpose": "documentation"}])
    assert not has_upload_source(view, [{**file, "filename": "reference.pdf"}])
    assert not has_upload_source({"rows": [view]}, [file])


def test_current_basis_keeps_cited_row_and_excludes_other_parts_of_shared_analysis(
    action_lab,
    saved_csv,
):
    client, service, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    root = action_lab.root
    analysis = comparison_analysis(client, root, run.id)
    row = {"kind": "code", "id": run.id, "artifact_name": "data.csv"}
    seed(service, study, "note-first", [{**row, "row_indices": [0]}])
    seed(service, study, "note-second", [{**row, "row_indices": [1]}])
    left = save(
        client,
        root,
        dict(
            kind="question",
            text="语系内部差异",
            uses=[
                dict(
                    analysis_id=analysis["id"],
                    purpose="同组比较",
                    table=dict(run_id=run.id, artifact_name="data.csv", row_indices=[0]),
                )
            ],
        ),
    )["id"]
    right = save(
        client,
        root,
        dict(
            kind="question",
            text="跨地区的差异",
            uses=[
                dict(
                    analysis_id=analysis["id"],
                    purpose="跨地区比较",
                )
            ],
        ),
    )["id"]
    decide(
        client,
        root,
        "adopt",
        question_id=right,
        analysis_id=analysis["id"],
        condition="只看第二行",
        basis={**row, "row_indices": [1]},
    )
    log.ask("看一下这一问", inquiry_id=left)
    assert "note-first" in log.body(0) and "note-second" not in log.body(0)
    log.ask("另一问呢？", inquiry_id=right)
    assert "note-second" in log.body(1) and "note-first" not in log.body(1)


def test_operation_scope_only_accepts_observed_rows_and_skips_historical_material():
    item = {"id": "file", "sha256": "1" * 64}
    value = {
        "file": item,
        "lookup": {"source_rows": 10},
        "offset": 0,
        "rows": [["a"], ["a"]],
        "row_numbers": [5, 10],
    }
    operation = {
        "arguments": {"file_id": item["id"]},
        "result": {
            "status": "ok",
            "tool": "research.files",
            "data": {"value": value},
        },
    }
    assert list(operation_targets([operation])) == [
        RecordTarget(kind="upload", id="file", version=item["sha256"], row_indices=[3, 8])
    ]
    value.update(rows=[], row_numbers=[])
    assert not list(operation_targets([operation]))
    assert not list(
        operation_targets(
            [
                {
                    "arguments": {"material_id": "material", "adoption_digest": "a" * 64},
                    "result": {"status": "ok", "tool": "measurement.read"},
                }
            ]
        )
    )
