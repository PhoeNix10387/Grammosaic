import hashlib
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from research_methods.holdouts import Holdout

from grammosaic.errors import InvalidInputError
from grammosaic.research import code, code_results
from grammosaic.research.auxiliary_views import compare_frame, write_auxiliary_comparison
from grammosaic.research.code_inputs import CommonSampleInput, PredictionFrameInput, resolve_files
from grammosaic.research.completion_views import society_frame
from grammosaic.research.imputation import imputation
from grammosaic.research.prediction_codes import check_event, source_description
from grammosaic.research.prediction_frames import _source_entry
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample, setup_study


def test_source_categories_distinguish_unseen_numeric_and_text_events():
    categories = [{"code": 1, "description": "number"}, {"code": "1", "description": "text"}]
    assert source_description("1", categories) == "text"
    assert source_description(1, categories) == "number"
    assert source_description(True, categories) is None
    column = {"source_categories": categories, "categories": {"1": "one"}}
    check_event("1", column, [], [1])
    with pytest.raises(ValueError, match="original scalar type"):
        check_event(1.0, column, [], [1])


def test_restricted_target_keeps_missing_and_outside_selection_distinct(foundation_app, tmp_path):
    client, service = foundation_app
    names = ["dplace:EA011", "dplace:EA005"]
    study, root, owner, materials = setup_study(client, service, names)
    ids = [materials[name]["id"] for name in names]
    selected = ["EA011-1", "EA011-3"]
    changed = client.post(
        root + "/materials/categories",
        json=dict(operation_id=str(uuid4()), material_id=ids[0], included_codes=selected),
    )
    assert changed.status_code == 200
    sample = client.post(root + "/exploration/read", json=dict(variables=ids, limit=1))
    args = dict(
        sample_ref=sample.json()["descriptive"]["sample_ref"],
        target_column=names[0],
        predictor_columns=names[1:],
    )
    requests = [
        PredictionFrameInput(kind="prediction_frame", name=k + ".json", population=k, **args)
        for k in ("eligible", "joint")
    ]
    spec = Holdout(name="area", blocks=["area"], folds=3)
    files = tmp_path / "files"
    for path in resolve_files(service, owner, study, requests, files):
        record = json.loads((files / path.name).read_text())
        assert set(r["target"] for r in record["rows"]) == set(selected)
        assert "EA011-NA" in record["audit"]["summary"]["source_missing_markers"]
        for event, reason in [("EA011-NA", "missing markers"), ("EA011-2", "selected categories")]:
            with pytest.raises(ValueError, match=reason):
                compare_frame(
                    record,
                    event=event,
                    nominations={column: {} for column in record["predictor_columns"]},
                    required_predictors=[],
                    outer=spec,
                    inner=spec,
                    isolation="all",
                    seeds=[113],
                )
            if record["population"] == "eligible":
                with pytest.raises(ValueError, match=reason):
                    society_frame(record, kind="categorical", levels=selected + [event])
    with pytest.raises(InvalidInputError, match="selected categories"):
        imputation(service, owner, study, dict(**args, event="EA011-2", mode="analyze"))


