"""Each original artifact supplies its own object identity; task browsing is irrelevant."""

# ruff: noqa: F401,F811
from copy import deepcopy
from uuid import uuid4

import pytest

from grammosaic.app.evidence.navigation_contracts import NavigationRequest
from grammosaic.app.storage import ArtifactRow, TaskRow
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.errors import ConflictError
from tests.fixtures.workspace import clients


def save_artifacts(app, owner, research_id, artifacts):
    identity = str(uuid4())
    with app.state.database.session() as session:
        session.add(
            TaskRow(
                id=identity,
                research_id=research_id,
                kind="assistant",
                status="succeeded",
                version=1,
                generation=1,
                payload={"input": {"id": research_id, "view": {}}, "result": {}},
            )
        )
        session.flush()
        for artifact in artifacts:
            session.add(ArtifactRow(task_id=identity, ref=artifact["result_ref"], payload=artifact))
        session.commit()
    return identity


def resolve(app, owner, research_id, task, artifact):
    return app.state.navigation.resolve(
        owner,
        research_id,
        NavigationRequest(
            task_id=task,
            reference=artifact["result_ref"],
        ),
    )


@pytest.mark.parametrize(
    "tool, value, pointer, selected",
    [
        (
            "workspace.report.read",
            {"id": "report-original", "html": "<p>Original conclusion</p>", "materials": {}},
            "/html",
            "<p>Original conclusion</p>",
        ),
        # The progress write receipt is ReportSummary, without HTML or materials.
        (
            "workspace.report.progress",
            {
                "id": "report-original",
                "research_id": "original",
                "title": "Original report",
                "created_at": "then",
            },
            "/title",
            "Original report",
        ),
        (
            "workspace.reduction.read",
            {"id": "reduction-original", "fixed_parameters": {"a/b~c": [12]}},
            "/fixed_parameters/a~1b~0c/0",
            12,
        ),
        (
            "workspace.reference",
            {
                "kind": "report",
                "request": {"report_id": "report-original"},
                "value": {"html": "Original saved prose"},
            },
            "/value/html",
            "Original saved prose",
        ),
        (
            "workspace.reference",
            {
                "kind": "reduction",
                "request": {"calculation_id": "reduction-original", "component_index": 2},
            },
            "/request/component_index",
            2,
        ),
    ],
)
def test_saved_object_evidence_opens_original_pointer_with_owned_return(
    clients, monkeypatch, tool, value, pointer, selected
):
    from grammosaic.app.research.contracts.continuity import ReferencePosition
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.errors import NotFoundError
    from tests.fixtures.workspace import create

    a, b, _ = clients
    research, other_research, foreign_research = create(a), create(a), create(b)
    with a.app.state.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
        foreign_owner = session.get(ResearchRecord, foreign_research["id"]).owner_id
    artifact = dict(
        tool=tool,
        status="ok",
        result_ref="result:original-saved-object",
        research_id=research["id"],
        data={"value": value},
        input={},
    )
    task = save_artifacts(a.app, owner, research["id"], [artifact])
    other_task = save_artifacts(a.app, owner, research["id"], [])
    canonical = artifact["result_ref"] + "#/data/value" + pointer
    origin = ReferencePosition(task_id=task, reference=artifact["result_ref"])
    command = NavigationRequest(task_id=task, reference=canonical, return_to=origin)

    # Opening the captured evidence must not rerun any scientific or report reader.
    def unexpected(*args, **kwargs):
        pytest.fail("Original evidence navigation called a live reader")

    monkeypatch.setattr(a.app.state.navigation.research, "reduction", unexpected)
    monkeypatch.setattr("grammosaic.app.reports.read_report", unexpected)
    navigation = a.app.state.navigation
    result = navigation.resolve(owner, research["id"], command)
    assert result["status"] == "resolved"
    assert result["target"] == ReferencePosition(task_id=task, reference=canonical).model_dump(
        mode="json"
    )
    assert result["value"] == selected
    assert result["return_to"] == origin.model_dump(mode="json")
    for denied_owner, denied_research, denied_task in (
        (foreign_owner, research["id"], task),
        (owner, other_research["id"], task),
        (owner, research["id"], other_task),
    ):
        with pytest.raises(NotFoundError):
            navigation.resolve(
                denied_owner,
                denied_research,
                command.model_copy(update={"task_id": denied_task, "return_to": None}),
            )
    with pytest.raises(ConflictError):
        navigation.resolve(
            owner,
            research["id"],
            command.model_copy(
                update={"reference": artifact["result_ref"] + "#/data/value/missing"}
            ),
        )
    with a.app.state.database.session() as session:
        row = session.get(ArtifactRow, (task, artifact["result_ref"]))
        assert row.payload == artifact
        row.payload = {**row.payload, "research_id": other_research["id"]}
        session.commit()
    with pytest.raises(ConflictError):
        navigation.resolve(owner, research["id"], command)


def test_variable_read_opens_the_saved_measurement_reference(clients):
    from grammosaic.app.storage import ResearchRecord
    from tests.fixtures.workspace import create

    a, _, _ = clients
    research = create(a)
    with a.app.state.database.session() as session:
        owner = session.get(ResearchRecord, research["id"]).owner_id
    artifact = dict(
        tool="workspace.reference",
        status="ok",
        result_ref="result:other-reference",
        research_id=research["id"],
        data={"value": {"kind": "variable"}},
    )
    task = save_artifacts(a.app, owner, research["id"], [artifact])
    result = resolve(a.app, owner, research["id"], task, artifact)
    assert result["status"] == "resolved"
    assert result["target"]["reference"] == artifact["result_ref"]
    (location,) = result["origins"]
    assert (location["kind"], location["id"], location["pointer"]) == (
        "measurement",
        artifact["result_ref"],
        "/data",
    )


