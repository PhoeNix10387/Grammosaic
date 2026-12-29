"""A working copy keeps its exact adopted basis and one effective selection."""

import pytest
from sqlalchemy import select, text

from grammosaic.app.research.discussions import check_discussion_references, freeze_reference
from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import InvalidInputError
from grammosaic.research.choices import SaveRequirement
from grammosaic.research.discussion_contracts import (
    ExplorationReference,
    ProcessingDraftReference,
)
from grammosaic.research.material_versions import store_for
from grammosaic.research.measurement_interpretations import read
from grammosaic.research.user_messages import latest_editable_input, record_user_message
from grammosaic.storage.workspace import MemoryRow, ReceiptRecord, ResearchRecord, TaskRow
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.workspace import op

GB = "grambank:GB059"
PRESENT = ["GB059-1"]
INDO = {"kind": "language", "family_roots": ["indo1319"]}


def _read(client, root, ids, **options):
    response = client.post(
        root + "/exploration/read", json={"variables": ids, "limit": 1, **options}
    )
    response.raise_for_status()
    return response.json()


def _save(client, root, path, **options):
    response = client.post(root + "/materials/" + path, json=op(**options))
    response.raise_for_status()
    return response.json()["materials"][0]


@pytest.mark.parametrize("author", ["user", "assistant"])
def test_guidance_and_revision_reopen_the_same_exploration_as_the_message(foundation_app, author):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    identity = materials[GB]["id"]
    request = {"kind": "exploration", "query": {"variables": [identity], "limit": 1}}
    snapshot = client.post(root + "/references/read", json=request).raise_for_status().json()
    assert not snapshot["request"]["query"].get("input_materials")
    assert snapshot["read_query"]["input_materials"][0]["adoption"] == materials[GB]["adoption"]
    task_id = op()["operation_id"]
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        task = TaskRow(
            id=task_id, research_id=study, kind="discussion", status="running",
            version=1, generation=1, payload={"references": [snapshot]},
        )
        session.add(task)
        session.flush()
        message = record_user_message(
            session, record, task, operation_id=task_id, text="保留全部已记录的语言。",
        )
        original = latest_editable_input(session, study).references[0]
        session.commit()
    service.save_requirement(
        owner, study,
        SaveRequirement(**op(
            text="按图中的范围比较。", author=author,
            source_message_event_id=message.event_id if author == "user" else None,
        )),
        task_context={"task_id": task_id, "generation": 1},
    )
    with service.database.session() as session:
        session.get(TaskRow, task_id).status = "completed"
        session.commit()
    first = client.get(root).json()["requirements"][0]
    _save(client, root, "categories", material_id=identity, included_codes=PRESENT)
    revised = client.post(
        root + "/requirements",
        json=op(requirement_id=first["id"], expected_version=1, text="沿用原图中的范围。"),
    ).raise_for_status().json()["requirements"][0]
    for entry in (first, revised, revised["history"][0]):
        assert entry["references"] == [original]
    reopened = client.post(
        root + "/references/read", json=revised["references"][0],
    ).raise_for_status().json()
    frozen = client.post(root + "/exploration/read", json=reopened["read_query"])
    assert frozen.raise_for_status().json()["descriptive"]["common_units"] == 2031
    assert _read(client, root, [identity])["descriptive"]["common_units"] == 961


def test_measurement_code_cannot_create_a_material_during_a_read(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, [GB])
    original = materials[GB]
    invented = {**original, "id": "GB059", "scope": INDO}
    before = client.get(root).json()["materials"]
    response = client.post(
        root + "/exploration/read", json={"variables": ["GB059"], "input_materials": [invented]}
    )
    assert response.status_code == 409
    assert "保存时返回的材料编号" in response.json()["detail"]
    _read(client, root, [original["id"]], input_materials=[{**original, "scope": INDO}])
    assert client.get(root).json()["materials"] == before


