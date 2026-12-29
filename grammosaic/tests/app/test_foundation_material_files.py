"""Code files retain complete foundation observations and native raw tables."""

import json
from collections import Counter
from uuid import uuid4

import pytest

from grammosaic.data.sources.domain_files import read_source_table
from grammosaic.errors import InvalidInputError
from grammosaic.research.code_inputs import MaterialsInput, ObservationsInput, resolve_files
from grammosaic.storage.workspace import ResearchRecord
from tests.fixtures.foundation import foundation_app as foundation_app


def test_material_observation_context_files_without_preparations(foundation_app, tmp_path):
    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research = created.json()["id"]
    ref = {key: service.evidence.cards["grambank:GB059"][key] for key in ("id", "sha256")}
    added = client.post(f"/api/researches/{research}/bag", json={"variables": [ref]})
    added.raise_for_status()
    material = added.json()["materials"][0]
    path = f"/api/researches/{research}/materials/{material['id']}/interpretation"
    saved = client.get(path).json()
    statement = "Expert correction retained by exported input."
    corrected = client.put(
        path,
        json={
            "measurement": saved["measurement_ref"],
            "expected_interpretations": saved["interpretation_refs"],
            "statement": statement,
            "basis": "Original source checked.",
            "category_rules": [],
        },
    )
    corrected.raise_for_status()
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research).owner_id
    requests = [
        MaterialsInput(name=kind, kind=kind, material_ids=[material["id"]])
        for kind in ("materials", "context", "sample")
    ]
    requests.append(
        ObservationsInput(
            name="observations", kind="observations", measurement_ids=["grambank:GB059"]
        )
    )
    resolved = resolve_files(service, owner, research, requests, tmp_path / "files")
    payloads = {
        item.name: json.loads((tmp_path / "files" / item.name).read_text()) for item in resolved
    }
    original = payloads["materials"]
    assert original["variables"][0]["adopted_interpretations"][-1]["statement"] == statement
    assert len(original["observations"]) > 1000
    unknown = next(r for r in original["observations"] if r["status"] == "unknown")
    assert unknown["raw_value"] == unknown["raw_record"]["value_raw"] == "?"
    assert unknown["physical_state"] == "null"
    assert unknown["value"] is None
    absent = next(r for r in original["observations"] if r["status"] == "no_observation")
    assert absent["raw_value"] is None and absent["raw_record"] is None
    assert payloads["observations"]["variables"][0]["adopted_interpretations"] == []
    assert [item.provenance["reading"] for item in resolved] == [
        "adopted_materials",
        "adopted_materials",
        "adopted_materials",
        "public_source",
    ]
    assert "source_works" not in absent
    assert any(row.get("source_works") for row in original["observations"])
    for field in ("object_id", "object_key", "raw_value", "raw_record", "raw_code", "source_works"):
        assert [row.get(field) for row in original["observations"]] == [
            row.get(field) for row in payloads["observations"]["observations"]
        ]
    assert {row["object_key"] for row in original["observations"]} == {
        row["object_id"] for row in payloads["context"]["objects"]
    }
    for file in (resolved[0], resolved[-1]):
        sources = file.layout["column_sources"]
        assert "page locators" in sources["observations.source_works"]
        assert "AUTOTYP" in sources["observations.society_area"]
        assert "language record's coordinates" in sources["observations.society_area"]
        assert "Glottolog" in sources["observations.family_root"]
    assert all(row["object_id"] for row in original["observations"])
    assert payloads["sample"]["counts"]["candidate_units"] > 1000


def test_area_names_the_geographic_endpoint_in_mixed_observation_file(foundation_app, tmp_path):
    client, service = foundation_app
    from tests.fixtures.foundation import setup_study

    research, _, owner, _ = setup_study(client, service, ["wals:49A"])
    request = ObservationsInput(
        name="both", kind="observations", measurement_ids=["wals:49A", "dplace:EA066"]
    )
    [file] = resolve_files(service, owner, research, [request], tmp_path / "mixed")
    meaning = file.layout["column_sources"]["observations.society_area"]
    assert all(term in meaning for term in ("AUTOTYP", "language record", "society record"))
    observations = json.loads((tmp_path / "mixed" / "both").read_text())["observations"]
    for source in ("dplace", "wals"):
        row = next(
            r for r in observations
            if r["source"] == source and (r.get("raw_record") or {}).get("source")
        )
        assert row["source_works"] == sorted(
            {s.split("[", 1)[0].strip() for s in row["raw_record"]["source"].split(";")}
        )
    assert {row["unit"] for row in observations} == {
        "original_language_record",
        "original_society_record",
    }


