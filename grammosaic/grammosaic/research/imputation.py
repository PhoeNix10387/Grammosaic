"""Estimate a fixed target on supported original units of a frozen study sample."""

from collections import Counter, defaultdict
from itertools import batched
from typing import Literal

from pydantic import Field
from research_methods.holdouts import Holdout
from research_methods.imputation import multiple_imputation
from research_methods.imputation_validation import validate_imputation
from research_methods.method_references import method_references

from grammosaic.data.measurements.semantics import code_key
from grammosaic.data.observation_units import SOCIETY
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model

from .imputation_population import read_imputation_population
from .sample_validation_data import resolve_column

Group = Literal["none", "family", "area", "family_area"]


class ImputationRequest(Model):
    mode: Literal["coverage", "analyze"] = Field(
        default="coverage",
        description="Coverage applies to any target. Analyze imputes society observations only.",
    )
    sample_ref: str = Field(
        description="Frozen sample with target, auxiliaries and original target scope."
    )
    target_column: str
    predictor_columns: list[str] = Field(
        min_length=1, description="Scientifically nominated frozen columns or measurement IDs."
    )
    event: str | int | float | bool | None = Field(
        default=None,
        description="Event code for a category share. Omit for a mean or coverage.",
    )
    selection: Literal["prespecified", "training_ranked"] = Field(
        default="prespecified",
        description="Use all nominated columns, or rank one optional addition to the "
        "required predictors inside each training set. The baseline may win.",
    )
    required_predictors: list[str] = Field(
        default_factory=list,
        description="Keep these nominated support conditions in all donor recipes and folds, "
        "even if they do not improve prediction on the observed cases.",
    )
    donor_group: Group = Field(
        default="none", description="Restrict donors to the same family, area, both, or neither."
    )
    variance_cluster: Group = Field(
        default="none",
        description="Separate dependence assumption for variance. None of the groups means "
        "independent societies, regardless of donor restrictions.",
    )
    imputations: int = Field(default=30, ge=2)
    seed: int = Field(default=0, ge=0)
    sensitivity_shift: float = Field(
        default=0, description="Additive change to imputed numeric targets only, in original units."
    )
    sensitivity_log_odds: float = Field(
        default=0,
        description="Log odds tilt of the named categorical event among missing units only.",
    )


def _measure(population, key):
    column = population.columns[key]
    return {
        name: column.get(name) for name in ("name", "measurement_id", "kind", "unit", "definition")
    } | {"column": key}


def _protocol_overview(protocol):
    summary = {
        k: v
        for k, v in protocol.items()
        if k not in ("folds", "groups", "excluded_unknown_group_unit_ids", "unknown_links")
    }
    for name in ("baseline_on_all_supported", "paired_baseline", "paired_donor"):
        if summary[name]:
            summary[name] = {
                k: v for k, v in summary[name].items() if not k.endswith("reliability")
            }
    recipes = Counter(tuple(fold["selected_predictors"]) for fold in protocol["folds"])
    summary["training_recipes"] = [
        {"selected_predictors": list(recipe), "folds": count}
        for recipe, count in recipes.most_common()
    ]
    return summary


def _support_groups(rows, supported):
    result = {}
    for dimension in ("family", "area"):
        groups = defaultdict(Counter)
        for row in rows:
            counts = groups[row[dimension]]
            if row["target"] is not None:
                counts["observed"] += 1
            elif row["unit_id"] in supported:
                counts["supported_missing"] += 1
            else:
                counts["unsupported_missing"] += 1
        result[dimension] = [
            {
                "group": group,
                **{k: counts[k] for k in ("observed", "supported_missing", "unsupported_missing")},
            }
            for group, counts in groups.items()
        ]
    return result


