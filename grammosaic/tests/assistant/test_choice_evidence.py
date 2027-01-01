"""The counterfactual time of interest is the save, never today's view of the table."""

import json

import pytest

from grammosaic.assistant.tasks.choice_evidence import _Coverage, add_prior_delivery
from grammosaic.assistant.tasks.replacement import replace_message
from grammosaic.assistant.tasks.store import ReplaceUserMessage
from grammosaic.research import study_audit
from grammosaic.research.discussion import discussion_frame
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.inquiry_withdrawal import _replay_revision
from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion
from tests.fixtures.inquiry import ok, save
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op

CSV = b'feature,difference,status\n"multi\nline",0.3,ok\nL,,empty\nD,-0.5,ok\nM,,empty\n'


def proposed(q, run, **updates):
    return {
        "kind": "comparison", "name": "Check both directions", "question_id": q["id"],
        "reason": "Largest shift in the initial contrasts", "target": "Prevalence difference",
        "baseline": {"label": "Raw"},
        "alternatives": [{"label": "Within comparable groups"}],
        "selection": {
            "focus": "D", "unselected": "The first shift is opposite.",
            "screens": [dict(
                run_id=run.id, artifact_name="data.csv", unit="feature",
                selected_rows=[2], not_estimated={"column": "status", "values": ["empty"]},
            )], **updates,
        },
    }


@pytest.mark.parametrize("saved_csv", [CSV], indirect=True)
def test_earlier_selection_survives_history_correction_and_compaction(saved_csv, action_lab):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    q = save(client, root, {"kind": "question", "text": "一次发现还是可推广的差异？"})
    log = Discussion(action_lab, study)
    source = {"kind": "code", "run_id": run.id, "artifact_name": "data.csv"}
    log.compact = True
    first = log.ask("只看 D 和 M", references=[{**source, "row_indices": [2, 3]}])
    choice = proposed(q, run, prediction={"scope": "held out groups", "criterion": "still lower"})
    command = op(content=choice)
    original = ok(client.post(root + "/inquiry", json=command))
    stamp = original["selection_snapshot"]
    assert stamp["tables"] == [{
        "rows": 4, "columns": 3, "sha256": run.artifacts[0].sha256,
        "not_estimated": 2, "examples": [1, 3],
    }]
    assert stamp["through_event_id"] > 0 and "prior_delivery" not in original
    versions = f"{root}/inquiry/{original['id']}/versions"
    log.compact = False
    log.ask(
        "补看其余两条，外加 D", parent_id=first, references=[{**source, "row_indices": [0, 1, 2]}]
    )
    assert ok(client.post(root + "/inquiry", json=command)) == original
    revised = save(client, root, proposed(q, run, focus="review both"), original)
    assert ok(client.get(versions)) == [revised, original]
    latest, prior = ok(client.get(versions, params={"delivery": True}))
    assert latest["prior_delivery"]["tables"][0]["rows"] == 4
    extent = prior["prior_delivery"]["tables"][0]
    assert (extent["rows"], extent["complete_rows"], extent["selected_rows"]) == (2, 2, 1)
    assert "multi" not in json.dumps(prior)
    assert latest["selection_snapshot"]["through_event_id"] > stamp["through_event_id"]
    with service.database.session() as session:
        row = session.get(ResearchRecord, study)
        frame = discussion_frame(session, row, None, [])
        [comparison] = frame["comparisons"]
        assert comparison["screens"] == [{"rows": 4, "unit": "feature", "not_estimated": 2}]
        assert comparison["unselected"] == choice["selection"]["unselected"]
        read = comparison["read"]["arguments"]
        assert read["audit_revision"] == {"subject_id": original["id"], "version": 2}
        entry = study_audit.read(
            session, row, "revisions", 0, 10, study_audit.AuditRevision(**read["audit_revision"])
        ).original
        add_prior_delivery(session, study, [entry])
        assert entry.model_dump(mode="json") == latest
    trace = read_trace(
        service, owner, study, RecordTarget(kind="inquiry", id=original["id"], version="1")
    )
    assert [link.target.row_indices for link in trace.inputs if link.target.kind == "code"] == [
        None, [2],
    ]
    assert trace.original["selection"]["focus"] == "D"
    assert client.get(
        versions.replace(study, create(client)["id"]), params={"delivery": True}
    ).status_code == 404