def test_published_event_masks_on_mounted_originals(foundation_app, tmp_path):
    names = ["dplace:EA011", "dplace:EA005", "grambank:GB030"]
    service, owner, study, ref = saved_sample(foundation_app, names)
    files = tmp_path / "files"
    requests = [
        PredictionFrameInput(
            kind="prediction_frame",
            name=pop + ".json",
            sample_ref=ref,
            target_column=names[0],
            predictor_columns=names[1:],
            population=pop,
        )
        for pop in ("eligible", "joint")
    ]
    sample = CommonSampleInput(kind="common_sample", name="members.json", sample_ref=ref)
    eligible, joint, _ = resolve_files(service, owner, study, [*requests, sample], files)
    assert eligible.rows > joint.rows > 100
    original = json.loads((files / sample.name).read_text())
    codes = original["columns"][names[0]]["source_categories"]
    assert "avunculocal" in source_description("EA011-1", codes)
    for path in (eligible, joint):
        record = json.loads((files / path.name).read_bytes())
        assert record["measurements"][names[0]]["source_categories"] == codes
        assert all("source_categories" not in row for row in record["rows"])
        evidence = record["audit"]["measurement_sources"]
        assert set(evidence) == {r["unit_id"] for r in record["rows"]}
        assert all("measurement_sources" not in r for r in record["rows"])
        assert any(
            all(s[k]["observations"] and s[k]["works"] for k in names)
            for s in evidence.values()
            if set(s) == set(names)
        )
        assert any(
            any(json.loads(key)[0] == "grambank" for key in s[names[2]]["works"])
            for s in evidence.values()
            if names[2] in s
        )
        if path is eligible:
            assert any(r["target"] is None for r in record["rows"])
            mounted = record

    design = Holdout(name="按地区留出", blocks=["area"], purge_links=["linked_languages"], folds=3)
    nominations = {
        k: dict(kind="categorical", relation="distinct", rationale=k, available="at_prediction")
        for k in names[1:]
    }
    options = dict(
        event="EA011-1",
        nominations=nominations,
        required_predictors=names[1:2],
        seeds=[113],
        outer=design,
        inner=design,
        isolation="all",
    )
    for data in (mounted, record):
        assert "EA011-NA" in data["audit"]["summary"]["source_missing_markers"]
        with pytest.raises(ValueError, match="missing markers"):
            compare_frame(data, **dict(options, event="EA011-NA"))
        with pytest.raises(ValueError, match="original scalar type"):
            compare_frame(data, **dict(options, event="EA011-INVALID"))
    result = compare_frame(mounted, **options)
    records = result["frame"]["records"]
    assert "records" not in mounted
    for row in mounted["rows"]:
        assert records[row["unit_id"]] == {
            "label": row["label"],
            "object_key": row["object_key"],
            "target": row["target"],
            "predictors": {k: row[k] for k in names[1:]},
        }
    assert result["summary"]["scored"] > 100
    assert any(w["reason"] == "target_unobserved" for w in result["withheld"])
    assert all(not f["shared_works"] for f in result["folds"])
    assert all(c["y"] == int(c["observed"] == "EA011-1") for c in result["cases"])
    with pytest.raises(ValueError, match="each frozen"):
        compare_frame(mounted, **dict(options, nominations={}))

    run = SimpleNamespace(id="auxiliary", artifacts=[])
    out = code._root(service, study, run.id) / "work" / "outputs"
    write_auxiliary_comparison(result, title="跨地区预测", directory=out)
    run.artifacts = [
        SimpleNamespace(name=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        for p in out.iterdir()
    ]
    reading = code_results._read(
        code_results._Sources(service, owner, study, run), "auxiliary.science.json"
    )
    assert not reading.unreadable
    assert [item.key for item in reading.items] == ["strict", "expanded", "strategy"]
    item = reading.items[-1]
    assert "avunculocal" in item.target and "EA011-1" in item.target
    assert item.values["outer_folds"] == len(result["folds"])
    assert item.values["using_rows"] == sum(r["source"] == "expanded" for r in result["cases"])
    assert item.values["using_folds"] == len({
        (r["seed"], r["fold"]) for r in result["cases"] if r["source"] == "expanded"
    })
    assert item.labels["units"] == "不同社会记录数"
    assert item.values["point"] == pytest.approx(result["summary"]["paired_change"])
    members = next(link for link in item.relations if link.role == "members")
    assert members.row_indices == [
        i for i, r in enumerate(result["cases"]) if r["point"] is not None
    ]
    assert members.mount()["artifact_name"] == "auxiliary.cases.csv"
    assert next(link for link in item.relations if link.role == "training").pointer == "/folds"


def test_unseen_declared_event_and_partial_known_citations():
    rows = [
        dict(
            unit_id=str(i),
            target=i % 2,
            x=i % 3,
            area=str(i % 4),
            family=None,
            language=None,
            society=None,
            label=None,
            object_key=str(i),
            linked_languages=[],
            source_works=[],
        )
        for i in range(16)
    ]
    record = dict(
        target_column="y",
        predictor_columns=["x"],
        rows=rows,
        measurements={"y": {"categories": {"1": "one", "2": "two"}}},
        audit=dict(
            summary=dict(source_missing_markers=[]),
            measurement_sources={
                row["unit_id"]: dict(
                    y=dict(works=[row["unit_id"]], status="documented"),
                    x=dict(works=["shared"], status="partial"),
                )
                for row in rows
            },
        ),
    )
    spec = Holdout(name="group", blocks=["area"], folds=2)
    options = dict(
        outer=spec,
        inner=spec,
        seeds=[11],
        required_predictors=[],
        nominations=dict(
            x=dict(
                kind="categorical",
                relation="distinct",
                available="at_prediction",
                rationale="prior",
            )
        ),
    )
    for event in ("1", True, 1.0):
        with pytest.raises(ValueError, match="original scalar type"):
            compare_frame(record, event=event, isolation="target", **options)
    result = compare_frame(record, event=2, isolation="target", **options)
    assert len(result["cases"]) == 16
    assert result["summary"]["observed_rate"] == 0
    assert all(
        f["shared_works"] == {k: {"x": ["shared"]} for k in f["test"]} for f in result["folds"]
    )
    assert not compare_frame(record, event=2, isolation="all", **options)["cases"]


def test_derived_origins_retain_each_link_including_parent_locations():
    leaf = dict(
        measurement_id="a", observation_id="original", location={"ordinal": 5}, source_works=["w"]
    )
    parent = dict(measurement_id="b", observation_id="parent", inputs=[leaf])
    derived = dict(observation_id="derived", inputs=[parent, dict(location={"ordinal": 7})])
    out = _source_entry([derived])
    assert out["status"] == "partial"
    assert out["observations"] == ["derived", "original", "parent"]
    assert [r["location"]["ordinal"] for r in out["origins"] if "location" in r] == [5, 7]
