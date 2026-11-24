"""Language inclusion remains one state despite repeated society contributions."""

from types import SimpleNamespace as NS

import pytest

from grammosaic.modeling.methods import inclusion_core as experiment


def fixture(monkeypatch):
    languages = [NS(object_key=k, object_id=k) for k in ("a", "b", "c")]
    societies = [NS(object_key=k, object_id=k) for k in ("s1", "s2", "s3")]
    source = NS(
        variables=[
            NS(description=NS(id="grambank:GB059"), interpretations=[]),
            NS(description=NS(id="dplace:EA066"), interpretations=[]),
        ],
        population=NS(languages=languages, societies=societies),
        matching=NS(
            societies=[
                NS(language_object_key="a", society_object_key="s1"),
                NS(language_object_key="a", society_object_key="s2"),
                NS(language_object_key="b", society_object_key="s3"),
            ]
        ),
    )
    values = {
        "grambank:GB059": {
            k: NS(code="GB059-1" if k == "a" else "GB059-0") for k in ("a", "b", "c")
        },
        "dplace:EA066": {"s1": NS(), "s2": NS()},
    }
    monkeypatch.setattr(experiment, "usable_records", lambda v: values[v.description.id])
    monkeypatch.setattr(experiment, "numeric_measurement", lambda definition, readings: False)
    context = {
        k: dict(
            name=k,
            analysis_point=dict(state="valid", latitude=0, longitude=0),
            phylogeny=dict(reference_id=k, donor_glottocode=k),
            classification=dict(language_classification_root_code="family"),
        )
        for k in ("a", "b", "c")
    }
    catalog = NS(select=lambda keys: context, header={"references": {"area_representatives": []}})
    return source, catalog


def test_single_language_state_and_saved_sample_agreement(monkeypatch):
    source, catalog = fixture(monkeypatch)
    rows = experiment.language_states(
        source, catalog, {"a"}, y_id="grambank:GB059", x_ids=["dplace:EA066"]
    )
    assert [r["included"] for r in rows] == [1, 0, 0]
    assert [r["paired_societies"] for r in rows] == [2, 1, 0]
    assert [r["usable_societies"] for r in rows] == [2, 0, 0]
    assert [r["y"] for r in rows] == [1, 0, 0]
    with pytest.raises(ValueError, match="differs from saved"):
        experiment.language_states(
            source, catalog, {"a", "b"}, y_id="grambank:GB059", x_ids=["dplace:EA066"]
        )


def test_unknown_position_is_not_silently_excluded(monkeypatch):
    source, catalog = fixture(monkeypatch)
    context = catalog.select([])
    context["c"]["analysis_point"]["state"] = "unknown"
    with pytest.raises(ValueError, match="Unknown language position"):
        experiment.language_states(
            source, catalog, {"a"}, y_id="grambank:GB059", x_ids=["dplace:EA066"]
        )
