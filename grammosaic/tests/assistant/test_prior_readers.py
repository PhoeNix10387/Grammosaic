"""Read the previous subject after a thread loss. Only the provider is replaced."""

from types import SimpleNamespace

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.discussion_scope import previous_subject, prior_readers
from grammosaic.research.discussion_contracts import ReductionReference, ReportReference
from grammosaic.storage.workspace import ReductionRow
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.discussion import Discussion, context, reading
from tests.fixtures.assistant.report_author import draft_report, publish_report
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import comparison_analysis, ok, save
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.transforms import saved_reduction
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def reopen(log, parent):
    def lookup(request):
        [reader] = context(request)["previous_subject"]["readers"]
        assert reader["tool"].replace(".", "__") in {t["name"] for t in request["tools"]}
        return reader

    log.lose = True
    log.read = lookup
    log.ask("请从原件核对。", parent_id=parent)
    [reader] = context(log.requests[-2])["previous_subject"]["readers"]
    return reader, reading(log.requests[-1])


@pytest.mark.parametrize("placement", ["viewing", "attachment"])
def test_previous_processing_selection_reopens_exact_temporary_codes(
    foundation_app, monkeypatch, placement
):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB020"])
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    monkeypatch.setattr(runtime, "client_factory", runtime.client_factory)
    log = Discussion(SimpleNamespace(runtime=runtime, service=service, owner=owner), study)
    material = materials["grambank:GB020"]
    proposed = {**material, "included_codes": ["GB020-0"]}
    page = dict(kind="processing_draft", draft=dict(
        variables=[proposed], focus={"variable_ids": [material["id"]]},
    ))
    location = {"viewing": page} if placement == "viewing" else {"references": [page]}
    parent = log.ask("核对临时类别", **location)
    current = ok(client.post(
        root + "/materials/categories",
        json=op(material_id=material["id"], included_codes=["GB020-1"]),
    ))["materials"][0]
    reader, data = reopen(log, parent)
    assert reader["tool"] == "exploration.read"
    assert reader["arguments"]["query"]["input_materials"] == [proposed]
    column, = data["value"]["variables"]
    assert column["adoption"] == material["adoption"] != current["adoption"]
    assert column["working_copy_changes"] == ["included_codes"]
    assert column["included_codes"] == ["GB020-0"]
    assert service.get(owner, study)["materials"] == [current]


def test_previous_material_edition_and_saved_chart_selections(foundation_app, monkeypatch):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB020"])
    runtime = client.app.state.assistant
    monkeypatch.setattr(runtime, "submit", lambda *args: None)
    # Discussion temporarily replaces this module-scoped runtime's provider.
    monkeypatch.setattr(runtime, "client_factory", runtime.client_factory)
    log = Discussion(SimpleNamespace(runtime=runtime, service=service, owner=owner), study)
    original = materials["grambank:GB020"]["adoption"]
    parent = log.ask(
        "解释这个编码。", references=[dict(kind="material", material_id=original["id"])]
    )
    working = ok(
        client.post(
            root + "/materials/categories",
            json=op(
                material_id=original["id"],
                included_codes=["GB020-0"],
            ),
        )
    )["materials"][0]["adoption"]
    reader, data = reopen(log, parent)
    assert reader["arguments"]["adoption_digest"] == original["digest"]
    assert data["value"]["material"]["adoption"] == original
    state = context(log.requests[-2])["research_state"]
    assert original["id"] not in state.get("measurement_readings", {})
    [change] = state["revised_since_reference"]
    assert change["current_read"] == {
        "tool": "measurement.read",
        "arguments": {"material_id": original["id"], "adoption_digest": working["digest"]},
    }
    log.read = lambda req: change["current_read"]
    log.ask("那现在有哪些类别？", parent_id=parent)
    current = reading(log.requests[-1])["value"]["material"]
    assert current["adoption"] == working != original
    assert current["included_codes"] == ["GB020-0"]

    chart = ok(
        client.post(
            root + "/visualizations",
            json=op(
                title="覆盖",
                material_ids=[original["id"]],
            ),
        )
    )
    keys = [row["object_key"] for row in chart["data"]["observations"][:50]]
    ref = dict(kind="visualization", visualization_id=chart["id"])
    parent = log.ask(
        "与其余语言相比呢？",
        references=[
            dict(**ref, object_keys=keys[:1], selection_mode="compare"),
        ],
    )
    reader, data = reopen(log, parent)
    assert reader["arguments"]["selection_mode"] == "compare"
    assert data["object_key"] == keys[0]
    parent = log.ask("共同样本呢？", references=[dict(**ref, missing_pattern={})])
    reader, data = reopen(log, parent)
    assert reader["arguments"]["missing_pattern"] == []
    assert data["selected_missing_pattern"]["reasons"] == {}
    parent = log.ask("这些语言来自哪里？", references=[dict(**ref, object_keys=keys)])
    reader, data = reopen(log, parent)
    assert reader["arguments"]["kind"] == "message" and keys[0] not in str(reader)
    [selection] = data["value"]["source"]["data"]["references"]
    assert selection["request"]["object_keys"] == keys


