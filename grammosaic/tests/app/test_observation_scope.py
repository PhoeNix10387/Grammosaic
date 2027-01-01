"""Original source notes and dates remain attached to their own observation."""

import pytest

from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.research.common_samples import CommonSampleRead, read_sample
from grammosaic.research.data_connections import read_connections
from grammosaic.research.pairing_review import PairingReview, read_pairing
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample


def test_source_entry_and_frozen_observation_use_one_edition(foundation_app, monkeypatch):
    from grammosaic.data.measurements.foundation import FoundationMeasurementSource

    service, owner, study, ref = saved_sample(foundation_app, ["grambank:GB121", "grambank:GB103"])
    sample = read_sample(
        service, owner, study, CommonSampleRead(
            sample_ref=ref, view="observations", object_key="grambank:stan1293",
            column_id="grambank:GB121",
        ),
    )["observation_evidence"]
    (original,) = sample["observations"]
    (book,) = sample["works"]
    assert book["title"] == "The Cambridge grammar of the English language"

    def duplicate_read(*args, **kwargs):
        raise AssertionError("The observation scan already supplied the exact source cells.")

    monkeypatch.setattr(FoundationMeasurementSource, "read_location", duplicate_read)
    exact = read_connections(service, dict(
        kind="object_features", object_ids=["grambank:stan1293"],
        measurement_ids=["grambank:GB121", "grambank:GB103"], limit=1,
    ))
    (item,) = exact["items"]
    (row,) = item["observations"]
    assert row["raw_record"]["source"] == original["source_citations"][0]
    assert row["source_works"] == original["source_works"] == [book["key"]]
    assert row["raw_record"]["_source_row"] == row["source_location"]["ordinal"]
    assert row["provenance_read"] == original["provenance_read"]
    action = row["provenance_read"]
    assert action["tool"] == "data.connections"
    pinned = action["arguments"]
    detail = read_connections(service, pinned)
    assert detail["observation"] == row["raw_record"]
    assert detail["works"] == [book]
    with pytest.raises(ConflictError):
        read_connections(service, dict(pinned, version="another-edition"))
    with pytest.raises(NotFoundError):
        read_connections(service, dict(pinned, ordinal=pinned["ordinal"] + 1))
    assert exact["works"] == [book]
    assert exact["next_offset"] == 1
    (hit,) = read_sample(
        service, owner, study,
        CommonSampleRead(
            sample_ref=ref, view="observations", column_id="grambank:GB103",
            object_key="grambank:bilu1245", note_terms=["answer stays Y"],
        ),
    )["observation_evidence"]["matches"]
    back = CommonSampleRead(**hit["original_read"]["arguments"])
    evidence = read_sample(service, owner, study, back)["observation_evidence"]
    (original,) = evidence["observations"]
    assert hit["raw_code"] == original["raw_code"] == "GB103-0"
    assert original["source_citations"] == ["g_Obata_Bilua[25]"]


def test_compiler_example_and_subcase_belong_to_the_selected_observation(foundation_app):
    _, service = foundation_app

    def detail(source, identity):
        return read_connections(
            service, dict(kind="observation", source=source, observation_id=identity)
        )

    tafi = detail("grambank", "GB020-tafi1243")
    assert tafi["code"]["code_id"] == "GB020-1"
    assert tafi["coders"][0]["name"] == "Suzanne van der Meer"
    assert tafi["source_citations"] == ["g_Bobuafor_Tafi[124]"]
    (grammar,) = tafi["works"]
    assert grammar["status"] == "bibliographic_record"
    assert grammar["catalogue_read"]["arguments"] == {
        "query": "A Grammar of Tafi", "include_study": True,
    }
    hix = detail("wals", "81A-hix")
    assert hix["examples"][0]["example_id"] == "igt-1033"
    assert set(hix["source_citations"]) == {"Derbyshire-1979[40]", "Derbyshire-1985[32, 74]"}
    assert {work["key"] for work in hix["works"]} == {"Derbyshire-1979", "Derbyshire-1985"}
    assert "source" not in hix["examples"][0]
    paiute = detail("dplace", "binford-3165")
    assert paiute["observation"]["year"] == "1860"
    assert paiute["observation"]["value_raw"] == "9.6"
    assert "Kaibab Southern Paiute" in paiute["observation"]["sub_case"]
    assert "10.1" in paiute["observation"]["comment"]
    assert not paiute.get("code")


