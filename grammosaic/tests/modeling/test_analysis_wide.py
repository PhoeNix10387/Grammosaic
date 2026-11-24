"""Single-wide behavior against existing source-shaped model examples, without R."""

from copy import deepcopy

import pytest

from grammosaic.data.samples.analysis_wide import (
    read_analysis_wide,
    write_analysis_wide,
)
from grammosaic.modeling.methods.additive_support import collect_support, summarize_wide
from tests.fixtures.modeling.additive import fixture, rebind, slim


@pytest.mark.parametrize(
    "kinds", [["nominal"], ["continuous"], ["nominal", "continuous", "ordinal"]]
)
def test_same_scientific_common_sample_design_and_dependencies(kinds):
    source, catalog, spec, _ = fixture(kinds)
    new = slim(source, catalog)
    facts = collect_support(new, rebind(spec, new))
    assert facts["counts"].languages == 8 and facts["counts"].contributions == 16
    assert facts["counts"].weight_sum == 8
    assert all(r["weight"] == 0.5 and r["n_societies"] == 2 for r in facts["rows"])
    assert facts["preview"].design is not None
    assert all(v.records == [] for v in new.source.variables)


def test_no_pair_and_missing_x_survive_but_invalid_y_does_not():
    source, catalog, spec, _ = fixture(["nominal"])
    lost = source.population.languages[0].object_key
    for match in source.matching.societies:
        if match.language_object_key == lost:
            match.language_object_key = None
    source.variables[0].records[1].value = None
    source.variables[1].records[2].value = None
    source.variables[1].records[3].value = "missing data"
    source.variables[1].records[3].code = "NA"
    new = slim(source, catalog)
    summary = summarize_wide(new, specification=rebind(spec, new))
    assert summary.reference_languages == summary.languages == 7
    assert summary.no_pair_languages == 1
    no_pair = [r for r in new.table.rows if r["society_id"] is None]
    assert len(no_pair) == 1 and no_pair[0]["X1__status"] == "no_pair"
    # Effective-Y languages are the left side; neither unmatched societies nor
    # societies matched to a language without effective Y become orphan rows.
    assert {r["language_id"] for r in new.table.rows} == {
        "a",
        *[f"language{i}" for i in range(2, 8)],
    }
    assert not {"s1", "s9", "s2", "s10"} & {r["society_id"] for r in new.table.rows}
    assert any(r["X1__status"] == "undetermined" for r in new.table.rows)
    assert any(r["X1__status"] == "source_missing" for r in new.table.rows)
    assert summary.variable_coverage["Y"]["usable"] == 7
    assert summary.sample_languages < 7
    before = new.header.model_dump(mode="json")
    assert new.summary({"scope": {"society_areas": []}}).languages == 0
    assert new.page({"scope": {"society_areas": []}}).rows == []
    with pytest.raises(ValueError, match="Unknown group"):
        new.summary({"scope": {"family_roots": ["not-a-family"]}})
    page = new.page(limit=2)
    page.rows[0]["Y"] = "changed"
    assert new.page(limit=2).rows[0]["Y"] != "changed"
    assert new.header.model_dump(mode="json") == before


def test_multiple_originals_are_not_chosen_and_save_is_one_table(tmp_path):
    source, catalog, spec, _ = fixture(["nominal"])
    source.variables[1].records.append(
        source.variables[1].records[0].model_copy(update={"id": "extra-original"})
    )
    new = slim(source, catalog)
    review = summarize_wide(new, specification=rebind(spec, new))
    assert review.sample_languages is None
    assert review.issues[0]["code"] == "multiple_original_observations"
    output = tmp_path / "wide"
    write_analysis_wide(new.header, new.table, output)
    assert {p.name for p in output.iterdir()} == {"preparation.json", "wide.csv", "manifest.json"}
    header, table, guard = read_analysis_wide(output, expected_preparation_id=new.header.id)
    assert header == new.header and table == new.table
    assert "records" not in (output / "preparation.json").read_text()
    assert "contributions" not in (output / "preparation.json").read_text()
    with pytest.raises(FileExistsError):
        write_analysis_wide(header, table, output)
    (output / "wide.csv").write_text("changed")
    with pytest.raises(ValueError):
        guard.check()


def test_stop_does_not_publish_or_reassign(tmp_path):
    source, catalog, _, _ = fixture(["nominal"])
    original = deepcopy(source.matching.societies)
    new = slim(source, catalog)
    with pytest.raises(InterruptedError):
        write_analysis_wide(
            new.header, new.table, tmp_path / "stopped", stop_requested=lambda: True
        )
    assert not (tmp_path / "stopped").exists()
    assert [vars(x) for x in original] == [vars(x) for x in source.matching.societies]


def test_freeze_numeric_files_keeps_current_protocol_without_R(tmp_path):
    import json

    from grammosaic.modeling.methods import additive_contracts as contracts
    from grammosaic.modeling.methods import additive_service as service

    source, catalog, spec, _ = fixture(["nominal", "continuous"])
    reader = slim(source, catalog)
    facts = collect_support(reader, rebind(spec, reader))
    types = tmp_path / "types.ini"
    types.write_text("synthetic classification, not research evidence")
    n = len(facts["rows"])
    bm = dict(
        shape=[n, 1], entries=[(i, 0, 1.0) for i in range(n)], method="synthetic_not_research"
    )
    meta = service._freeze_files(tmp_path, reader, facts, bm, {}, types)
    rows = json.loads((tmp_path / "contributions.json").read_text())
    for row in rows:
        contracts.Contribution.model_validate(row)
    view = service._input_view(
        {"input_id": "synthetic-input", **meta},
        json.loads((tmp_path / "codebooks.json").read_text()),
    )
    assert view.sample.languages == 8 and view.sample.contributions == 16
    assert view.specification.observation_model == contracts.OBSERVATION_MODEL
    assert set(view.design.columns) == set(facts["preview"].design["columns"])
    assert len(view.planned_contrasts) == len(facts["preview"].planned_contrasts)
