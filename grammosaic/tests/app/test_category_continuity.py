"""Category choices survive saved discussions while current assistant reads refresh."""
# ruff: noqa: F401,F811

from copy import deepcopy

import pytest

from grammosaic.assistant.tasks.context import worker_context
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.storage.workspace import MemoryRow
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import clients, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("attachment_kind", ["material", "exploration"])
def test_current_categories_and_saved_discussion_choices_remain_independent(
    journey, attachment_kind
):
    f = journey
    research = f.service
    original = ok(
        f.a.post(
            f.root + "/bag",
            json={
                "variables": [
                    {"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}
                ]
            },
        )
    )["materials"][0]
    selected = ok(
        f.a.post(
            f.root + "/materials/categories",
            json=op(
                material_id=original["id"],
                included_codes=["Y1-1"],
                save_as_new=True,
            ),
        )
    )["materials"][0]
    assert selected["measurement"] == original["measurement"]
    assert selected["id"] != original["id"]

    tasks = TaskStore(research, f.config)
    reference = (
        {"kind": "material", "material_id": selected["id"]}
        if attachment_kind == "material"
        else {"kind": "exploration", "query": {"variables": [selected["id"]]}}
    )
    task = tasks.command(
        f.owner,
        f.research["id"],
        "start",
        StartTask(
            **op(
                expected_version=research.get(f.owner, f.research["id"])["version"],
                question="Inspect the saved category choice",
                references=[reference],
            )
        ),
    )
    snapshot = deepcopy(task["references"][0])
    pinned = (
        snapshot["value"] if attachment_kind == "material"
        else snapshot["read_query"]["input_materials"][0]
    )
    assert pinned["id"] == selected["id"]
    assert pinned["adoption"] == selected["adoption"]
    assert pinned["included_codes"] == ["Y1-1"]

    correction = op(
        material_id=selected["id"],
        included_codes=[],
        operation_basis={
            "reason": "Expert correction: omit this category from the current comparison"
        },
    )
    changed = ok(f.a.post(f.root + "/materials/categories", json=correction))["materials"][0]
    assert changed["adoption"] != selected["adoption"]
    assert tasks.get(f.owner, f.research["id"], task["id"])["references"][0] == snapshot

    tools = ResearchTools(research, f.config)
    ctx = tools.begin(f.owner, f.research["id"])

    def call(name, args):
        reply = tools.call(ctx, name, args)
        assert reply.status == "ok", reply
        return reply.data

    current = call("workspace.read", {})["value"]
    frame = worker_context(ctx, {"references": [snapshot]}, "Continue discussion", None, {}, [])
    assert frame["references"] == [snapshot]
    assert (
        next(m for m in frame["research_state"]["materials"] if m["id"] == selected["id"])[
            "included_codes"
        ]
        == []
    )
    assert (
        next(m for m in current["materials"] if m["id"] == selected["id"])["included_codes"] == []
    )
    assert (
        next(m for m in current["materials"] if m["id"] == original["id"])["included_codes"] is None
    )
    assert {item["id"] for item in current["materials"]} == {original["id"], selected["id"]}

    def count(material, retained=False):
        query = {"variables": [material["id"]]}
        if retained:
            query["input_materials"] = [material]
        return call("exploration.read", {"query": query})["value"]["descriptive"]["common_units"]

    assert count(changed) == 0
    assert count(original) == 4
    assert count(pinned, retained=True) == 2

    # Neither attachment can overwrite the latest adoption from its older version.
    stale = f.a.post(
        f.root + "/materials/categories",
        json=op(material_id=pinned["id"], input_material=pinned, included_codes=None),
    )
    assert stale.status_code == 409, stale.text
    recovered = ok(
        f.a.post(
            f.root + "/materials/categories",
            json=op(
                material_id=pinned["id"],
                input_material=pinned,
                included_codes=["Y1-1"],
                save_as_new=True,
            ),
        )
    )["materials"][0]
    assert recovered["id"] not in {selected["id"], original["id"], pinned["id"]}
    assert count(recovered) == 2
    assert count(changed) == 0
    assert tasks.get(f.owner, f.research["id"], task["id"])["references"][0] == snapshot

    with research.database.session() as session:
        reason = session.get(
            MemoryRow,
            f"operation:{f.research['id']}:{correction['operation_id']}:material_categories_saved",
        )
        assert reason is not None
        assert correction["operation_basis"]["reason"] in str(reason.payload)


def test_draft_without_an_adoption_cannot_inherit_a_live_reading_by_id(journey):
    from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
    from grammosaic.research.discussion_contracts import ProcessingDraftReference
    from grammosaic.storage.workspace import ResearchRecord

    f = journey
    variable = {"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}
    original = ok(f.a.post(f.root + "/bag", json={"variables": [variable]}))["materials"][0]
    assert original["adoption"]
    draft = {**original, "adoption": None}
    request = ProcessingDraftReference(
        draft={"variables": [draft], "focus": {"variable_ids": [draft["id"]]}}
    )
    snapshot = freeze_reference(f.service, f.owner, f.research["id"], request)
    assert snapshot["request"]["draft"]["variables"][0]["adoption"] is None
    assert not snapshot["measurement_readings"]
    assert snapshot["read_query"] is None
    with f.service.database.session() as session:
        record = session.get(ResearchRecord, f.research["id"])
        before = deepcopy(record.payload)
        check_discussion_references(record, [snapshot])
        assert record.payload == before


def test_draft_query_depends_on_the_full_sample_but_not_other_draft_columns(journey):
    from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
    from grammosaic.research.discussion_contracts import ProcessingDraftReference
    from grammosaic.storage.workspace import ResearchRecord

    f = journey
    variable = {"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}
    original = ok(f.a.post(f.root + "/bag", json={"variables": [variable]}))["materials"][0]
    unresolved = {**original, "id": "draft:second", "adoption": None}
    visible = [original["id"]]
    for sample in ([*visible, unresolved["id"]], None):
        request = ProcessingDraftReference(draft={
            "variables": [original, unresolved],
            "focus": {"variable_ids": visible, "sample_variables": sample},
        })
        snapshot = freeze_reference(f.service, f.owner, f.research["id"], request)
        assert len(snapshot["request"]["draft"]["variables"]) == 2
        assert set(snapshot["measurement_readings"]) == set(visible)
        with f.service.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            check_discussion_references(record, [snapshot])
            session.commit()
        if sample:
            assert snapshot["read_query"] is None
        else:
            reading = ok(f.a.post(f.root + "/exploration/read", json=snapshot["read_query"]))
            assert reading["descriptive"]["common_units"] == 4


def test_processing_discussion_preserves_overrides_without_adopting_them(journey):
    from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
    from grammosaic.research.discussion_contracts import ProcessingDraftReference
    from grammosaic.storage.workspace import ResearchRecord

    f = journey
    research = f.service
    original = ok(
        f.a.post(
            f.root + "/bag",
            json={
                "variables": [
                    {"id": "grambank:Y1", "sha256": f.variables.cards["grambank:Y1"]["sha256"]}
                ]
            },
        )
    )["materials"][0]
    snapshots = []
    for codes in (["Y1-1"], [], None):
        working = {**original, "included_codes": codes}
        request = ProcessingDraftReference(
            draft={"variables": [working], "focus": {"variable_ids": [original["id"]]}}
        )
        snapshot = freeze_reference(research, f.owner, f.research["id"], request)
        snapshots.append(snapshot)
        with research.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            before = deepcopy(record.payload)
            check_discussion_references(record, [snapshot])
            assert record.payload == before
            session.commit()
        assert snapshot["read_query"]["input_materials"] == [working]
    state = research.get(f.owner, f.research["id"])
    assert state["materials"] == [original]
    assert state["bag"] == [original["id"]]
    for snapshot, expected in zip(snapshots, (2, 0, 4), strict=True):
        query = snapshot["read_query"]
        assert (
            ok(f.a.post(f.root + "/exploration/read", json=query))["descriptive"]["common_units"]
            == expected
        )