def imputation(service, owner, study, args):
    query = ImputationRequest.model_validate(args)
    pop = read_imputation_population(
        service,
        owner,
        study,
        sample_ref=query.sample_ref,
        target_column=query.target_column,
        predictor_columns=query.predictor_columns,
    )
    details = {
        "population": {
            **pop.details,
            "units": {unit["unit_id"]: unit for unit in pop.details["units"]},
        }
    }
    result = {
        "method": "sample_multiple_imputation",
        "method_references": [],
        "mode": query.mode,
        "sample_ref": pop.sample_ref,
        "read_assets_id": pop.read_assets_id,
        "target": _measure(pop, pop.target),
        "auxiliaries": [_measure(pop, k) for k in pop.predictors],
        "population": pop.summary,
        "details": details,
    }
    public_ids = list(
        dict.fromkeys(
            source["id"]
            for col in (pop.target, *pop.predictors)
            if (source := pop.columns[col].get("source_measurement")) and source.get("id")
        )
    )
    if public_ids:
        result["definition_ids"] = public_ids
    if pop.predictors:
        from .prediction_frames import support_for

        support_profile = support_for(pop)
        details["profile_by_unit"] = {row["unit_id"]: row for row in support_profile.pop("units")}
        # The existing coverage includes provenance and unavailability reasons.
        support_profile.pop("coverage")
        result["profile_support"] = support_profile
        result["method_references"] = method_references("mixed-distance", "prediction-leakage")
    if pop.columns[pop.target]["unit"] != SOCIETY:
        # Keep the useful coverage receipt even when a proposed analysis is out of scope.
        result.update(
            mode="coverage",
            requested_mode=query.mode,
            completion_available=False,
            limitation=(
                "Language targets are observation-only. No imputation was run. Keep gaps visible, "
                "check sources, examine bounds or test predictions on recorded cases only."
            ),
        )
        return result
    result["completion_available"] = True
    if query.mode == "coverage":
        return result

    def kind(key):
        return "numeric" if pop.columns[key]["kind"] == "continuous" else "categorical"

    if kind(pop.target) == "categorical":
        categories = pop.columns[pop.target].get("categories") or {}
        # JSON object keys used by the display dictionary are strings. Preserve
        # the original scalar type when matching an event to observed outcomes.
        observed_codes = {
            code_key(r["target"]): r["target"] for r in pop.rows if r["target"] is not None
        }
        event_key = code_key(query.event)
        if event_key in {code_key(v) for v in pop.summary.get("source_missing_markers", ())}:
            raise InvalidInputError(
                "Choose an outcome code, not a source marker for unavailable data."
            )
        if query.event is None or (
            event_key not in observed_codes
            and (
                str(query.event) not in categories
                or any(str(v) == str(query.event) for v in observed_codes.values())
            )
        ):
            raise InvalidInputError(
                "Choose a target event using its original scalar type and code. "
                "Read exploration.sample with view=levels or a target source record."
            )
        result["event"] = {
            "code": query.event,
            "label": categories.get(str(query.event), query.event),
        }
    links = [k for k, n in pop.summary["validation_links"].items() if n]
    options = dict(
        target_kind=kind(pop.target),
        predictor_kinds={k: kind(k) for k in pop.predictors},
        event=query.event,
        donor_group=query.donor_group,
        selection=query.selection,
        selection_design=Holdout(name="training", purge_links=links, folds=3)
        if links and query.selection == "training_ranked"
        else None,
        required_predictors=[resolve_column(pop, k) for k in query.required_predictors],
        seed=query.seed,
    )
    try:
        analysis = multiple_imputation(
            pop.rows,
            **options,
            imputations=query.imputations,
            variance_cluster=query.variance_cluster,
            sensitivity_shift=query.sensitivity_shift,
            sensitivity_log_odds=query.sensitivity_log_odds,
        )
        validation = validate_imputation(pop.rows, purge_links=links, **options)
    except ValueError as error:
        raise InvalidInputError(str(error)) from error
    support = analysis["support"]
    supported = set(support["supported_missing_unit_ids"])
    result.update({k: v for k, v in analysis.items() if k not in ("scenarios", "support", "event")})
    result.update(
        method_references=method_references(
            "hot-deck",
            "blocked-validation",
            *(["nested-selection"] if query.selection == "training_ranked" else []),
            *(["mixed-distance", "prediction-leakage"] if pop.predictors else []),
            *(["probability-score"] if kind(pop.target) == "categorical" else []),
            *(["bayesian-bootstrap"] if supported else []),
            *(["imputation-shift"] if supported and query.sensitivity_shift else []),
            *(["delta-adjustment"] if supported and query.sensitivity_log_odds else []),
            *(
                ["cluster-variance", "rubin-pooling", "finite-mi-df"]
                if any(
                    s["pooled"].get("uncertainty_status") == "estimated"
                    for s in analysis["scenarios"]
                )
                else []
            ),
        ),
        seed=query.seed,
        requested_imputations=query.imputations,
        basis="auxiliary_informed"
        if analysis["selection"]["selected_predictors"]
        else "donor_group_baseline_only",
        support={
            k: v
            for k, v in support.items()
            if k
            not in (
                "observed_unit_ids",
                "supported_missing_unit_ids",
                "unsupported_missing",
                "missing_with_both_event_states_unit_ids",
            )
        }
        | {
            "missing_with_both_event_states_count": len(
                support["missing_with_both_event_states_unit_ids"]
            )
            if query.event is not None
            else None,
            "supported_missing_count": len(supported),
            "unsupported_missing_count": len(support["unsupported_missing"]),
            "unsupported_reasons": dict(
                Counter(row["reason"] for row in support["unsupported_missing"])
            ),
        },
        scenarios=[
            {k: v for k, v in scenario.items() if k != "datasets"}
            for scenario in analysis["scenarios"]
        ],
        prediction_check={
            "scope": "Conditional on the nominated pool. "
            "Exploratory when full outcomes informed nominations. Only listed frozen links "
            "are blocked. Unknown links on these axes cannot certify a disjoint test.",
            "purge_links": validation["purge_links"],
            "tested_procedure": "reselect_within_each_outer_training_fold"
            if query.selection == "training_ranked"
            else "fixed_prespecified_auxiliaries",
            "nominal_predictive_coverage": validation["nominal_predictive_coverage"],
            "protocols": {k: _protocol_overview(p) for k, p in validation["protocols"].items()},
        },
    )
    if query.event is not None:
        result["complete_case"]["event_count"] = sum(
            code_key(row["target"]) == code_key(query.event) for row in pop.rows
        )
    by_id = details["population"]["units"]
    reasons = {r["unit_id"]: r["reason"] for r in support["unsupported_missing"]}
    pages = {}
    for status, ids in (
        ("supported", support["supported_missing_unit_ids"]),
        ("unsupported", list(reasons)),
    ):
        cases = []
        for unit_id in ids:
            row = by_id[unit_id]
            case = {k: row.get(k) for k in ("unit_id", "object_key", "label", "family", "area")}
            if unit_id in reasons:
                case["reason"] = reasons[unit_id]
            cases.append(case)
        pages[status] = [list(page) for page in batched(cases, 40)]
    result["support"]["examples"] = {
        key: records[0][0] for key, records in pages.items() if records
    }
    details.update(
        support=support,
        missing_cases=pages,
        support_by_group=_support_groups(pop.rows, supported),
        scenarios={s["scenario_kind"]: s["datasets"] for s in analysis["scenarios"]},
        validation=validation["protocols"],
    )
    return result
