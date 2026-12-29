"""Exact attribution to code mounts, not co-occurrence on a shelf."""

from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients


def test_code_mount_requires_exact_affected_member_and_verified_bytes(action_lab):
    import json
    from hashlib import sha256

    from grammosaic.research.code import _root
    from grammosaic.research.pairing_impacts import trace_impacts
    from grammosaic.storage.workspace import CodeRunRow

    o = action_lab
    service = o.service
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
        file = _root(service, o.research["id"], run_id) / "files" / "sample.json"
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
    result = trace_impacts(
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
