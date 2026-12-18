"""Code files expose saved foundation associations without prepared research assets."""
# ruff: noqa: F401,F811

import json
from types import SimpleNamespace

import pytest

from grammosaic.data.sources.connections import FoundationConnections
from grammosaic.errors import ConflictError, InvalidInputError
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
    files_dir = tmp_path / "code-runs" / "study" / run_id / "files"
    files_dir.parent.mkdir(parents=True)
    receipt, payload = export(service, MatchingInput(
        kind="matching", name="societies", language_source="grambank",
        society_collection_id=collection,
    ), files_dir)
    run = SimpleNamespace(research_id="study", id=run_id, title="Frozen decisions", resolved_files=[receipt])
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
        assert read["record_status"] == "present"
        assert read["original_records"]["match"] == row
    absent = read_bound_assignment(original, run, "societies", "missing-object")
    assert absent["record_status"] == "absent_from_input"
    assert absent["society_object_id"] == "missing-object"
    assert "original_records" not in absent
    overview = read_bound_assignment(original, run, "societies")
    assert "original_records" not in overview and "candidates" not in overview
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


def test_frozen_matching_summary_preserves_record_units_and_exact_examples(tmp_path):
    import hashlib

    from grammosaic.research.code import read_bound_assignment

    def object_row(id):
        return {"object_id": id, "name": id, "glottocode": None}

    data = [
        ("unique", "matched", "L1", "selected_unique_eligible", "exact_glottocode", 90),
        ("nearest", "matched", "L1", "selected_nearest", "language_to_dialect", 5),
        ("tie", "matched", "L2", "selected_random_tie", "exact_glottocode", 0),
        ("old", "matched", "L2", None, None, None),
        ("absent", "no_eligible_candidate", None, None, None, None),
        ("ambiguity", "coordinate_unresolved", None, None, None, None),
    ]
    payload = {
        "profile": {},
        "foundation": {"language-society": {"matching_rule": "qualification-first-nearest-language-v2"}},
        "societies": [object_row(row[0]) for row in data],
        "languages": [object_row(id) for id in ("L1", "L2", "L3")],
        "matches": [
            {
                "society_object_id": id, "state": state, "language_object_id": lang,
                "selected_candidate_id": id if reason else None, "qualification": qualification,
                "distance_km": distance,
            }
            for id, state, lang, reason, qualification, distance in data
        ],
        "candidates": [
            {"society_object_id": id, "language_object_id": lang, "candidate_id": id,
             "selected": True, "reason": reason}
            for id, _, lang, reason, _, _ in data if reason
        ] + [
            {"society_object_id": "ambiguity", "language_object_id": lang, "selected": False,
             "reason": "coordinate_unresolved"}
            for lang in ("L1", "L2")
        ],
    }

    path = tmp_path / "code-runs" / "study" / "run" / "files" / "match_frozen"
    path.parent.mkdir(parents=True)
    service = SimpleNamespace(config=SimpleNamespace(runtime_root=tmp_path))
    descriptor = SimpleNamespace(name=path.name, kind="matching")
    run = SimpleNamespace(research_id="study", id="run", title="Frozen", resolved_files=[descriptor])

    def save():
        body = json.dumps(payload).encode()
        path.write_bytes(body)
        descriptor.sha256 = hashlib.sha256(body).hexdigest()

    save()
    overview = read_bound_assignment(service, run, path.name)["summary"]
    assert overview["society_records"] == overview["assignment_records"] == 6
    assert overview["language_records"] == 3
    assert overview["candidate_pairs"] == 5
    assert overview["matched_society_records"] == 4
    assert overview["distinct_selected_language_objects"] == 2
    assert overview["language_objects_selected_by_multiple_societies"] == 2
    example = overview["shared_language_example"]
    assert len({society["object_id"] for society in example["example_societies"]}) == 2
    for society in example["example_societies"]:
        selected = read_bound_assignment(service, run, path.name, society["object_id"])
        assert selected["decision_example"]["selected_language"] == example["language"]
    assert overview["unmatched_language_records"] is None
    assert overview["assignment_states"]["counts"] == {
        "matched": 4, "no_eligible_candidate": 1, "coordinate_unresolved": 1,
    }
    assert overview["selected_qualifications"]["counts"] == {
        "exact_glottocode": 2, "language_to_dialect": 1,
    }
    assert overview["selected_qualifications"]["unknown_records"] == 1
    assert overview["distance_in_matched_selection"] == {"used": 2, "not_used": 1, "unknown": 1}
    reasons = overview["selected_candidate_reasons"]
    assert reasons["unknown_records"] == 1 and set(reasons["counts"].values()) == {1}
    detail = overview["candidate_detail"]
    assert detail["tool"] == "code.read"
    assert detail["arguments"] == {"run_id": run.id, "matching_file": path.name}
    assert detail["additional_argument"] == "society_object_id"
    for reason, society_id in reasons["example_ids"].items():
        selected = read_bound_assignment(service, run, path.name, society_id)
        assert "summary" not in selected
        assert selected["decision_example"]["selection_reason"] == reason
        example = overview["example_decisions"][society_id]
        for key in ("selection_reason", "distance_km", "qualification", "society"):
            assert example[key] == selected["decision_example"][key]
        assert example["language"] == selected["decision_example"]["selected_language"]
    states = overview["assignment_states"]["example_ids"]
    for state in ("no_eligible_candidate", "coordinate_unresolved"):
        selected = read_bound_assignment(
            service, run, path.name, states[state],
        )
        assert selected["decision_example"]["state"] == state
        assert len(selected["candidates"]) == (2 if state == "coordinate_unresolved" else 0)

    payload.pop("candidates")
    save()
    missing = read_bound_assignment(service, run, path.name)["summary"]
    assert missing["candidate_pairs"] is None
    assert missing["selected_candidate_reasons"]["unknown_records"] == 4
    assert missing["distance_in_matched_selection"] == {"used": 0, "not_used": 0, "unknown": 4}
    assert read_bound_assignment(service, run, path.name, "absent")["candidates"] is None


def test_assignment_reader_distinguishes_an_existing_output_from_an_unknown_input():
    from grammosaic.research.code import read_bound_assignment

    run = SimpleNamespace(
        id="trial", resolved_files=[], artifacts=[SimpleNamespace(name="comments.txt")]
    )
    expected_reader = r"code\.artifact\(run_id='trial', name='comments\.txt'\)"
    with pytest.raises(InvalidInputError, match=expected_reader):
        read_bound_assignment(None, run, "comments.txt")
    with pytest.raises(InvalidInputError, match="kind=matching"):
        read_bound_assignment(None, run, "unknown")
