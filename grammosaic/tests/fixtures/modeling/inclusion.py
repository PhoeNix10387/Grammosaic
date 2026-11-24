"""Synthetic saved inclusion artifacts; no numerical model calls."""

import csv
from types import SimpleNamespace

import pytest

from grammosaic.modeling.methods import inclusion_service as service
from grammosaic.modeling.methods import relationship_runtime as storage


def write_csv(path, rows):
    with path.open("w") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def saved(tmp_path):
    inp, out = tmp_path / "input", tmp_path / "run"
    inp.mkdir()
    out.mkdir()
    resource = tmp_path / "prepared.rds"
    resource.write_text("fixture numerical resource; no R computation")
    rows = [
        dict(
            language_object_key=k,
            language_id=k,
            language_name=k,
            family_root="f",
            phylogeny_reference_id="edge:" + k,
            latitude=1.0,
            longitude=2.0,
            y_code="Y-" + str(y),
            y=y,
            included=i,
            paired_societies=i,
            usable_societies=i,
        )
        for k, y, i in [("a", 0, 0), ("b", 1, 1)]
    ]
    write_csv(inp / "data.csv", rows)
    (inp / "phylogeny_basis.mtx").write_text("fixture")
    parameters = dict(
        phylogeny=dict(sigma=1.0, probability=0.05),
        spatial=dict(mesh_globe=32, range_km=1000.0, range_probability=0.5,
                     sigma=1.0, sigma_probability=0.05),
    )
    storage.save(
        inp / "input.json",
        dict(
            version=service.INPUT_VERSION,
            phylogeny="exact_normalized_global_root_branch_increments",
            numerical_resource_path=str(resource),
            numerical_resource_sha256=storage.digest(resource),
            source_paths=dict(catalog="fixture-catalog"),
            original_input_id="relationship",
            source_bindings=dict(
                source_preparation_id="source", catalog_context_id="catalog", tree_sha256="tree"
            ),
            relationship_definition=dict(
                y_id="grambank:Y",
                y_codes={"Y-0": 0, "Y-1": 1},
                x_ids=["dplace:X"],
                society_collection_id="ea",
            ),
            languages=2,
            included=1,
            reference="effective Y",
            model="inclusion",
            priors=dict(alpha=dict(center=0.0, sd=1.5), Y=dict(center=0.0, sd=1.0)),
            parameters=parameters,
        ),
    )
    im = storage._seal(inp, service.INPUT_VERSION)
    members = [
        dict(
            **row,
            probability_mean=0.5,
            probability_median=0.5,
            probability_q025=0.1,
            probability_q975=0.9,
            phylogeny_effect_mean=0.0,
            spatial_effect_mean=(-0.2 if row["y"] == 0 else 0.2),
        )
        for row in rows
    ]
    write_csv(out / "members.csv", members)
    posterior = dict(mean=1.0, median=1.0, q025=0.5, q975=2.0)
    group = dict(
        languages=1,
        included=0,
        observed_rate=0.0,
        posterior_mean_probability=0.5,
        mean_phylogeny_logit=0.0,
        mean_spatial_logit=-0.2,
    )
    storage.save(
        out / "result.json",
        dict(
            input_id=im["id"],
            languages=2,
            included=1,
            observed_rate=0.5,
            alpha=posterior,
            Y_log_odds=posterior,
            Y_OR=posterior,
            Y_probability_positive=0.5,
            dependence=dict(
                phylogeny_sigma=posterior, spatial_sigma=posterior, spatial_range_km=posterior
            ),
            by_Y={
                "Y-0": group,
                "Y-1": dict(group, included=1, observed_rate=1.0, mean_spatial_logit=0.2),
            },
            by_family={
                "f": dict(group, languages=2, included=1, observed_rate=0.5, mean_spatial_logit=0.0)
            },
            fit_seconds=1.0,
            mode_status=0,
            warnings=[],
            limits=["fixture"],
        ),
    )
    (out / "fit.rds").write_text("fixture-only; no fit performed")
    storage.save(out / "request.json", dict(input_id=im["id"]))
    rm = storage._seal(out, service.RESULT_VERSION)
    storage.save(out / "state.json", dict(status="complete", input_id=im["id"]))
    context = {
        row["language_object_key"]: dict(
            object_role="language",
            analysis_point=dict(
                state="valid", latitude=1.0, longitude=2.0, point_id="point-" + row["language_id"]
            ),
            area=dict(
                state="assigned",
                area="A" if row["language_id"] == "a" else "B",
                method="paper_nearest",
                analysis_point_id="point-" + row["language_id"],
            ),
        )
        for row in rows
    }
    catalog = SimpleNamespace(
        id="catalog",
        check=lambda: None,
        select=lambda keys: {k: context[k] for k in keys},
        by_key=lambda k: context[k],
        header={"references": {"area_representatives": [{"area": a} for a in ["A", "B", "C"]]}},
    )
    return (
        inp,
        out,
        dict(
            expected_input_id=im["id"],
            expected_result_id=rm["id"],
            expected_relationship_input_id="relationship",
            catalog=catalog,
        ),
    )
