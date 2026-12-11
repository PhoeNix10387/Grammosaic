"""Trace original pair use through the sealed no-fit artifacts and owned result bindings."""

import pytest

from grammosaic.modeling.methods import additive_service
from grammosaic.research.pairing_impacts import trace_impacts
from tests.fixtures.modeling.additive_saved import saved as saved  # noqa: F401
from tests.fixtures.relationships import owned as owned  # noqa: F401
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_changed_pair_traces_original_input_and_result(owned):
    o = owned
    service = o.service.research
    meta = additive_service.read_input(o.input_dir, expected_input_id=o.input_id)
    matching_id = meta["bindings"]["matching_id"]
    first, unchanged = [
        member for member in meta["sample_members"] if member["society_object_key"]
    ][:2]
    changes = [
        {
            "society_key": first["society_object_key"],
            "before_language_key": first["language_object_key"],
            "after_language_key": "new-endpoint",
            "basis": "scenario evidence",
        },
        {
            "society_key": unchanged["society_object_key"],
            "before_language_key": unchanged["language_object_key"],
            "after_language_key": unchanged["language_object_key"],
        },
        {
            "society_key": "not-in-original",
            "before_language_key": None,
            "after_language_key": first["language_object_key"],
        },
    ]
    input_manifest, result_manifest = [
        (directory / "manifest.json").read_bytes() for directory in (o.input_dir, o.run_dir)
    ]
    impact = trace_impacts(service, o.owner, o.research["id"], matching_id, changes)
    assert impact.changed_pair_count == 2
    assert impact.included_input_count == 1
    (original,) = impact.inputs
    assert original.input_id == o.input_id
    assert original.relationship_plan_id == o.plan["id"]
    assert original.status == "includes_changed_pair"
    pair, addition = original.pair_changes
    assert pair.model_dump() == {
        "society_key": first["society_object_key"],
        "before_language_key": first["language_object_key"],
        "after_language_key": "new-endpoint",
        "prior_use": "included",
        "after_status": "requires_new_preparation",
        "wide_record_ids": first["wide_record_ids"],
        "exclusion_reasons": [],
        "original_weight": first["weight"],
    }
    assert addition.prior_use == "no_pair_evidence"
    (result,) = original.results
    assert result.result_id == "saved-result"
    assert result.content_result_id == o.result_id
    assert result.status == "uses_original_input"
    assert input_manifest == (o.input_dir / "manifest.json").read_bytes()
    assert result_manifest == (o.run_dir / "manifest.json").read_bytes()

    outside = trace_impacts(service, o.owner, o.research["id"], "another-matching", changes)
    assert outside.different_matching_count == 1
    assert outside.inputs == []
    unchanged_only = trace_impacts(service, o.owner, o.research["id"], matching_id, changes[1:2])
    assert unchanged_only.inputs == []
    assert unchanged_only.changed_pair_count == 0

    from grammosaic.errors import NotFoundError

    with pytest.raises(NotFoundError):
        trace_impacts(service, "other-owner", o.research["id"], matching_id, changes)


def test_damaged_frozen_input_is_explicitly_unreadable(owned):
    o = owned
    meta = additive_service.read_input(o.input_dir, expected_input_id=o.input_id)
    first = meta["sample_members"][0]
    (o.input_dir / "contributions.json").write_text("[]")
    impact = trace_impacts(
        o.service.research,
        o.owner,
        o.research["id"],
        meta["bindings"]["matching_id"],
        [
            dict(
                society_key=first["society_object_key"],
                before_language_key=first["language_object_key"],
                after_language_key=None,
            )
        ],
    )
    (original,) = impact.inputs
    assert original.status == "unreadable_archive"
    assert original.pair_changes == original.results == []
    assert impact.included_input_count == 0


def test_code_mount_requires_exact_affected_member_and_verified_bytes(owned):
    import json
    from hashlib import sha256

    from grammosaic.app.storage import CodeRunRow
    from grammosaic.research.code import _root
    from grammosaic.research.pairing_impacts import trace_code_impacts

    o = owned
    service = o.service.research
    matching = {"matching_id": "fixed"}
    affected = {"language_key": "old", "society_key": "s1"}
    unaffected = {"language_key": "other", "society_key": "s2"}

    def install(session, run_id, ref, members, *, tamper=False, scenario_ref=None):
        provenance = dict(sample_ref=ref, matching=matching)
        if scenario_ref:
            provenance["scenario_ref"] = scenario_ref
            value = {"overview": provenance, "members": members}
            kind = "pairing_scenario"
        else:
            value = {**provenance, "members": members}
            kind = "common_sample"
        data = json.dumps(value).encode()
        file = _root(service, run_id) / "files" / "sample.json"
        file.parent.mkdir(parents=True)
        file.write_bytes(data + b"changed" if tamper else data)
        session.add(
            CodeRunRow(
                id=run_id,
                research_id=o.research["id"],
                operation_id=run_id,
                payload=dict(
                    status="succeeded",
                    resolved_files=[
                        dict(
                            name=file.name,
                            kind=kind,
                            sha256=sha256(data).hexdigest(),
                            provenance=provenance,
                        )
                    ],
                ),
            )
        )

    with service.database.session() as session:
        install(session, "uses-original", "sample", [affected, unaffected])
        install(session, "exact-only-unaffected", "sample/exact_glottocode", [unaffected])
        install(session, "different-reference", "another-sample", [affected])
        install(session, "tampered", "sample", [affected], tamper=True)
        install(session, "native-scenario-mount", "sample", [], scenario_ref="scenario")
        install(session, "different-scenario-mount", "sample", [], scenario_ref="different")
        session.commit()
    result = trace_code_impacts(
        service,
        o.owner,
        o.research["id"],
        "fixed",
        [dict(society_key="s1", before_language_key="old", after_language_key="new")],
        sample_ref="sample",
        scenario_ref="scenario",
    )
    assert result.run_count == 3
    by_run = {run.run_id: run.mounts[0] for run in result.runs}
    assert set(by_run) == {"uses-original", "tampered", "native-scenario-mount"}
    original = by_run["uses-original"]
    assert original.status == "changed_pairs_mounted"
    assert original.pair_changes[0].before_language_key == "old"
    assert original.pair_changes[0].after_language_key == "new"
    assert by_run["tampered"].status == "unreadable_archive"
    assert by_run["native-scenario-mount"].status == "scenario_mounted"
    assert by_run["native-scenario-mount"].pair_changes == []
