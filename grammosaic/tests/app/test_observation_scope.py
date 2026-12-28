"""Original source notes and dates remain attached to their own observation."""

from grammosaic.research.common_samples import CommonSampleRead, read_sample
from grammosaic.research.pairing_review import PairingReview, read_pairing
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample


def test_original_assignments_and_variety_sources_on_actual_records(foundation_app):
    service, owner, study, ref = saved_sample(foundation_app, ["grambank:GB415", "dplace:EA031"])
    for key, year in (("Cf1", 1920), ("Cf3", 1930)):
        pair = read_pairing(
            service,
            owner,
            study,
            PairingReview(
                view="evidence", sample_ref=ref, society_key="dplace:dplace-dataset-ea:" + key
            ),
        )
        assert "dialect" in pair["society_record"]["glottocode_comment"]
        assert pair["society"]["time"]["value"] == year
        scope = pair["measurement_evidence"]
        records = {r["measurement_id"]: r for r in scope["observations"]}
        society, language = records["dplace:EA031"], records["grambank:GB415"]
        assert society["observation_time"]["year"] == year
        if key == "Cf1":
            assert society["source_notes"]["sub_case"] == "Small City in Connecticut"
        assert language["source_citations"] == ["g_HuddlestonPullum_English[426, 1465]"]
        assert "observation_time" not in language
        grammar = next(w for w in scope["works"] if w["source"] == "grambank")
        assert grammar["publication_year"] == "2002"
        assert grammar["catalogue_read"] == {
            "tool": "literature.catalogue",
            "arguments": {"query": grammar.get("doi") or grammar["title"], "include_study": True},
        }
        back = read_sample(
            service, owner, study, CommonSampleRead(**scope["candidate_read"]["arguments"])
        )
        assert back["formation_rows"][0]["society_key"] == pair["sample_member"]["society_key"]
    from research_methods.contributions import ScopedObservation, scoped_components

    records = []
    actual = []
    for obj in ["irul1244", "mele1247", "nort2701", "unrecorded"]:
        evidence = read_sample(
            service,
            owner,
            study,
            CommonSampleRead(sample_ref=ref, view="observations", object_key="grambank:" + obj),
        )["observation_evidence"]
        if obj == "unrecorded":
            assert evidence["total"] == 0 and not evidence["works"]
            continue
        (observation,) = evidence["observations"]
        (ref_work,) = evidence["works"]
        assert ref_work["key"] == observation["source_works"][0]
        records.append(
            ScopedObservation(
                (ref, observation["observation_id"]), "Irula", obj, (ref_work["key"],)
            )
        )
        actual.append((observation["value"], observation["source_citations"][0]))
    audit = scoped_components(records, [int(code == "GB415-1") for code, _ in actual])
    assert audit["status"] == "comparability_unresolved"
    assert audit["shared_work_rows"] == {"st_Zvelebil_Irula": [1, 2]}
    assert actual == [
        ("GB415-1", "g_Lal_Urali[212]"),
        ("GB415-0", "st_Zvelebil_Irula[19-20]"),
        ("GB415-0", "st_Zvelebil_Irula[19-20]"),
    ]


def test_object_lookup_never_loses_repeated_observations_across_pages(monkeypatch):
    from grammosaic.research import observation_scope as evidence

    keys = ["a"] * 114 + ["b"] * 301 + ["c"] * 98
    sample = dict(
        sample_ref="ref",
        columns={"x": {}},
        formation={"stages": [dict(stage="source_records", column_id="x", count=len(keys))]},
    )

    def page(service, study, query, formation):
        return [
            {"object_key": k, "index": idx}
            for idx, k in enumerate(keys)
            if query.offset <= idx < query.offset + query.limit
        ]

    monkeypatch.setattr(evidence, "_formation_rows", page)
    for k in ("a", "b", "c", "d", ""):
        assert [r["index"] for r in evidence.records_for_object(None, None, sample, "x", k)] == [
            idx for idx, key in enumerate(keys) if key == k
        ]