def test_paragraph_excerpts_keep_row_offsets_file_versions_and_the_original_question(clients):
    from grammosaic.app.report_narrative import report_evidence
    from tests.fixtures.workspace import create

    client, other, _ = clients
    rid = create(client)["id"]
    owner = client.get("/api/auth/me").json()["id"]
    path = f"/api/researches/{rid}/evidence"
    rows = []
    for identity, offset, cells in [("a", 30, ["a", "0"]), ("b", 5, ["b", ""])]:
        rows.append({
            "tool": "research.files", "research_id": rid,
            "result_ref": "result:" + identity * 64, "status": "ok",
            "data": {"value": {
                "source": {"upload_id": identity, "sha256": identity * 64},
                "file": {"id": identity, "filename": "same.csv", "sha256": identity * 64,
                         "purpose": "data"},
                "format": "csv", "offset": offset, "columns": ["code", "value"],
                "rows": [["first", "a\\nb"], cells],
            }},
        })
    rows[1]["data"]["value"]["row_numbers"] = [8, 26]
    history = {"tool": "research.history", "research_id": rid, "result_ref": "result:" + "c"*64,
               "status": "ok", "data": {"value": {"items": [{
                   "event_id": 17, "kind": "message", "source": "user_request",
                   "text": "请保留原值。", "at": "2026-12-13T10:00:00Z",
               }]}}}
    save_artifacts(client.app, owner, rid, [*rows, history])
    first, second = [
        {"kind": "passage", "id": r["result_ref"], "pointer": "/data/value/rows/1"}
        for r in rows
    ]
    targets = [
        first, {**first, "pointer": "/data/value/rows/7"}, second,
        {"kind": "observation", "id": history["result_ref"], "pointer": "/data"},
        {**first, "pointer": "/data/value/rows"}, {**first, "id": "result:" + "e"*64},
    ]
    response = client.post(path + "/excerpts", json=targets)
    response.raise_for_status()
    row, bad_index, selected, message, whole, missing = response.json()
    assert row["row"]["number"] == 33 and row["row"]["cells"] == ["a", "0"]
    assert selected["row"]["number"] == 26 and selected["row"]["cells"] == ["b", ""]
    assert row["label"] == selected["label"] and row["row"]["file_id"] != selected["row"]["file_id"]
    assert bad_index["unavailable"] and missing["unavailable"]
    assert message["message_id"] == "17" and message["text"] == "请保留原值。"
    assert message["message_role"] == "user"
    assert "message_role" not in row
    assert not whole.get("row") and "first" not in str(whole)
    assert other.post(path+"/excerpts", json=targets).status_code == 404
    assert client.post(path+"/trace", json=first).json()["excerpt"]["row"] == row["row"]
    cited = report_evidence(first["id"] + "#" + first["pointer"], rows[0], ["a", "0"])
    assert cited.value["location"]["row"] == 33 and "cells" not in cited.value


def test_a_saved_filtered_row_with_missing_source_numbers_never_uses_preview_offset():
    from grammosaic.research.source_excerpts import selected_excerpt

    value = {
        "file": {"id": "a", "filename": "same.csv", "sha256": "x"},
        "source": {"upload_id": "a", "sha256": "x"},
        "format": "csv", "offset": 8, "columns": ["code"], "row_numbers": [3],
    }
    saved = {"tool": "research.files", "data": {"value": value}}
    excerpt = selected_excerpt(saved, "/data/value/rows/1", ["q"])
    assert excerpt.row is None and excerpt.unavailable


def test_passage_opens_the_cited_original_unit_only_and_respects_ownership(clients):
    from grammosaic.research.cited_objects import cited_objects
    from tests.fixtures.workspace import create

    client, _, _ = clients
    rid = create(client)["id"]
    ref = "result:" + "a" * 64
    source = {"id": "publication", "title": "Example", "release": "v7"}
    original = {
        "tool": "literature.contents", "research_id": rid, "result_ref": ref, "status": "ok",
        "data": {"value": {"source": source, "units": [
            {"id": "a", "page": 17, "text": "The first sample."},
            {"id": "b", "page": 19, "text": "The second sample."},
        ]}},
    }
    save_artifacts(client.app, client.get("/api/auth/me").json()["id"], rid, [original])
    address, = cited_objects(original, "/data/value/units/1/text")
    other, = cited_objects(original, "/data/value/units/0/text")
    assert not address.overlaps(other)
    result = client.post(f"/api/researches/{rid}/evidence/trace", json=address.model_dump())
    result.raise_for_status()
    assert result.json()["original"]["source"] == source
    assert result.json()["original"]["reading"]["location"] == {"id": "b", "page": 19}
    span, = cited_objects(original, "/data/value/units/1/text/@4:10")
    excerpt = client.post(f"/api/researches/{rid}/evidence/trace", json=span.model_dump())
    excerpt.raise_for_status()
    selected = excerpt.json()["original"]
    assert selected["source"] == source
    assert selected["reading"]["location"]["page"] == 19
    assert selected["reading"]["location"]["character_start"] == 4
    assert selected["content"] == {"text": "second"}
    assert result.json()["original"]["content"]["text"] == "The second sample."
    assert "The first sample." not in result.text
    foreign = create(client)["id"]
    assert client.post(f"/api/researches/{foreign}/evidence/trace", json=address.model_dump()).status_code == 404


def test_excerpt_identifies_assistant_prose_without_rewriting_it():
    from grammosaic.research.source_excerpts import _message

    for kind in ("reply", "result"):
        text = "**对照**\n\n[文献](https://example.org/)"
        reply = _message({"kind": kind, "event_id": 23, "text": text})
        assert reply.message_role == "assistant"
        assert reply.text == text and reply.message_id == "23"
