"""Methods see the public frame, never masked outcomes or the generating parameters."""

from functools import lru_cache

from research_methods.auxiliary_support import Auxiliary, eligible_auxiliaries
from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable
from research_methods.imputation import donor_distribution, fit_donor_model

DEFINITIONS = {
    "x": ("sampling stratum before collection", "distinct", "at_prediction", []),
    "z": ("external household measure", "distinct", "at_prediction", []),
    "w": ("independent household survey", "distinct", "at_prediction", []),
    "copy": ("household target indicator", "target_recoding", "at_prediction", ["target"]),
    "child": ("household proxy from indicator", "distinct", "at_prediction", ["copy"]),
    "late": ("household observations after follow-up", "distinct", "later", []),
    "same": ("household code on the same source row", "same_record", "at_prediction", []),
}


@lru_cache
def candidates():
    nominations = {
        k: Auxiliary(
            kind="categorical",
            rationale=text,
            relation=relation,
            available=available,
            sources=sources,
        )
        for k, (text, relation, available, sources) in DEFINITIONS.items()
        if "household" in text or "stratum" in text
    }
    usable, excluded = eligible_auxiliaries(nominations, "target")
    assert set(usable) == {"x", "z", "w"} and "target_lineage" in excluded["child"]
    return usable, excluded


def estimate(rows, seed):
    f = Population.from_rows(rows, kind="binary", levels=[0, 1])
    assert f.exclusions == {"not-applicable": "inapplicable"}
    strategies = {"observed": f.complete_case(), "weighted": f.weighted(by=["x"])}
    for name, fields, mode in [
        ("fixed", {"x": "categorical"}, "prespecified"),
        ("ranked", candidates()[0], "training_ranked"),
    ]:
        (strategies[name],) = f.donors(
            fields, seed=seed, imputations=20, event=1, required_predictors=["x"], selection=mode
        )
    results = {}
    for name, plan in strategies.items():
        fit = analyze(plan, estimand="society share", event=1, cluster="language")
        if name == "observed":
            limits = list(
                map(float, attainable(fit, assumptions="binary, eligible societies").bounds)
            )
        result = fit.summary
        result["no_support"] = len(plan.unsupported)
        result["problems"] = [
            s if isinstance(s, str) else s.problem
            for s in fit.sets
            if isinstance(s, str) or s.problem
        ]
        if name == "ranked":
            result["selection"] = plan.details["selection"]
        results[name] = result
    return results, limits


def forecasts(train, test, seed):
    arms = {}

    def project(r):
        return dict(
            unit_id=r["unit_id"],
            target=r.get("target"),
            predictors={k: r[k] for k in candidates()[0]},
        )

    for label, fields, mode in [
        ("fixed", {"x": "categorical"}, "prespecified"),
        ("ranked", candidates()[0], "training_ranked"),
    ]:
        model = fit_donor_model(
            [project(r) for r in train],
            target_kind="binary",
            predictor_kinds=fields,
            required_predictors=["x"],
            selection=mode,
            selection_seed=seed,
        )
        assert not model.observed_training_ids.intersection(r["unit_id"] for r in test)
        predictions = []
        for row in test:
            assert "target" not in row
            match = donor_distribution(model, project(row))
            votes = match["donors"]
            predictions.append(sum(v["value"] for v in votes) / len(votes) if votes else None)
        arms[label] = dict(predictions=predictions, selection=model.selection)
    return arms


def fully_observed(rows):
    """Score the complete-data reference separately, after all incomplete arms."""
    original = Population.from_rows(rows, kind="binary", levels=[0, 1])
    fit = analyze(original.complete_case(), estimand="society share", event=1, cluster="language")
    return {**fit.summary, "no_support": 0}