def test_previous_analysis_and_change_of_question_on_the_same_table(action_lab, saved_csv):
    client, _, _, study, run, _ = saved_csv
    log = Discussion(action_lab, study)
    analysis = comparison_analysis(client, action_lab.root, run.id)
    source = dict(kind="analysis", id=analysis["id"])
    parent = log.ask("这项分析用了什么？", references=[dict(kind="activity", source=source)])
    reader, data = reopen(log, parent)
    assert reader["arguments"] == source
    assert data["value"]["source"]["code_run_ids"] == [run.id]

    questions = []
    for i, title in enumerate(("总体分布", "组内分布")):
        table = dict(run_id=run.id, artifact_name="data.csv", row_indices=[i])
        use = dict(analysis_id=analysis["id"], purpose=title, table=table)
        question = save(client, action_lab.root, dict(kind="question", text=title, uses=[use]))
        questions.append(question["id"])
    parent = log.ask(
        "这一行说明什么？",
        inquiry_id=questions[0],
        references=[
            dict(kind="code", run_id=run.id, artifact_name="data.csv", row_indices=[0]),
        ],
    )
    log.steps = [
        {
            "kind": "finish",
            "disposition": "answer",
            "text": "转向组内。",
            "direction": {"action": "focus", "question_id": questions[1]},
        }
    ]
    other = log.ask(
        "切到组内比较。", parent_id=parent,
        scope=dict(mode="research", target="组内比较", products=[], forbid=[]),
    )
    log.lose = True
    log.ask("现在的依据是？", parent_id=other)
    frame = context(log.requests[-1])
    assert frame["inquiry"]["focus"] == questions[1] and "previous_subject" not in frame
    [use] = frame["inquiry"]["analyses"]
    assert use["table_read"]["arguments"]["row_indices"] == [1]


def test_previous_report_body_and_reduction_component(clients):
    client, _, config = clients
    service = client.app.state.research
    tools, ctx, store, identity = draft_report(client, config)
    try:
        publish_report(client, tools, ctx, store, identity)
        fit = saved_reduction()
        with service.database.session() as session:
            session.add(ReductionRow(id=fit["id"], research_id=ctx.research_id, payload=fit))
            session.commit()
        refs = [
            freeze_reference(service, ctx.owner, ctx.research_id, ref)
            for ref in (
                ReportReference(report_id=identity),
                ReductionReference(calculation_id=fit["id"], component_index=1),
            )
        ]
        parent = SimpleNamespace(
            payload={"owner": ctx.owner, "references": refs},
            generation=1,
            research_id=ctx.research_id,
            id=ctx.task_id,
        )
        task = SimpleNamespace(payload={"owner": ctx.owner}, research_id=ctx.research_id)
        readers = prior_readers(previous_subject(task, parent, session=None))
        assert {r["tool"] for r in readers} == {"workspace.report.read", "workspace.reduction.read"}
        for reader in readers:
            result = tools.call(ctx, reader["tool"], reader["arguments"])
            assert result.status == "ok", result.error
            value = result.data["value"]
            if reader["tool"] == "workspace.reduction.read":
                assert reader["component_index"] == value["components"][0]["index"] == 1
            else:
                assert value["id"] == identity and "The saved source describes" in str(value)
    finally:
        tools.close()


def test_cited_script_survives_followup_without_a_page_or_replaying_prior_runs():
    def target(run):
        return {
            "kind": "evidence", "id": run,
            "location": {"kind": "code", "id": run, "artifact_name": "table.csv"},
        }

    result = {
        "text": "对照 [原表](E5.file1) 与 [同一版](E5.file2)。",
        "inline_links": {
            "E5.file1": target("cited"), "E5.file2": target("cited"),
            "E1.file1": target("not-cited"),
        },
    }
    parent = SimpleNamespace(
        id="previous", research_id="study", generation=1,
        payload={"owner": "reader", "result": result, "inquiry_id": "q"},
    )
    child = SimpleNamespace(research_id="study", payload={"owner": "reader", "inquiry_id": "q"})
    prior = previous_subject(child, parent, session=None)
    assert prior_readers(prior) == [{"tool": "code.read", "arguments": {"run_id": "cited"}}]
    assert prior["targets"] == []  # no new screen selection or change of research focus
    upload = {"tool": "research.files", "arguments": {"file_id": "survey"}}
    prior["readers"].append(upload)
    parent.payload["session_context"] = {"previous_subject": prior}
    parent.payload["result"] = {
        "text": "见 [改版](E2.file1)。", "inline_links": {"E2.file1": target("corrected")},
    }
    revised = previous_subject(child, parent, session=None)
    assert prior_readers(revised) == [upload, {
        "tool": "code.read", "arguments": {"run_id": "corrected"},
    }]
    assert prior_readers(prior)[0]["arguments"]["run_id"] == "cited"
    for changes in ({"owner": "other"}, {"inquiry_id": "other"},
                    {"parent_turn": {"generation": 0}}):
        other = SimpleNamespace(research_id="study", payload={**child.payload, **changes})
        assert previous_subject(other, parent, session=None) is None
    parent.payload.update(withdrawn=True)
    assert previous_subject(child, parent, session=None) is None


def test_previous_download_reopens_only_a_real_visible_output_in_this_study(saved_csv):
    from grammosaic.storage.workspace import CodeRunRow

    _, service, owner, study, run, _ = saved_csv
    url = f"/api/researches/{study}/code-runs/{run.id}/files/data.csv"
    with service.database.session() as session:
        source = session.get(CodeRunRow, run.id)
        file = {**source.payload["artifacts"][0], "url": url}
        source.payload = {**source.payload, "artifacts": [file]}
        session.flush()
        parent = SimpleNamespace(
            id="previous", research_id=study, generation=1,
            payload={"owner": owner, "result": {"text": f"[表]({url}#download)"}},
        )
        child = SimpleNamespace(research_id=study, payload={"owner": owner})
        assert previous_subject(child, parent, session=session)["readers"] == [
            {"tool": "code.read", "arguments": {"run_id": run.id}},
        ]
        for link in (url.replace(study, "other"), url + ".other", url.replace(run.id, "unknown")):
            parent.payload["result"]["text"] = f"[表]({link})"
            assert previous_subject(child, parent, session=session) is None
        parent.payload["result"]["text"] = f"`[表]({url})`"
        assert previous_subject(child, parent, session=session) is None
