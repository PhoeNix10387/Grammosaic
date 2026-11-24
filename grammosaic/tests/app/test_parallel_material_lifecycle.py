"""A retained parallel reading survives subsequent shelf edits end to end."""
# ruff: noqa: F401,F811

import hashlib
from copy import deepcopy

from grammosaic.app.research.discussion_contracts import ExplorationReference, MaterialReference
from grammosaic.app.research.discussions import freeze_reference, register_discussion_references
from grammosaic.research.objects import ResearchExplorationQuery
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.material_exports import export
from tests.fixtures.parallel_materials import (
    adopt,
    duplicate,
    ok,
    read,
    scope,
    unknown_present,
)
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, create, op


def test_parallel_reading_lifecycle_retains_discussion_files_and_working_copy(journey, tmp_path):
    f = journey
    original = adopt(f, "grambank:Y1")
    other = duplicate(f, original)
    unknown_present(f, other)
    working = deepcopy([original, scope(f, other, {"kind": "language"})])
    identities = [m["id"] for m in working]
    before = read(f, working)
    assert [v["valid_units"] for v in before["descriptive"]["variables"]] == [4, 2]
    frozen = freeze_reference(
        f.service.research,
        f.owner,
        f.research["id"],
        ExplorationReference(
            query={"variables": identities},
            reading={
                "view": "distribution",
                "column_id": other["id"],
                "variable_id": "grambank:Y1",
            },
        ),
    )
    with f.service.research.database.session() as session:
        record = f.service.research.owned(session, f.owner, f.research["id"])
        register_discussion_references(record, [frozen])
        session.commit()
    payload, manifests = export(f, tmp_path / "retained", working)
    retained_bytes = {m.name: (tmp_path / "retained" / m.name).read_bytes() for m in manifests}
    assert payload["sample"]["counts"]["common_units"] == 2

    # Change both interpretation and scope of the original material while preserving
    # the independently interpreted second column and the client-held working copy.
    unknown_present(f, original)
    scope(f, original, {"kind": "language", "family_roots": ["lang0001"]})
    scope(f, other, {"kind": "language", "family_roots": []})
    current = read(f, working)
    assert [v["valid_units"] for v in current["descriptive"]["variables"]] == [0, 0]
    assert current["descriptive"]["common_units"] == 0
    exact = read(f, working, input_materials=working)
    assert exact["descriptive"] == before["descriptive"]
    assert exact["observations"] == before["observations"]
    for manifest in manifests:
        content = (tmp_path / "retained" / manifest.name).read_bytes()
        assert content == retained_bytes[manifest.name]
        assert hashlib.sha256(content).hexdigest() == manifest.sha256
    newest_files, _ = export(f, tmp_path / "current", working)
    assert newest_files["sample"]["counts"]["common_units"] == 0

    retained = f.service.research.read_exploration(
        f.owner,
        f.research["id"],
        ResearchExplorationQuery.model_validate(frozen["read_query"]),
    ).model_dump(mode="json")
    retained_columns = [frozen["column_bindings"][identity] for identity in identities]
    assert [v["column_id"] for v in retained["variables"]] == retained_columns
    assert [v["valid_units"] for v in retained["descriptive"]["variables"]] == [4, 2]
    assert retained["descriptive"]["common_units"] == 2
    assert frozen["request"]["reading"]["column_id"] == other["id"]

    again = freeze_reference(
        f.service.research,
        f.owner,
        f.research["id"],
        ExplorationReference(
            query=frozen["read_query"],
            reading={
                "view": "distribution",
                "column_id": retained_columns[1],
                "variable_id": "grambank:Y1",
            },
        ),
    )
    assert len(again["materials"]) == 2
    assert again["request"]["reading"]["column_id"] == retained_columns[1]
    assert {
        k: v for k, v in again["value"].items() if k not in {"column_ids", "sample_column_ids"}
    } == {k: v for k, v in frozen["value"].items() if k not in {"column_ids", "sample_column_ids"}}
    copy = scope(f, working[1], working[1]["scope"], input_materials=[working[1]], save_as_new=True)
    assert copy["id"] not in identities
    copied = read(f, [copy])
    assert copied["descriptive"]["variables"][0]["valid_units"] == 2
    assert copy["scope"] == working[1]["scope"]
    assert set(identities + [copy["id"]]) <= {m["id"] for m in ok(f.a.get(f.root))["materials"]}


def test_plain_material_attachment_reopens_original_adoption_after_edits_and_bag_removal(journey):
    f = journey
    material = adopt(f, "grambank:Y1")
    material = scope(f, material, {"kind": "language", "family_roots": ["lang0001", "lang0002"]})
    before = read(f, [material])
    assert before["descriptive"]["variables"][0]["valid_units"] == 2
    snapshot = freeze_reference(
        f.service.research,
        f.owner,
        f.research["id"],
        MaterialReference(material_id=material["id"]),
    )
    retained = deepcopy(snapshot["value"])
    unknown_present(f, material)
    scope(f, material, {"kind": "language", "family_roots": []})
    assert read(f, [material])["descriptive"]["variables"][0]["valid_units"] == 0

    # The frontend must send the attachment's exact material, not resolve its
    # unchanged identity back to the edited shelf material.
    query = ResearchExplorationQuery(
        variables=[snapshot["value"]["id"]], input_materials=[snapshot["value"]]
    )

    def reopen():
        result = ok(f.a.post(f.root + "/exploration/read", json=query.model_dump(mode="json")))
        assert result["variables"][0]["scope"] == retained["scope"]
        assert result["variables"][0]["adoption"] == retained["adoption"]
        assert result["observations"] == before["observations"]
        assert result["descriptive"] == before["descriptive"]

    reopen()
    removed = ok(f.a.delete(f.root + "/bag/" + material["id"]))
    assert material["id"] not in removed["bag"]
    assert material["id"] in {item["id"] for item in removed["materials"]}
    reopen()
    assert snapshot["value"] == retained