def test_work_keys_preserve_raw_pages_and_skip_unrelated_uploads():
    from research_data.observation_context import work_keys as published_work_keys

    text = "a[pp. 12–15]; b; a[93]; c[47[?]]"
    raw = {"source": text}
    for source in ("grambank", "wals", "dplace"):
        assert published_work_keys(source, raw) == ["a", "b", "c"]
        assert published_work_keys(source, {"source": ""}) == []
        assert published_work_keys(source, None) is None
    assert published_work_keys("uploaded", raw) is None
    assert raw["source"] == text


@pytest.mark.parametrize("source", ["grambank", "wals", "dplace", "autotyp", "glottolog", "edge"])
def test_native_raw_source_tables(foundation_app, source):
    _, service = foundation_app
    foundation = service.evidence.foundation
    directory = read_source_table(foundation, source)
    info = directory["tables"][0]
    with foundation.open(source) as reader:
        first = next(reader.table(info["table"], raw=True))
    key = info["record_id_column"]
    selected = read_source_table(
        foundation, source, table=info["table"], columns=list(first), record_ids=[str(first[key])]
    )
    assert selected["rows"][0]["values"] == first
    assert selected["rows"][0]["ordinal"] == first["_source_row"]
    assert selected["metadata"] == directory["metadata"]
    with pytest.raises(KeyError):
        read_source_table(foundation, source, table=info["table"], record_ids=["absent-record"])


def test_foundation_code_measurement_save_and_exploration(foundation_app):
    """A synthetic completed run exercises registration without starting a sandbox."""
    import hashlib

    from grammosaic.platform.time import utc_now_iso
    from grammosaic.research import code, code_measurements
    from grammosaic.storage.workspace import CodeRunRow

    client, service = foundation_app
    created = client.post("/api/researches", json={"operation_id": str(uuid4())})
    created.raise_for_status()
    research = created.json()["id"]
    ref = {key: service.evidence.cards["grambank:GB059"][key] for key in ("id", "sha256")}
    added = client.post(f"/api/researches/{research}/bag", json={"variables": [ref]})
    added.raise_for_status()
    material = added.json()["materials"][0]
    with service.database.session() as session:
        owner = session.get(ResearchRecord, research).owner_id
    run_id = uuid4().hex
    root = code._root(service, research, run_id)
    root.mkdir(parents=True)
    request = MaterialsInput(name="source.json", kind="materials", material_ids=[material["id"]])
    files = resolve_files(service, owner, research, [request], root / "files")
    population = json.loads((root / "files/source.json").read_text())
    originals = {row["object_key"]: row for row in population["observations"]}
    assert all(key.startswith("grambank:") for key in originals)
    values = [{"object_key": key, "value": float(index)} for index, key in enumerate(originals)]
    declaration = {
        "inputs": [{"file": "source.json", "variable_ids": ["grambank:GB059"]}],
        "anchor": {"file": "source.json", "variable_id": "grambank:GB059"},
        "name": "Foundation synthetic score",
        "description": "Synthetic saved code output",
        "declared_type": "continuous",
        "unit": "synthetic units",
        "values": values,
    }
    data = json.dumps(declaration).encode()
    outputs = root / "work/outputs"
    outputs.mkdir(parents=True)
    name = "score.measurement.json"
    (outputs / name).write_bytes(data)
    artifact = code.CodeArtifact(
        name=name,
        media_type="application/json",
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        url="/synthetic",
    )
    run = code.CodeRun(
        id=run_id,
        research_id=research,
        operation_id=run_id,
        title="Synthetic foundation calculation",
        language="python",
        code="pass",
        status="succeeded",
        created_at=utc_now_iso(),
        files=[request],
        resolved_files=files,
        artifacts=[artifact],
    )
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=run_id,
                research_id=research,
                operation_id=run_id,
                payload=run.model_dump(mode="json"),
            )
        )
        session.commit()
    preview = code_measurements.list_measurements(service, owner, research, run_id)
    assert preview[0].error is None
    state = code_measurements.save(service, owner, research, run_id, name)
    derived = next(item for item in state["materials"] if item["name"] == declaration["name"])
    assert derived["measurement"]["id"].startswith("derived:")
    assert derived["id"] in state["bag"]
    adopted = client.get(f"/api/researches/{research}/materials/{derived['id']}/interpretation")
    adopted.raise_for_status()
    assert adopted.json()["adopted"] is True
    assert adopted.json()["measurement"]["id"] == derived["measurement"]["id"]
    product = client.get(f"/api/researches/{research}/transforms/{derived['measurement']['id']}")
    product.raise_for_status()
    assert (
        product.json()["input_interpretations"]["grambank:GB059"]
        == (population["variables"][0]["adopted_interpretations"])
    )
    assert product.json()["definition"] == adopted.json()["measurement"]
    reread = client.post(
        f"/api/researches/{research}/exploration/read",
        json={"variables": [derived["id"]], "limit": 1000},
    )
    reread.raise_for_status()
    result = reread.json()
    assert result["total"] == len(originals)
    expected = {row["object_key"]: row["value"] for row in values}
    assert all(row["value"] == expected[row["object_key"]] for row in result["observations"])
    assert all(
        row["object_id"] == originals[row["object_key"]]["object_id"]
        for row in result["observations"]
    )


