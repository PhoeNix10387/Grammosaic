import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from research_methods import execution
from research_methods.models import bayesian_regression as br
from research_methods.models.bayesian_regression.frozen_input import freeze_language_outcome


def test_outcome_and_source_values_follow_the_same_language_iterator():
    outcome = br.OrdinalLogit(variable_id="stage", levels=["low", "middle", "high"])
    frozen = freeze_language_outcome(outcome, {"A": "high", "B": "low"}, iter(["B", "A"]))
    assert frozen["language_keys"] == ["B", "A"]
    assert frozen["source_outcomes"] == ["low", "high"]
    assert frozen["y"] == [1, 3]


@pytest.mark.parametrize("reference", [0, 1])
def test_ordinal_design_accounts_for_threshold_location_after_aggregation(tmp_path, reference):
    outcomes = dict(A="low", B="middle", C="high")
    rows = [
        dict(language_object_key=k, society_object_key=str(x), values={"x": x, "z": i})
        for i, k in enumerate(outcomes)
        for x in (0, 2)
    ]
    terms = [
        br.ContinuousTerm(
            kind="continuous",
            variable_id=key,
            unit="u",
            scale=br.NaturalScale(reference=reference, amount=1, unit="u"),
            prior=br.GaussianPrior(center=0, sd=1),
        )
        for key in ("x", "z")
    ]
    path = br.freeze_regression_input(
        tmp_path / "ordered.json",
        outcome=br.OrdinalLogit(variable_id="stage", levels=["low", "middle", "high"]),
        outcomes=outcomes,
        terms=terms,
        rows=rows,
    )
    data = json.loads(path.read_text())
    design = data["design"]
    assert design["language_matrix"] == [[1 - reference, i - reference] for i in range(3)]
    assert (design["rank"], design["nullity"]) == (1, 1)
    assert {
        c["variable_id"]: c["identified_by_fixed_design"] for c in data["planned_contrasts"]
    } == {"x": False, "z": True}
    # Ordinary regression through the origin has no free threshold location.
    through_origin = br.build_predictors(terms, rows, intercept_prior=None, include_intercept=False)
    assert through_origin["design"]["rank"] == (2 if reference == 0 else 1)


@pytest.mark.skipif(not shutil.which("Rscript"), reason="requires R-INLA")
def test_three_likelihoods_with_shared_dependence(tmp_path):
    rng = np.random.default_rng(492)
    subjects = [f"L{i:02}" for i in range(60)]
    nodes = [dict(node_id="root", parent_id=None, branch_length=0)]
    nodes += [dict(node_id=g, parent_id="root", branch_length=1) for g in ("A", "B")]
    leaves, rows, points, outcomes = [], [], {}, [dict() for _ in range(3)]
    for i, key in enumerate(subjects):
        nodes.append(dict(node_id=key, parent_id="AB"[i % 2], branch_length=2))
        leaves.append(dict(reference_id=key, node_id=key))
        base = rng.normal()
        for j in range(1 + (i % 2)):
            soc = f"S{j}"
            rows.append(
                dict(language_object_key=key, society_object_key=soc, values={"x": base + j})
            )
            points[key, soc] = [float(rng.uniform(-70, 70)), float(rng.uniform(-180, 180))]
        value = base + rng.normal(scale=0.7)
        for table, y in zip(
            outcomes,
            (
                "yes" if value > 0 else "no",
                value,
                ("low", "middle", "high")[int(value > -0.5) + int(value > 0.5)],
            ),
            strict=True,
        ):
            table[key] = y
    for table in outcomes:
        table[subjects[-1]] = None
    prior = br.GaussianPrior(center=0, sd=1)
    common = dict(
        rows=rows,
        terms=[
            br.ContinuousTerm(
                kind="continuous", variable_id="x", unit="u", scale=br.WeightedSD(), prior=prior
            )
        ],
        intercept_prior=prior,
        bm_hyper={"prec": {"initial": 0, "fixed": True}},
        phylogeny=dict(nodes=nodes, leaves=leaves, group_references=[], independent_references=[]),
        language_references={k: k for k in subjects},
        spatial=dict(
            mesh_globe=1,
            range_km=2000,
            range_probability=0.5,
            sigma=1,
            sigma_probability=0.1,
            point_role="society",
        ),
        coordinates=points,
    )
    paths = []
    for i, decl in enumerate(
        (
            br.BernoulliLogit(variable_id="binary", codes={"yes": 1, "no": 0}),
            br.GaussianIdentity(variable_id="length", unit="mm"),
            br.OrdinalLogit(variable_id="stage", levels=["low", "middle", "high"]),
        )
    ):
        rows.reverse()
        path = br.freeze_regression_input(
            tmp_path / f"{decl.family}.json", outcome=decl, outcomes=outcomes[i], **common
        )
        d = json.loads(path.read_text())
        assert d["excluded_missing_outcome"] == [subjects[-1]]
        assert d["design"]["language_keys"] == subjects[:-1] == d["bm"]["row_references"]
        assert len(d["weights"]) == 88
        assert d["weights"][:3] == [1, 0.5, 0.5]
        assert ("alpha" in d["design"]["columns"]) == (decl.family != "ordinal")
        x = np.asarray(d["design"]["matrix"])[:, -1]
        assert d["design"]["language_matrix"][1][-1] == pytest.approx((x[1] + x[2]) / 2)
        assert d["y"][1] == (
            int(outcomes[i]["L01"] == "yes")
            if i == 0
            else outcomes[i]["L01"]
            if i == 1
            else decl.levels.index(outcomes[i]["L01"]) + 1
        )
        if paths:
            first = json.loads(paths[0].read_text())
            for field in ("bm", "spatial", "weights", "contribution_keys"):
                assert first[field] == d[field]
            np.testing.assert_allclose(
                np.array(first["design"]["language_matrix"])[:, -1],
                np.array(d["design"]["language_matrix"])[:, -1],
            )
        paths.append(path)
    package = Path(br.__file__).parent
    subprocess.run(
        [
            "Rscript",
            "--vanilla",
            Path(__file__).with_suffix(".R"),
            package.parents[1] / "dependence" / "components.R",
            package / "regression_input.R",
            *paths,
        ],
        env=execution._r_environment(),
        check=True,
    )
    with pytest.raises(FileExistsError):
        br.freeze_regression_input(path, outcome=decl, outcomes=outcomes[-1], **common)