def test_reject_two_versions_in_either_order_and_keep_parallel_materials(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, [GB])
    original = materials[GB]
    mid = original["id"]
    draft = {**original, "included_codes": PRESENT}
    current = _save(client, root, "categories", material_id=mid, included_codes=PRESENT)
    assert current["adoption"] != original["adoption"]
    for other in (original, draft, current):
        for copies in ([original, other], [other, original]):
            response = client.post(
                root + "/exploration/read", json={"variables": [mid], "input_materials": copies}
            )
            assert response.status_code == 422, response.text
            assert "工作副本" in response.text

    historical = _read(client, root, [mid], input_materials=[original])
    column = historical["variables"][0]
    assert column["adoption"] == original["adoption"]
    assert not column.get("working_copy_changes")
    assert historical["descriptive"]["common_units"] == 2031
    alternative = _save(
        client,
        root,
        "categories",
        material_id=mid,
        input_material=original,
        included_codes=None,
        save_as_new=True,
    )
    ids = [mid, alternative["id"]]
    assert ids[0] != ids[1]
    # One supplied copy must not turn a measurement code into a material ID,
    # either in a displayed variable or in a hidden denominator.
    for item in (current, alternative):
        for selection in (
            {"variables": [GB]}, {"variables": [item["id"]], "sample_variables": [GB]}
        ):
            response = client.post(
                root + "/exploration/read", json={**selection, "input_materials": [item]}
            )
            assert response.status_code == 400, response.text
            assert "材料编号" in response.json()["detail"] and item["id"] in response.text
    for copies in ([current, alternative], [alternative, current]):
        result = _read(client, root, ids, input_materials=copies)
        assert [v["column_id"] for v in result["variables"]] == ids
        assert [v["valid_units"] for v in result["descriptive"]["variables"]] == [961, 2031]
        assert result["descriptive"]["common_units"] == 961


@pytest.mark.parametrize("path", ["categories", "scope"])
def test_saving_from_a_message_preserves_a_later_rename(foundation_app, path):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    mid = materials[GB]["id"]
    snapshot = freeze_reference(
        service, owner, study, ExplorationReference(query={"variables": [mid]})
    )
    original = snapshot["read_query"]["input_materials"][0]
    client.patch(root + "/materials/" + mid, json=op(name="Renamed")).raise_for_status()
    edit = (
        dict(material_id=mid, input_material=original, included_codes=PRESENT)
        if path == "categories"
        else dict(material_ids=[mid], input_materials=[original], scope=INDO)
    )
    current = _save(client, root, path, **edit)
    assert current["id"] == mid
    assert current["name"] == "Renamed"
    assert current["adoption"] != original["adoption"]

    copy = _save(client, root, path, **edit, save_as_new=True)
    assert copy["id"] != mid
    assert copy["name"] == materials[GB]["name"]
    assert copy["scope"] == current["scope"]
    assert copy["included_codes"] == current["included_codes"]
    assert client.get(root).json()["materials"] == [current, copy]
    assert original == materials[GB]