def test_raw_catalog_exposes_native_fields_and_locations_before_code(foundation_app):
    from grammosaic.data.sources.domain_files import source_schema

    _, service = foundation_app
    data = service.exploration_assets()
    listing = source_schema(data, "grambank")
    observation = next(t for t in listing["tables"] if t["table"] == "observations")
    assert {"comment", "source", "variable_id", "_source_row"} <= set(observation["columns"])
    assert listing["export"]["rows"] == "rows[].values" and "field_definitions" not in observation
    detail, = source_schema(data, "grambank", "observations")["tables"]
    assert detail["record_id_column"] == "observation_id"
    assert detail["field_definitions"]["value_raw"]["null"] == ["?"]
    assert detail["field_definitions"]["comment"]["name"] == "Comment"
    with pytest.raises(InvalidInputError, match="Unknown table") as invalid:
        source_schema(data, "grambank", "not-a-table")
    message = str(invalid.value)
    assert "not-a-table" in message and "grambank" in message
    assert all(t["table"] in message for t in listing["tables"])


def test_language_row_meaning_reaches_the_assistant_before_code_and_survives_projection(
    foundation_app, tmp_path
):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.code_inputs import SourceTableInput

    client, service = foundation_app
    rid = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    tools = ResearchTools(service, service.config)
    ctx = tools.begin(client.get("/api/auth/me").json()["id"], rid)

    def read(tool, arguments):
        receipt = tools.call(ctx, tool, arguments)
        assert receipt.status == "ok"
        return compact(receipt.model_dump(mode="json"))["data"]

    try:
        query = {"ids": ["wals:81A", "grambank:GB103"], "for_table": True}
        directory = {
            src["source"]: table
            for src in read("variables.read", query)["source_tables"]
            for table in src["tables"] if table["table"] == "languages"
        }
        for source, field, columns in (
            ("wals", "record_kind", ["language_id", "parent_id"]),
            ("grambank", "population", ["language_id"]),
        ):
            target = {"source": source, "table": "languages"}
            detail, = read("data.source_schema", target)["value"]["tables"]
            meaning = directory[source][field]
            assert detail[field] == meaning
            request = SourceTableInput(name="names", kind="source_table", columns=columns, **target)
            folder = tmp_path / source
            item, = resolve_files(service, "unused", rid, [request], folder)
            data = json.loads((folder / item.name).read_text())
            assert item.provenance[field] == data[field]
            assert all(list(r["values"]) == columns for r in data["rows"])
            if source == "wals":
                assert "parent_id" in meaning
                counts = Counter(r["record_kind"] for r in data["rows"])
                assert data[field] == {**meaning, "counts": counts}
                assert any(
                    r["record_kind"] == "language" and r["values"]["parent_id"]
                    for r in data["rows"]
                )
            else:
                assert data[field] == meaning and "language_level_id" in meaning
    finally:
        tools.close()