def test_only_the_selected_observations_supply_citations(foundation_app):
    _, service = foundation_app

    def read(identity, *ids, **page):
        return read_connections(service, dict(
            kind="object_features", object_ids=[identity],
            **({"measurement_ids": list(ids)} if ids else {}), **page,
        ))

    brief = read("wals:eng", limit=1)
    assert "works" not in brief
    english = read("wals:eng", "wals:81A", "wals:1A", limit=1)
    assert english["works"] == []
    assert english["items"][0]["observations"][0]["source_works"] == []
    next_page = read("wals:eng", "wals:81A", "wals:1A", offset=1, limit=1)
    assert [item["key"] for item in next_page["works"]] == ["Gimson-1970"]
    bilua = read("grambank:bilu1245", "grambank:GB103")
    (work,) = bilua["works"]
    assert work["key"] == "g_Obata_Bilua"
    assert work["status"] == "bibliographic_record"
    row = bilua["items"][0]["observations"][0]
    assert row["raw_code"] == "GB103-0"
    assert "answer stays Y" in row["raw_record"]["comment"]
    assert row["raw_record"]["source"] == "g_Obata_Bilua[25]"
    society = read("dplace:dplace-dataset-ea:Ea1", "dplace:EA001")
    sources = {work["key"]: work for work in society["works"]}
    assert sources["wilber1964"]["title"] == "Pakistan"
    assert "title" not in sources["bordiend"]
    assert society["items"][0]["observations"][0]["raw_record"]["year"] == "1950"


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


def test_note_hits_point_to_the_exact_record_rather_than_the_first_for_its_object(monkeypatch):
    from types import SimpleNamespace

    from grammosaic.research import observation_scope as scope

    rows = [
        dict(
            object_key="object",
            source={"source": "test", "version": "1"},
            observation_id=str(i),
            raw_code="5",
            value="group A",
            source_notes={"comment": text, "source_comment": "reference"},
        )
        for i, text in enumerate(["one", "", "two", "two"])
    ]
    sample = {
        "sample_ref": "frozen",
        "columns": {"col": {"measurement_id": "measurement"}},
        "formation": {"stages": [{"stage": "source_records", "column_id": "col", "count": 4}]},
    }
    monkeypatch.setattr(scope, "formation_rows", lambda *args: iter(rows))
    monkeypatch.setattr(scope, "_formation_rows", lambda *args: rows)
    service = SimpleNamespace(exploration_assets=lambda: SimpleNamespace(root=None))
    query = CommonSampleRead(
        sample_ref="frozen", view="observations", note_terms=["two"], offset=1, limit=1
    )
    page = scope.original_scope(service, "study", sample, query)
    assert (page["records_scanned"], page["records_with_notes"], page["total"]) == (4, 4, 2)
    assert page["records_by_note_field"] == {"comment": 3, "source_comment": 4}
    (hit,) = page["matches"]
    read = CommonSampleRead(**hit["original_read"]["arguments"])
    (record,) = scope.original_scope(service, "study", sample, read)["observations"]
    assert record["observation_id"] == hit["observation_id"] == "3"
    assert record["raw_code"] == hit["raw_code"] == "5"
    assert record["value"] == hit["value"] == "group A"


def test_bibliographic_keys_are_resolved_once_per_edition(foundation_app):
    from grammosaic.research.source_review import cited_bibliography

    _, service = foundation_app
    root = service.exploration_assets().root
    first = dict(source="grambank", version="uninstalled")
    other = dict(source="wals", version="uninstalled")
    keys = ["g_Obata_Bilua"]
    works = cited_bibliography(root, [(first, keys), (first, keys), (other, keys)])
    assert [work["source"] for work in works] == ["grambank", "wals"]
    assert all(work["status"] == "bibliography_unavailable" for work in works)
    assert all("title" not in work for work in works)


