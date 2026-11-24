"""Code files expose saved foundation associations without prepared research assets."""
# ruff: noqa: F401,F811

import json
from types import SimpleNamespace

import pytest

from grammosaic.data.sources.connections import FoundationConnections
from grammosaic.errors import ConflictError
from grammosaic.research.code_inputs import (
    AttributesInput,
    MatchingInput,
    PhylogenyInput,
    resolve_files,
)
from tests.fixtures.foundation import foundation_app


def export(service, request, directory):
    receipt = resolve_files(service, "unused-owner", "unused-research", [request], directory)[0]
    return receipt, json.loads((directory / request.name).read_text())


@pytest.mark.parametrize("source", ["grambank", "wals"])
def test_matching_exports_all_languages_and_saved_decisions(foundation_app, tmp_path, source):
    _, service = foundation_app
    connections = FoundationConnections(service.evidence.foundation.root)
    expected = connections.matching(source, "dplace-dataset-ea")
    receipt, payload = export(
        service,
        MatchingInput(
            kind="matching",
            name="matching.json",
            language_source=source,
            society_collection_id="dplace-dataset-ea",
        ),
        tmp_path / "files",
    )
    assert {key: payload[key] for key in expected} == expected
    assert payload["unmatched_languages"]
    assert len(payload["languages"]) > len(payload["unmatched_languages"])
    assert receipt.rows == len(expected["matches"])
    assert receipt.layout["observation_join"]["observations[].object_key"] == {
        "language": "matches[].language_object_id", "society": "matches[].society_object_id",
    }
    assert receipt.provenance["foundation"] == connections.provenance()
    assert "read_assets_id" not in payload


def test_original_run_input_explains_selected_and_unmatched_societies(foundation_app, tmp_path):
    from grammosaic.research.code import read_bound_assignment

    _, service = foundation_app
    run_id, collection = "saved", "dplace-dataset-sccs"
    files_dir = tmp_path / "code-runs" / run_id / "files"
    files_dir.parent.mkdir(parents=True)
    receipt, payload = export(service, MatchingInput(
        kind="matching", name="societies", language_source="grambank",
        society_collection_id=collection,
    ), files_dir)
    run = SimpleNamespace(id=run_id, title="Frozen decisions", resolved_files=[receipt])
    # No live foundation available to this reader.
    original = SimpleNamespace(config=SimpleNamespace(runtime_root=tmp_path))
    unmatched = next(r for r in payload["matches"] if r["state"] != "matched")
    for row in (payload["matches"][0], unmatched):
        read = read_bound_assignment(original, run, "societies", row["society_object_id"])
        assert read["decision_example"]["state"] == row["state"]
        assert read["decision_example"]["society"]["object_id"] == row["society_object_id"]
        assert read["sha256"] == receipt.sha256
        assert read["matching_rule"] == payload["foundation"]["language-society"]["matching_rule"]
        assert all(c["society_object_id"] == row["society_object_id"] for c in read["candidates"])
    path = files_dir / "societies"
    path.chmod(0o600)
    path.write_bytes(b"{}")
    with pytest.raises(ConflictError, match="Saved matching input changed"):
        read_bound_assignment(original, run, "societies")


def test_attributes_export_explicit_source_ids_and_both_endpoints(foundation_app, tmp_path):
    _, service = foundation_app
    connections = FoundationConnections(service.evidence.foundation.root)
    ids = ["grambank:nama1264", "wals:eng", "dplace:dplace-dataset-ea:Aa3"]
    receipt, payload = export(
        service,
        AttributesInput(kind="attributes", name="attributes.json", object_keys=ids),
        tmp_path / "files",
    )
    assert payload["objects"] == connections.attributes(object_ids=ids)
    assert {obj["object_id"] for obj in payload["objects"]} == set(ids)
    assert receipt.rows == 3
    assert receipt.provenance["object_ids"] == ids
    assert "catalog_context_id" not in receipt.provenance
    assert payload["foundation"] == connections.provenance()
    by_id = {obj["object_id"]: obj for obj in payload["objects"]}
    assert by_id[ids[0]]["geography"]["latitude"] == "-25.0747"
    assert by_id[ids[2]]["geography"]["latitude"] == "-26"
    assert by_id[ids[0]]["language_reference"]


def test_legacy_object_hash_is_never_guessed_as_source_id(foundation_app, tmp_path):
    _, service = foundation_app
    with pytest.raises(ConflictError, match="Unknown foundation object IDs"):
        export(
            service,
            AttributesInput(
                kind="attributes", name="unknown.json", object_keys=["object:" + "a" * 64]
            ),
            tmp_path / "files",
        )


def test_phylogeny_exports_saved_reference_paths_without_calculation(foundation_app, tmp_path):
    _, service = foundation_app
    connections = service.evidence.foundation.connections
    references = ["edge:STATE_0:3268", "graft:abip1241"]
    receipt, payload = export(
        service,
        PhylogenyInput(kind="phylogeny", name="tree.json", reference_ids=references),
        tmp_path / "files",
    )
    assert payload["phylogeny"] == connections.phylogeny(references)
    assert receipt.provenance["reference_ids"] == references
    assert receipt.rows is None
    assert (tmp_path / "files" / "tree.json").stat().st_mode & 0o222 == 0


def test_observed_keyed_and_matched_coverage(foundation_app):
    from grammosaic.research.data_connections import read_connections

    _, service = foundation_app
    def coverage(ids):
        return read_connections(service, {"kind": "coverage", "measurement_ids": ids})["summary"]
    single = coverage(["wals:49A"])
    assert single["matched_sample"] is None
    column, = single["columns"]
    assert column["source_observed_objects"] == 261
    assert column["usable_objects_with_glottocode"] == column["distinct_usable_glottocodes"] == 259
    joint = coverage(["grambank:GB072", "wals:49A"])
    assert 0 < joint["matched_sample"]["languages"] <= 259
    assert joint["matched_sample"]["language_columns"] == ["grambank:GB072", "wals:49A"]
    assert joint["matched_sample"]["society_columns"] == []
    assert joint["matched_sample"]["matching"] is None
    language_measures = [
        "grambank:GB433", "grambank:GB430", "grambank:GB431", "grambank:GB065",
    ]
    matched = coverage([*language_measures, "dplace:SCCS270"])["matched_sample"]
    assert matched["language_columns"] == language_measures
    assert matched["society_columns"] == ["dplace:SCCS270"]
    assert matched["matching"]["society_collection_id"] == "dplace-dataset-sccs"
    assert matched["matching"]["language_source"] == "grambank"
    assert matched["languages"] == matched["societies"] == matched["common_units"] == 138
    identities = service.evidence.foundation.connections
    assert identities.objects(["grambank:abad1241"])[0]["glottolog_iso639_3"] == "kbt"
    conflict = identities.iso_identity("norw1258")
    assert conflict["iso639_3_conflict"]
    assert len({iso for codes in conflict["iso639_3_candidates"].values() for iso in codes}) > 1