def test_preview_and_both_edit_paths_share_effective_selection(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    original = materials[GB]
    mid = original["id"]
    scoped = {**original, "scope": INDO}
    limited = {**original, "included_codes": PRESENT}
    both = {**limited, "scope": INDO}
    for draft, changes in (
        (scoped, ["scope"]),
        (limited, ["included_codes"]),
        (both, ["scope", "included_codes"]),
    ):
        preview = _read(client, root, [mid], input_materials=[draft])
        column = preview["variables"][0]
        assert column["adoption"] == original["adoption"]
        assert column["working_copy_changes"] == changes
        assert column["scope"]["family_roots"] == draft["scope"]["family_roots"]
        assert column["included_codes"] == draft["included_codes"]
        if draft is scoped:
            assert (preview["total"], preview["descriptive"]["common_units"]) == (78, 67)
        elif draft is limited:
            assert preview["descriptive"]["common_units"] == 961
    assert client.get(root).json()["materials"] == [original]
    assert read(service, owner, study, mid, include_current_material=True).material == read(
        service, owner, study, mid, adoption_digest=original["adoption"]["digest"]
    ).material
    # Both edits applied to the same retained reading produce the very same adoption.
    first = _save(client, root, "scope", material_ids=[mid], input_materials=[limited], scope=INDO)
    assert first["adoption"] != original["adoption"]
    assert first["included_codes"] == PRESENT
    assert first["scope"]["family_roots"] == ["indo1319"]
    current = read(service, owner, study, mid, include_current_material=True)
    assert current == read(service, owner, study, mid, adoption_digest=first["adoption"]["digest"])
    assert current.material.included_codes == PRESENT
    assert "indo1319" in current.scope_labels
    restored = _save(client, root, "categories", material_id=mid, included_codes=None)
    restored = _save(
        client,
        root,
        "scope",
        material_ids=[mid],
        input_materials=[restored],
        scope=original["scope"],
    )
    assert restored == original
    second = _save(
        client, root, "categories", material_id=mid, input_material=scoped, included_codes=PRESENT
    )
    assert second == first
    with service.database.session() as session:
        reference = ContentReference.model_validate(second["adoption"])
        adoption = store_for(session).adoption_content(study, reference)
        assert adoption.scope == second["scope"]
        assert adoption.included_codes == PRESENT
    saved = _read(client, root, [mid])
    assert not saved["variables"][0].get("working_copy_changes")
    assert saved["descriptive"]["common_units"] == preview["descriptive"]["common_units"]
    frozen = client.post(
        root + "/samples/read", json={"sample_ref": preview["descriptive"]["sample_ref"]}
    )
    frozen.raise_for_status()
    retained = frozen.json()["columns"][mid]
    assert retained["working_copy_changes"] == ["scope", "included_codes"]
    assert retained["adoption"] == original["adoption"]
    assert retained["scope"] == second["scope"]
    assert retained["included_codes"] == PRESENT


def test_reordering_the_same_scope_and_codes_preserves_the_adoption(foundation_app):
    client, service = foundation_app
    _, root, _, materials = setup_study(client, service, [GB])
    original = materials[GB]
    mid = original["id"]
    roots = ["aust1307", "indo1319"]
    scoped = {**original, "scope": {"kind": "language", "family_roots": roots}}
    codes = ["GB059-0", "GB059-1"]
    saved = _save(
        client, root, "categories", material_id=mid, input_material=scoped, included_codes=codes
    )
    reverse = {
        **saved,
        "scope": {**saved["scope"], "family_roots": roots[::-1]},
        "included_codes": codes[::-1],
    }
    preview = _read(client, root, [mid], input_materials=[reverse])
    assert not preview["variables"][0].get("working_copy_changes")
    assert (
        _save(
            client,
            root,
            "scope",
            material_ids=[mid],
            input_materials=[reverse],
            scope=reverse["scope"],
        )
        == saved
    )
    assert (
        _save(
            client,
            root,
            "categories",
            material_id=mid,
            input_material=reverse,
            included_codes=codes[::-1],
        )
        == saved
    )


def test_invalid_category_or_scope_does_not_write_any_part_of_a_save(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB, "wals:81A"])
    original, other = materials[GB], materials["wals:81A"]
    mid = original["id"]
    bad_scope = {**original, "scope": {"kind": "language", "family_roots": ["typo"]}}
    bad_codes = {**original, "included_codes": ["typo"]}

    def state():
        with service.database.session() as session:
            record = session.get(ResearchRecord, study)
            adoptions = session.execute(
                text(
                    "SELECT material_id, digest FROM measurement_adoption_contents "
                    "WHERE research_id=:study"
                ),
                {"study": study},
            )
            history = session.scalars(select(MemoryRow.id).where(MemoryRow.research_id == study))
            return record.payload, record.version, set(adoptions), set(history)

    before = state()
    empty_root = {**original, "scope": {"kind": "language", "family_roots": ["  "]}}
    for copy in (bad_scope, empty_root, bad_codes, {**original, "included_codes": PRESENT * 2}):
        response = client.post(
            root + "/exploration/read", json={"variables": [mid], "input_materials": [copy]}
        )
        assert response.status_code == 400, response.text
        for attachment in (
            ExplorationReference(query={"variables": [mid], "input_materials": [copy]}),
            ProcessingDraftReference(draft={"variables": [copy]}),
        ):
            with pytest.raises(InvalidInputError):
                freeze_reference(service, owner, study, attachment)
    for save_as_new in (False, True):
        for path, fields in (
            ("categories", dict(material_id=mid, input_material=bad_scope, included_codes=PRESENT)),
            ("scope", dict(material_ids=[mid], input_materials=[bad_codes], scope=INDO)),
            (
                "scope",
                dict(
                    material_ids=[other["id"], mid], input_materials=[other, bad_codes], scope=INDO
                ),
            ),
        ):
            request = op(**fields, save_as_new=save_as_new)
            response = client.post(root + "/materials/" + path, json=request)
            assert response.status_code == 400, response.text
            assert response.json()["code"] == "invalid_input"
            assert state() == before
            with service.database.session() as session:
                assert session.get(ReceiptRecord, (owner, request["operation_id"])) is None