def test_no_fabricated_history_foreign_file_or_invalid_search(saved_csv, monkeypatch):
    client, _, _, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    q = save(client, root, {"kind": "question", "text": "Any contrast?"})
    file = ok(client.post(
        root + "/files", params=op(filename="reserved.csv", purpose="data"),
        content=b"col1,col2\nA,0\n", headers={"Content-Type": "application/octet-stream"},
    ))
    prediction = {"criterion": "positive", "scope": "new sample", "file_id": file["id"]}
    choice = proposed(q, run, screens=[], prediction=prediction)
    def unopened(*args, **kwargs):
        pytest.fail("Registering a future prediction cannot inspect the held-out bytes.")

    monkeypatch.setattr("grammosaic.research.files.verified_bytes", unopened)
    first = save(client, root, choice)
    assert first["selection_snapshot"]["file"]["sha256"] == file["sha256"]
    assert first["selection_snapshot"]["through_event_id"] == 0
    delivery = ok(client.get(
        f"{root}/inquiry/{first['id']}/versions", params={"delivery": True}
    ))[0]["prior_delivery"]
    assert delivery["prediction_file"]["rows"] == 0
    assert not delivery["tables"]
    assert client.post(
        root + "/inquiry", json=op(content=choice, selection_snapshot=first["selection_snapshot"])
    ).status_code == 422
    foreign = "/api/researches/" + create(client)["id"]
    q2 = save(client, foreign, {"kind": "question", "text": "Q"})
    assert client.post(
        foreign + "/inquiry", json=op(content=dict(choice, question_id=q2["id"]))
    ).status_code == 404
    screen = dict(run_id=run.id, artifact_name="data.csv", unit="language")
    for expected, updates in (
        (422, {"selected_rows": [-1]}), (422, {"selected_rows": [1, 1]}),
        (400, {"selected_rows": [2]}),
        (400, {"not_estimated": {"column": "unavailable", "values": ["no"]}}),
    ):
        command = proposed(q, run, screens=[{**screen, **updates}])
        assert client.post(root + "/inquiry", json=op(content=command)).status_code == expected


def test_message_withdrawal_keeps_restored_choice_bound_to_its_own_cutoff():
    def record(label, cutoff):
        return {
            "content": {
                "kind": "comparison", "name": "Sheet",
                "selection": {"focus": label, "screens": [{"selected_rows": [cutoff]}]},
            },
            "selection_snapshot": {"through_event_id": cutoff},
        }

    before, replaced, later = record("A", 1), record("B", 6), record("B", 6)
    later["content"]["name"] = "Hand edited"
    later["selection_snapshot"] = {"through_event_id": 9}
    restored = _replay_revision(replaced, later, before)
    assert restored["content"]["selection"] == before["content"]["selection"]
    assert restored["selection_snapshot"] == before["selection_snapshot"]
    assert restored["content"]["name"] == "Hand edited"
    independent = record("C", 12)
    assert _replay_revision(replaced, independent, before) == independent


@pytest.mark.parametrize("saved_csv", [CSV], indirect=True)
def test_withdrawn_trace_leaves_an_unattributed_gap_only_after_its_date(saved_csv, action_lab):
    client, _, owner, study, run, raw = saved_csv
    root = f"/api/researches/{study}"
    file = ok(client.post(
        root + "/files", params=op(filename="same.csv", purpose="data"),
        content=raw, headers={"Content-Type": "application/octet-stream"},
    ))
    q = save(client, root, {"kind": "question", "text": "Q"})
    choice = proposed(q, run, prediction={
        "criterion": "positive", "scope": "possible copy", "file_id": file["id"],
    })
    first = save(client, root, choice)
    log = Discussion(action_lab, study)
    log.steps = [{"kind": "tool", "name": "workspace.read", "arguments": {
        "part": "evidence", "target": {
            "kind": "code", "id": run.id, "artifact_name": "data.csv", "row_indices": [2],
        },
    }}]
    log.ask("查看 D")
    second = save(client, root, proposed(q, run, **{
        **choice["selection"], "focus": "focus on D",
    }), first)

    def versions():
        result = ok(client.get(
            f"{root}/inquiry/{second['id']}/versions", params={"delivery": True},
        ))
        return [entry["prior_delivery"] for entry in result]

    current, earlier = versions()
    assert current["prediction_file"]["rows"] == current["tables"][0]["selected_rows"] == 1
    assert not current["incomplete"] and not earlier["incomplete"]
    assert earlier["tables"][0]["selected_rows"] == 0
    store = action_lab.runtime.store
    message = store.summaries(owner, study)[0].editable_message
    replace_message(store, owner, study, ReplaceUserMessage(**op(
        event_id=message.event_id, text="修订后继续",
    )))
    current, earlier = versions()
    assert current["incomplete"] and not earlier["incomplete"]
    assert current["prediction_file"]["rows"] == current["tables"][0]["selected_rows"] == 0


def test_union_by_original_cells_only_across_matching_artifacts():
    cover = _Coverage("digest", "candidates.CSV", selected=[4], width=3)
    part = dict(
        kind="table", sha256="digest", table_format="csv", row_indices=[0, 4],
        column_indices=[1, 2],
    )
    cover.add(part, "delivered")
    cover.add(part, "delivered")
    rest = dict(part, column_indices=[0])
    cover.add(dict(rest, table_format="tsv"), "delivered")
    cover.add(dict(rest, sha256="changed"), "delivered")
    cover.add(rest, "not_sent")
    cover.add(rest, "unknown")
    cover.add(dict(rest, row_indices=[4]), "delivered")
    reading = cover.result()
    assert reading.uncertain and reading.other_reading
    assert (reading.rows, reading.selected_rows, reading.complete_rows) == (2, 1, 1)
    assert reading.common_columns == 2


def test_different_sheets_never_supply_each_others_columns():
    cover = _Coverage("digest", "survey.xlsx")
    part = dict(kind="table", sha256="digest", row_indices=[0], column_count=2)
    cover.add(dict(part, sheet="A", column_indices=[0]), "delivered")
    cover.add(dict(part, sheet="B", column_indices=[1]), "delivered")
    result = cover.result()
    assert result.rows == 2 and result.complete_rows == 0