def test_raw_field_filter_applies_before_projection_and_preserves_original_rows(
    foundation_app, tmp_path
):
    from grammosaic.research.code_inputs import SourceTableInput

    _, service = foundation_app
    selection = SourceTableInput(
        name="source", kind="source_table", source="grambank", table="observations",
        columns=["language_id", "comment", "source"],
        filters=[
            {"column": "variable_id", "values": ["GB031", "GB028"]},
            {"column": "language_id", "values": ["udih1248"]},
        ],
    )
    [mounted] = resolve_files(service, "unused", "unused", [selection], tmp_path / "files")
    data = json.loads((tmp_path / "files" / "source").read_text())
    rows = {r["source_id"]: r for r in data["rows"]}
    assert rows.keys() == {"GB031-udih1248", "GB028-udih1248"}
    assert "min-zuŋe" in rows["GB031-udih1248"]["values"]["comment"]
    assert rows["GB031-udih1248"]["ordinal"] > 2
    assert "variable_id" not in rows["GB031-udih1248"]["values"]
    assert mounted.provenance["filters"] == [f.model_dump() for f in selection.filters]
    assert mounted.format == "json" and mounted.rows == 2
    with pytest.raises(KeyError, match="Available:.*value_raw"):
        read_source_table(
            service.exploration_assets(), "grambank", table="observations", columns=["value"]
        )


def test_ambiguous_source_categories_remain_visible_but_do_not_establish_absence(foundation_app):
    from grammosaic.data.exploration.foundation_reading import read_population
    from grammosaic.data.exploration.types import ExplorationQuery

    _, service = foundation_app
    query = ExplorationQuery(variables=["dplace:WNAI434", "dplace:SCCS1132", "dplace:EA042"])
    population, _ = read_population(service.evidence.foundation, query)
    for code in ("WNAI434-NA", "SCCS1132-0"):
        rows = [r for r in population.observations if r.raw_code == code]
        assert rows and all(r.raw_value and r.observation_id for r in rows)
        assert all(r.status == "mixed" and not r.unit_usable and r.value is None for r in rows)
    partial = [r for r in population.observations if r.raw_code == "EA042-9"]
    assert partial and all(r.unit_usable and r.value == "EA042-9" for r in partial)


def test_joint_coverage_identifies_repeated_observations_as_objects(foundation_app):
    from grammosaic.research.data_connections import read_connections

    _, service = foundation_app
    summary = read_connections(service, {"kind": "coverage", "measurement_ids": [
        "grambank:GB035", "dplace:B013"]})["summary"]
    language, society = summary["columns"]
    assert society["multiple_observation_objects"] >= 3
    assert language["multiple_observation_objects"] == 0
    assert summary["matched_sample"]["societies"] == 143
    assert summary["matched_sample"]["languages"] == 110


def test_native_source_filter_accepts_an_explicit_absence():
    from grammosaic.research.code_inputs import SourceTableInput

    fields = {
        "name": "languages", "kind": "source_table", "source": "grambank", "table": "languages"
    }
    assert SourceTableInput(**fields, filters=None) == SourceTableInput(**fields)

def lookup_tables(foundation_app, ids, codes):
    from grammosaic.assistant.tools.handlers.variables import VariablesTools
    from grammosaic.assistant.workflows.contracts import VariableRead

    reader = VariablesTools()
    _, reader.service = foundation_app
    reader.evidence = reader.service.evidence
    query = VariableRead(
        ids=ids,
        lookup_objects=[{"field": "iso639_3", "value": code} for code in codes],
        for_table=True,
    )
    return {v["source"]: v for v in reader.read_variables(None, query)["source_tables"]}


def test_table_lookup_resolves_source_objects_before_reading_values(foundation_app):
    sources = lookup_tables(
        foundation_app, ["grambank:GB020", "grambank:GB021", "wals:49A"], ["jpn", "cym", "epo"]
    )
    assert list(sources) == ["grambank", "wals"]
    japanese, welsh, absent = sources["grambank"]["object_lookup"]["objects"]
    assert japanese["candidates"][0]["source_id"] == "nucl1643"
    assert japanese["candidates"][0]["iso639_3_candidates"]["glottolog"] == ["jpn"]
    assert welsh["candidate_count"] == 1 and absent["candidate_count"] == 0
    assert sources["wals"]["object_lookup"]["objects"][1]["candidate_count"] > 1
    assert any(t["table"] == "observations" for t in sources["grambank"]["tables"])