def test_processing_and_exploration_discuss_same_version_without_publishing_copies(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    original = materials[GB]
    mid = original["id"]
    draft = ProcessingDraftReference(
        draft={"variables": [original], "focus": {"variable_ids": [mid]}}
    )
    page = ExplorationReference(query={"variables": [mid]})
    snapshots = [freeze_reference(service, owner, study, item) for item in (draft, page)]
    query = snapshots[0]["read_query"]
    assert query == snapshots[1]["read_query"]
    assert query["variables"] == [mid]
    assert query["input_materials"] == [original]

    with service.database.session() as session:
        record = service.owned(session, owner, study)
        check_discussion_references(record, snapshots)
        check_discussion_references(record, snapshots)
        session.commit()
    assert client.get(root).json()["materials"] == [original]
    assert _read(client, root, [mid])["descriptive"]["common_units"] == 2031
    edited = _save(client, root, "categories", material_id=mid, included_codes=PRESENT)
    assert edited["adoption"] != original["adoption"]
    assert _read(client, root, [mid])["descriptive"]["common_units"] == 961
    replay = client.post(root + "/exploration/read", json=query)
    replay.raise_for_status()
    assert replay.json()["descriptive"]["common_units"] == 2031
    assert replay.json()["variables"][0]["adoption"] == original["adoption"]
    # Reattaching the earlier version never writes it back over the edited selection.
    reopened = freeze_reference(service, owner, study, ExplorationReference(query=query))
    assert reopened["read_query"] == query
    with service.database.session() as session:
        check_discussion_references(service.owned(session, owner, study), [reopened, snapshots[0]])
        session.commit()
    state = client.get(root).json()
    assert state["materials"] == [edited]
    assert state["bag"] == [mid]
    # An explicit exclusion still blocks a new calculation on that material.
    client.post(root + "/exclusions", json=op(kind="material", id=mid)).raise_for_status()
    assert client.post(root + "/exploration/read", json=query).status_code == 409
    old = read(service, owner, study, mid, adoption_digest=original["adoption"]["digest"])
    assert old.material.model_dump(mode="json") == original
    assert "material" not in read(service, owner, study, mid).model_dump(mode="json")


def test_discussion_of_an_older_draft_keeps_its_own_interpretation(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    original = materials[GB]
    url = root + "/materials/" + original["id"] + "/interpretation"
    before = client.get(url).json()
    request = ProcessingDraftReference(draft={"variables": [original]})
    snapshot = freeze_reference(service, owner, study, request)
    updated = client.put(
        url,
        json={
            "measurement": before["measurement_ref"],
            "expected_interpretations": before["interpretation_refs"],
            "statement": "An independent interpretation for a later research question.",
            "basis": "Synthetic correction to distinguish two revisions.",
        },
    )
    updated.raise_for_status()
    assert updated.json()["interpretation_refs"] != before["interpretation_refs"]
    assert freeze_reference(service, owner, study, request) == snapshot
    with service.database.session() as session:
        record = service.owned(session, owner, study)
        check_discussion_references(record, [snapshot])
        session.commit()
    pinned = snapshot["request"]["draft"]["variables"][0]
    assert pinned == original
    retained = read(
        service, owner, study, pinned["id"], adoption_digest=pinned["adoption"]["digest"]
    ).model_dump(mode="json")
    assert retained["interpretation_refs"] == before["interpretation_refs"]