def test_threshold_only_and_language_coordinates(tmp_path):
    keys = ["L1", "L2", "L3"]
    rows = [
        dict(language_object_key=k, society_object_key=s, values={})
        for k in keys
        for s in ("a", "b")
    ]
    common = dict(
        outcome=br.OrdinalLogit(variable_id="stage", levels=["young", "old"]),
        outcomes=dict(L1="old", L2="young", L3=None),
        rows=rows,
        terms=[],
    )
    path = br.freeze_regression_input(tmp_path / "null.json", **common)
    data = json.loads(path.read_text())
    assert data["design"]["columns"] == []
    assert data["design"]["language_matrix"] == [[], []]
    assert data["source_outcomes"] == ["old", "young"]
    assert data["y"] == [2, 1]
    pts = {"L2": (42, 73), "L1": (31, 62)}
    spath = br.freeze_regression_input(
        tmp_path / "points.json",
        **common,
        coordinates=pts,
        spatial=dict(
            mesh_globe=1,
            range_km=2000,
            range_probability=0.5,
            sigma=1,
            sigma_probability=0.1,
            point_role="language",
        ),
    )
    assert json.loads(spath.read_text())["spatial"]["points"] == [[31, 62]] * 2 + [[42, 73]] * 2
    for invalid in (None, True):
        with pytest.raises(ValueError, match="Invalid latitude or longitude"):
            br.freeze_regression_input(
                tmp_path / "bad-point.json",
                **common,
                coordinates={**pts, "L1": (15, invalid)},
                spatial=json.loads(spath.read_text())["spatial"]["settings"],
            )
    common["outcomes"]["L1"] = "unknown"
    with pytest.raises(ValueError, match="Undeclared source code"):
        br.freeze_regression_input(tmp_path / "invalid.json", **common)
    assert not (tmp_path / "invalid.json").exists()


def test_compare_freezes_tracks_outcomes_membership_and_prior_changes(tmp_path):
    def raw(name, outcomes, sd):
        path = tmp_path / name
        br.freeze_regression_input(
            path,
            outcome=br.BernoulliLogit(variable_id="z", codes={"a": 1, "b": 0}),
            outcomes=outcomes,
            rows=[dict(language_object_key=k, values={}) for k in reversed(outcomes)],
            terms=[],
            intercept_prior=br.GaussianPrior(center=0, sd=sd),
        )
        return json.loads(path.read_text())

    a = raw("a", dict(x="a", y="b", z="a"), 1)
    b = raw("b", dict(x="b", y="b", z=None, w="a"), 2)
    fields = br.compare_regression_inputs(a, b)
    assert fields["outcomes"] == dict(removed=["z"], added=["w"], changed=["x"])
    assert fields["contributions"] == dict(removed=[("z", None)], added=[("w", None)], changed=[])
    assert fields["settings_changed"] == ["coefficient_covariance"]
    assert not fields["changed_design_rows"]
    a["design"]["language_keys"].reverse()
    with pytest.raises(ValueError, match="Align"):
        br.compare_regression_inputs(a, b)


def test_frozen_fixed_coordinates_and_location_rank(tmp_path):
    rows = [
        dict(language_object_key=k, society_object_key=str(x), values={"x": x})
        for k in "abc"
        for x in (0, 2)
    ]
    prior = br.GaussianPrior(center=0, sd=1)

    def freeze(outcome, hyper):
        ordinal = outcome.family == "ordinal"
        return br.freeze_regression_input(
            tmp_path / "frozen.json",
            outcome=outcome,
            outcomes=dict(zip("abc", "abc" if ordinal else (1, 2, 3), strict=True)),
            terms=[
                br.ContinuousTerm(
                    variable_id="x",
                    unit="u",
                    scale=br.NaturalScale(reference=0, amount=1, unit="u"),
                    prior=prior,
                )
            ],
            intercept_prior=None if ordinal else prior,
            rows=rows,
            likelihood_hyper=hyper,
        )

    pom = br.OrdinalLogit(variable_id="stage", levels=list("abc"))
    gauss = br.GaussianIdentity(variable_id="value", unit="u")
    theta = dict(initial=-0.3, fixed=True)
    with pytest.raises(ValueError, match="all cutpoints"):
        freeze(pom, dict(theta1=theta))
    with pytest.raises(ValueError, match="once"):
        freeze(gauss, dict(prec=theta, theta1=theta))
    with pytest.raises(ValueError, match="finite"):
        freeze(gauss, dict(prec=dict(fixed=True)))
    path = freeze(gauss, dict(theta1=theta))
    assert json.loads(path.read_text())["likelihood_hyper"] == {"prec": theta}
    path.unlink()
    path = freeze(pom, dict(theta1=theta, theta2=dict(initial=0.5, fixed=True)))
    data = json.loads(path.read_text())
    assert data["design"]["rank"] == 1
    assert data["planned_contrasts"][0]["identified_by_fixed_design"]