def test_named_objects_link_to_source_specific_records_without_a_script(foundation_app):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.tools.native_bindings import direct_readers
    from grammosaic.assistant.workflows.tool_feedback import compact

    client, service = foundation_app
    rid = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    tools = ResearchTools(service, service.config)
    ctx = tools.begin(client.get("/api/auth/me").json()["id"], rid)
    receipt = tools.call(ctx, "variables.read", {
        "ids": ["grambank:GB132", "wals:81A"],
        "lookup_objects": [{"field": "iso639_3", "value": iso} for iso in ("cmn", "zzz")],
    })
    view = compact(receipt.model_dump(mode="json"))
    assert direct_readers({"data.connections", "code.execute"}, view) == ["data.connections"]
    assert not direct_readers({"code.execute"}, view)
    sources = {row["source"]: row for row in view["data"]["source_tables"]}
    for source, key, measurement, raw in [
        ("grambank", "mand1415", "GB132", "GB132-1"), ("wals", "mnd", "81A", "81A-2"),
    ]:
        assert "tables" not in sources[source]
        selected, absent = sources[source]["object_lookup"]["objects"]
        assert not absent["candidates"]
        if source == "wals":
            assert selected["candidate_count"] > 1
        for candidate in selected["candidates"]:
            assert candidate["read"]["arguments"]["object_ids"] == [candidate["object_id"]]
        read = next(c["read"] for c in selected["candidates"] if c["source_id"] == key)
        assert read["arguments"]["measurement_ids"] == [f"{source}:{measurement}"]
        records = tools.call(ctx, read["tool"], read["arguments"])
        assert records.status == "ok"
        feature, = records.data["value"]["items"]
        observed, = feature["observations"]
        assert feature["object_id"] == f"{source}:{key}"
        assert observed["raw_code"] == observed["raw_record"]["code_id"] == raw


def test_table_lookup_finds_source_iso_even_without_glottocode(foundation_app):
    sources = lookup_tables(foundation_app, ["wals:49A"], ["sqi"])
    [lookup] = sources["wals"]["object_lookup"]["objects"]
    native = next(item for item in lookup["candidates"] if item["source_id"] == "alb")
    assert not native["glottocode"]
    assert native["iso639_3_candidates"] == {"wals": ["sqi"]}


def test_society_lookup_preserves_the_collection_of_each_iso_candidate(foundation_app):
    sources = lookup_tables(foundation_app, ["dplace:EA033"], ["eng", "fin"])
    english, finnish = sources["dplace"]["object_lookup"]["objects"]
    candidates = {r["source_id"]: r["collection_id"] for r in english["candidates"]}
    assert candidates["Cf1"] == candidates["Cf3"] == "dplace-dataset-ea"
    assert candidates["CCMCstan1293"] == "dplace-dataset-ccmc"
    assert {r["collection_id"] for r in finnish["candidates"]} == {"dplace-dataset-ccmc"}


def test_lookup_collection_reference_mounts_original_rows_for_each_source(foundation_app):
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.evidence_readings import resolve

    client, service = foundation_app
    rid = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    tools = ResearchTools(service, service.config)
    ctx = tools.begin(client.get("/api/auth/me").json()["id"], rid)
    result = tools.call(ctx, "variables.read", {
        "ids": ["grambank:GB020", "wals:49A"],
        "lookup_objects": [{"field": "iso639_3", "value": iso} for iso in ("cym", "epo")],
    })
    assert result.status == "ok"
    original = ctx.results[result.result_ref]
    handles = EvidenceHandles()
    handles.register(original)
    first = handles.encode(compact(original))["data"]["source_tables"]
    reread = tools.call(ctx, "evidence.result", {"result_ref": result.result_ref})
    reread_view = handles.encode(compact(ctx.results[reread.result_ref]))
    directory = reread_view["data"]["value"]["data"]["source_tables"]
    for index, table in enumerate(first):
        lookup = table["object_lookup"]
        ref = handles.decode(lookup["objects_ref"])
        assert directory[index]["object_lookup"]["objects_ref"] == lookup["objects_ref"]
        saved = original["data"]["source_tables"][index]["object_lookup"]
        assert "objects_ref" not in saved
        assert resolve(ctx.results, ref) == saved["objects"] == lookup["objects"]
        assert ref.startswith(result.result_ref + "#/")