def test_cell_observations_separate_conflicts_silence_unknowns_and_missing_sources(foundation_app):
    import pytest

    from grammosaic.errors import InvalidInputError

    axes = ["grambank:GB103", "grambank:GB104"]
    service, owner, study, ref = saved_sample(foundation_app, axes)

    def read(**kwargs):
        query = CommonSampleRead(sample_ref=ref, view="observations", **kwargs)
        return read_sample(service, owner, study, query)["observation_evidence"]

    cell = dict(column_ids=axes, cell=["GB103-0", "GB104-1"])
    data = read(**cell, limit=200)
    assert (data["members"], data["members_with_comment"], data["total"]) == (63, 30, 126)
    assert data["records_by_note_field"] == {"source_comment": 126, "comment": 38}
    assert data["records_with_incomplete_sources"] == 2
    assert (data["work_keys"], data["shared_work_keys"]) == (77, 63)
    assert sum(w["observations_in_selection"] == 2 for w in data["works"]) == 63
    assert all(w["status"] == "bibliographic_record" for w in data["works"])
    records = {r["observation_id"]: r for r in data["observations"]}
    bilua = records["GB103-bilu1245"]
    assert bilua["raw_code"] == "GB103-0" and "Y stays" in bilua["source_notes"]["comment"]
    assert "HG193:? -> GB103:?" in records["GB103-yala1262"]["source_notes"]["comment"]
    assert sum(
        "not mentioned" in r["source_notes"].get("comment", "").lower()
        for oid, r in records.items() if oid.startswith("GB103-")
    ) == 5
    assert not records["GB103-kera1248"].get("source_works")
    assert records["GB103-zoog1238"]["family_root"] != records["GB103-kosr1238"]["family_root"]
    page = read(**cell, offset=1, limit=2)
    assert page["observations"] == data["observations"][1:3]
    assert (page["members_with_comment"], page["next_offset"]) == (30, 3)
    selection = ["GB103-yala1262", "GB103-alse1251"]
    early = read(column_id=axes[0], observation_ids=selection)
    assert [r["observation_id"] for r in early["observations"]] == selection
    assert early["observations"][1]["status"] == "unknown"
    assert early["records_scanned"] > early["total"] == 2
    with pytest.raises(InvalidInputError, match="do not belong"):
        read(column_id=axes[0], observation_ids=selection + ["GB104-yala1262"])
    for args in [
        dict(column_id=axes[0], observation_ids=selection * 2),
        dict(observation_ids=selection),
        dict(**cell, note_terms=[]),
        dict(**cell, column_id=axes[0], observation_ids=selection),
    ]:
        with pytest.raises(ValueError):
            read(**args)


def test_repeated_contributions_preserve_identity_and_ambiguous_rows_are_rejected(monkeypatch):
    from types import SimpleNamespace

    import pytest

    from grammosaic.errors import InvalidInputError
    from grammosaic.research import observation_scope as scope

    service = SimpleNamespace(exploration_assets=lambda: SimpleNamespace(root=None))
    sample = dict(
        sample_ref="frozen", columns={k: {"measurement_id": k} for k in "xy"},
        sample_reading={"axes": ["x", "y"]}, formation={"stages": []},
    )
    query = CommonSampleRead(sample_ref="frozen", view="observations", cell=["0", "1"])
    member = dict(
        object_keys={"x": "a", "y": "b"}, observation_ids={"x": "1", "y": "2"},
        source_positions={"x": 0, "y": 3},
    )
    a = dict(object_key="a", observation_id="1", source_notes={"comment": "one"})
    b = dict(object_key="b", observation_id="2", source_notes={"source_comment": "only"})
    rows = {("x", 0): a, ("y", 3): b}
    monkeypatch.setattr(scope, "member_source_positions", lambda *args: rows)
    args = (service, "owner", "study", sample, query)
    page = scope.cell_observations(*args, [member, member])
    assert page["members_with_comment"] == 2 and page["records_by_note_field"]["comment"] == 1
    assert page["total"] == 2
    assert scope.cell_observations(*args, [])["total"] == 0
    with pytest.raises(InvalidInputError, match="unique"):
        scope.cell_observations(*args, [dict(member, source_positions={"x": 0})])
    with pytest.raises(InvalidInputError, match="match"):
        scope.cell_observations(*args, [dict(member, object_keys={"x": "b", "y": "b"})])
    monkeypatch.setattr(scope, "formation_rows", lambda *args: [a, a])
    by_id = CommonSampleRead(
        sample_ref="frozen", view="observations", column_id="x", observation_ids=["1"]
    )
    with pytest.raises(InvalidInputError, match="Ambiguous"):
        scope.original_scope(service, "study", sample, by_id)
