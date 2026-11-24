"""Category choices survive saved discussions while current assistant reads refresh."""
# ruff: noqa: F401,F811

from copy import deepcopy

import pytest

from grammosaic.app.storage import MemoryRow
from grammosaic.assistant.tasks.context import worker_context
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("attachment_kind", ["material", "exploration"])
def test_current_categories_and_saved_discussion_choices_remain_independent(
    journey, attachment_kind
):
    f = journey
    research = f.service.research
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
    pinned = snapshot["value"] if attachment_kind == "material" else snapshot["materials"][0]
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
    if attachment_kind == "exploration":
        # The registered retained material owns its adoption; snapshot content
        # records the source adoption used when the discussion was sent.
        pinned = next(m for m in current["materials"] if m["id"] == pinned["id"])

    def count(material, retained=False):
        query = {"variables": [material["id"]]}
        if retained:
            query["input_materials"] = [material]
        return call("exploration.read", {"query": query})["value"]["descriptive"]["common_units"]

    assert count(changed) == 0
    assert count(original) == 4
    assert count(pinned, retained=True) == 2

    # Material attachments preserve their shelf identity, so a stale explicit
    # input must not overwrite the newer current adoption.
    if attachment_kind == "material":
        stale = f.a.post(
            f.root + "/materials/categories",
            json=op(
                material_id=pinned["id"],
                input_material=pinned,
                included_codes=None,
            ),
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


def test_trial_discussion_retains_unsaved_category_override_as_distinct_adoption(journey):
    from grammosaic.app.research.discussion_contracts import TrialReference
    from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
    from grammosaic.app.storage import ResearchRecord
    from grammosaic.research.measurement_interpretations import store_for

    f = journey
    research = f.service.research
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
        request = TrialReference(
            draft={"variables": [working], "focus": {"variable_ids": [original["id"]]}}
        )
        snapshot = freeze_reference(research, f.owner, f.research["id"], request)
        snapshots.append(snapshot)
        with research.database.session() as session:
            record = session.get(ResearchRecord, f.research["id"])
            register_discussion_references(record, [snapshot])
            retained = next(
                m for m in record.payload["materials"] if m["id"] == snapshot["materials"][0]["id"]
            )
            adoption = store_for(session).adoption(record.id, retained["id"])
            assert retained["included_codes"] == codes
            assert adoption.included_codes == codes
            session.commit()
    assert len({s["materials"][0]["id"] for s in snapshots}) == 3
    assert research.get(f.owner, f.research["id"])["bag"] == [original["id"]]
    for snapshot, expected in zip(snapshots, (2, 0, 4), strict=True):
        query = snapshot["read_query"]
        assert (
            ok(f.a.post(f.root + "/exploration/read", json=query))["descriptive"]["common_units"]
            == expected
        )
