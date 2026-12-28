"""A working copy keeps its exact adopted basis and one effective selection."""

import pytest
from sqlalchemy import select, text

from grammosaic.app.research.discussion_contracts import ExplorationReference, TrialReference
from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
from grammosaic.app.storage import MemoryRow, ReceiptRecord, ResearchRecord
from grammosaic.data.measurements.models import ContentReference
from grammosaic.errors import InvalidInputError
from grammosaic.research.measurement_interpretations import read, store_for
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
    for copies in ([current, alternative], [alternative, current]):
        result = _read(client, root, ids, input_materials=copies)
        assert [v["column_id"] for v in result["variables"]] == ids
        assert [v["valid_units"] for v in result["descriptive"]["variables"]] == [961, 2031]
        assert result["descriptive"]["common_units"] == 961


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
            TrialReference(draft={"variables": [copy]}),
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


def test_discussion_copy_promoted_only_by_explicit_save_and_replay_keeps_edits(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    original = materials[GB]
    mid = original["id"]
    attachment = TrialReference(draft={"variables": [original], "focus": {"variable_ids": [mid]}})
    snapshot = freeze_reference(service, owner, study, attachment)
    retained_id = snapshot["read_query"]["variables"][0]

    def register():
        with service.database.session() as session:
            record = service.owned(session, owner, study)
            register_discussion_references(record, [snapshot])
            session.commit()
        return client.get(root).json()

    def retained(state):
        return next(m for m in state["materials"] if m["id"] == retained_id)

    state = register()
    assert state["bag"] == [mid]
    copy = retained(state)
    assert copy["reference_only"]
    discussed = read(service, owner, study, retained_id, include_current_material=True)
    assert discussed.material.reference_only
    explicit = _read(client, root, [retained_id], input_materials=[copy])
    assert explicit["descriptive"]["common_units"] == 2031
    _save(client, root, "categories", material_id=mid, included_codes=PRESENT)
    # Source selection needs a reusable material even if matching content exists in a message.
    response = client.post(root + "/bag", json={"variables": [original["measurement"]]})
    response.raise_for_status()
    state = response.json()
    assert len(state["bag"]) == 2 and retained_id not in state["bag"]
    assert retained(state) == copy

    # Explicitly naming the retained ID must win over the otherwise equivalent source.
    response = client.post(root + "/bag", json={"material_ids": [retained_id]})
    response.raise_for_status()
    promoted = retained(response.json())
    assert not promoted.get("reference_only")
    assert promoted["adoption"] == copy["adoption"]
    assert retained_id in response.json()["bag"]
    edited = _save(client, root, "categories", material_id=retained_id, included_codes=PRESENT)
    assert edited["adoption"] != copy["adoption"]
    assert retained(register()) == edited

    client.post(root + "/exclusions", json=op(kind="material", id=retained_id)).raise_for_status()
    old = read(service, owner, study, retained_id, adoption_digest=copy["adoption"]["digest"])
    assert old.material.model_dump(mode="json") == promoted
    assert "material" not in read(service, owner, study, retained_id).model_dump(mode="json")


def test_discussion_of_an_older_draft_keeps_its_own_interpretation(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, [GB])
    original = materials[GB]
    url = root + "/materials/" + original["id"] + "/interpretation"
    before = client.get(url).json()
    request = TrialReference(draft={"variables": [original]})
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
        register_discussion_references(record, [snapshot])
        session.commit()
    retained_id = snapshot["materials"][0]["id"]
    retained = read(service, owner, study, retained_id).model_dump(mode="json")
    assert retained["interpretation_refs"] == before["interpretation_refs"]
