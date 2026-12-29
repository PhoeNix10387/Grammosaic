"""Run fixed-question comparisons against research-owned samples and pairing scenarios."""

from typing import Literal

from pydantic import Field, model_validator
from research_methods.masked_validation import compare_masked_predictions
from research_methods.method_references import method_references
from research_methods.sensitivity import compare_sensitivity

from grammosaic.data.exploration.measurement_reading import display_codes
from grammosaic.data.exploration.sampling import allocate_rows
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model

from .comparison_binding import read_comparison
from .comparison_target import DesignUse, GroupContrast, comparison_codes
from .estimate_contract import Allocation
from .pairing_alignment import align_sensitivity
from .sample_validation_data import (
    masking_rows,
    measurement_signature,
    read_sample_validation_data,
    resolve_column,
    resolve_group,
    sensitivity_rows,
)
from .stratified_comparison import StrataComparison, compare_strata


class SampleSource(Model):
    sample_ref: str | None = Field(
        default=None, description="Frozen common sample, including an issued subset."
    )
    scenario_ref: str | None = Field(
        default=None, description="Saved pairing scenario in this study."
    )

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.sample_ref) == bool(self.scenario_ref):
            raise ValueError("Choose one frozen sample_ref or scenario_ref.")
        return self


class SampleChoice(SampleSource):
    label: str = Field(min_length=1, description="A short name describing this choice.")
    design: DesignUse | None = None
    weighting: Allocation | None = Field(
        default=None, description="Inherit the design's convention. Override for a weighting check."
    )


class SensitivityRequest(Model):
    question: str = Field(min_length=1)
    baseline: SampleChoice
    alternatives: list[SampleChoice] = Field(default_factory=list)
    within: StrataComparison | None = Field(
        default=None,
        description="Separate membership from within-group contrasts, even on the baseline alone.",
    )
    target_column: str | None = Field(
        default=None, description="Frozen target column or measurement. Inherited from a saved use."
    )
    category: str | None = Field(
        default=None, description="Fixed outcome code for a proportion. Omit for a continuous mean."
    )
    contrast: GroupContrast | None = Field(
        default=None,
        description="Optional comparison minus reference on the same grouping measurement.",
    )
    bootstrap_replicates: int = Field(
        default=499,
        ge=0,
        description="Paired language-cluster resamples. Zero requests point estimates alone.",
    )
    fixed_reference: bool = Field(
        default=False,
        strict=True,
        description="Condition on the observed reference value in each scenario only for "
        "a fixed benchmark. Otherwise resample both sides.",
    )
    seed: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def distinct_labels(self):
        if not self.alternatives and not self.within:
            raise ValueError("Specify alternatives or a within-group contrast.")
        labels = [c.label for c in (self.baseline, *self.alternatives)]
        if len(set(labels)) != len(labels):
            raise ValueError("Give each sample or weighting choice a distinct label.")
        return self


class MaskingRequest(SampleSource):
    target_column: str
    predictor_columns: list[str] = Field(
        min_length=1,
        description="Auxiliary measurements available when the target is missing.",
    )
    within_group_key: Literal["family", "area"] = "family"
    seed: int = Field(default=0, ge=0)


def _source(data, *, weighting="members"):
    return {
        "sample_ref": data.sample_ref,
        "scenario_ref": data.scenario_ref,
        "read_assets_id": data.read_assets_id,
        "unit": data.unit,
        "members": len(data.rows),
        "languages": len({r["language_id"] for r in data.rows if r["language_id"]}),
        "societies": len({r["society_id"] for r in data.rows if r["society_id"]}),
        "matching": data.matching,
        "match_filter": data.selection.get("match_filter"),
        "source_read": (
            {
                "tool": "exploration.pairing",
                "arguments": {"view": "overview", "scenario_ref": data.scenario_ref},
            }
            if data.scenario_ref
            else {
                "tool": "exploration.sample",
                "arguments": {"sample_ref": data.sample_ref, "weighting": weighting},
            }
        ),
    }


def _measure(data, key):
    col = data.columns[key]
    return {k: col[k] for k in ("name", "measurement_id", "kind", "unit")} | {"column": key}


def _kind(data, key):
    return "numeric" if data.columns[key]["kind"] == "continuous" else "categorical"


def _labels(data, key, codes, *, grouping=False):
    levels = comparison_codes(key, data.columns[key], data.rows, codes, grouping=grouping)
    return {str(code): label for code, label in levels}


def _selected_codes(inputs, requested, *, grouping=False):
    """Resolve once across the fixed target, including codes absent on one side."""
    columns = [(data, group if grouping else target) for data, target, group in inputs.values()]
    values = (
        row["values"][column] for data, column in columns for row in data.rows
    )
    observed = display_codes(values, columns[0][1])
    return tuple(observed.get(code, code) for code in requested)


def sensitivity(service, owner, study, args):
    query = SensitivityRequest.model_validate(args)
    target = None
    if query.baseline.design:
        target = read_comparison(
            service, owner, study, query.baseline.design, query.baseline.sample_ref
        )
        inherited = {}
        for name, source in [
            ("target_column", "outcome_id"),
            ("category", "category"),
            ("contrast", "contrast"),
        ]:
            if source not in target:
                continue
            actual = getattr(query, name)
            planned = (
                GroupContrast.model_validate(target[source])
                if name == "contrast"
                else target[source]
            )
            if actual is not None and actual != planned:
                raise InvalidInputError(
                    "This changes the frozen outcome or direction. Compare as a separate target."
                )
            inherited[name] = planned
        query = query.model_copy(update=inherited)
    if not query.target_column:
        raise InvalidInputError("Specify a target or select a design with an outcome.")
    if query.fixed_reference and not (
        query.contrast and query.alternatives and query.bootstrap_replicates
    ):
        raise InvalidInputError("A fixed reference needs a resampled two-group comparison.")
    planned_target = target
    selections, inputs = {}, {}
    expected = {}
    for choice in (query.baseline, *query.alternatives):
        if choice.design and choice.design != query.baseline.design:
            raise InvalidInputError(
                "Use one comparison target. For another set of members pass its sample_ref alone."
            )
        rule = choice.weighting or (planned_target or {}).get("weighting", "members")
        data = read_sample_validation_data(
            service,
            owner,
            study,
            sample_ref=choice.sample_ref,
            scenario_ref=choice.scenario_ref,
            weighting="members" if rule=="equal_language_within_group" else rule,
            include_observations=query.within is not None,
        )
        if choice.design and choice.scenario_ref:
            read_comparison(service, owner, study, choice.design, data.sample_ref)
        if choice.design and choice.sample_ref and choice is not query.baseline:
            read_comparison(service, owner, study, choice.design, data.sample_ref)
        if expected and data.unit != expected["unit"]:
            raise InvalidInputError("Choose samples with the same original unit of comparison.")
        target = resolve_column(
            data,
            query.target_column
            if not expected or query.target_column in data.columns
            else expected["target_ref"],
        )
        group = None
        if query.contrast:
            group = resolve_group(
                data,
                target,
                query.contrast.column
                if not expected or query.contrast.column in data.columns
                else expected["group_ref"],
            )
            levels = _labels(
                data,
                group,
                [query.contrast.reference, query.contrast.comparison],
                grouping=True,
            )
        if query.category is not None and _kind(data, target) == "categorical":
            event = _labels(data, target, [query.category])
        if rule=="equal_language_within_group":
            if not group:
                raise InvalidInputError(
                    "Choose a grouping column for within-group language weights."
                )
            allocation = allocate_rows(sensitivity_rows(data, target, group), rule)
            for row, contribution in zip(data.rows, allocation["members"], strict=True):
                row["weight"] = contribution["weight"]
            data.membership["weighting"]=rule
        signatures = [
            measurement_signature(data.columns[k]) for k in (target, group) if k is not None
        ]
        if not expected:
            measure = _measure(data, target)
            statistic = "mean" if _kind(data, target) == "numeric" else "proportion"
            if (statistic == "proportion") != (query.category is not None):
                raise InvalidInputError(
                    "Select an event code for a share. Omit the code for a continuous mean."
                )
            if query.category is not None:
                measure["event"] = event
            groups = None
            if group:
                groups = _measure(data, group)
                groups["levels"] = levels
            expected = {
                "unit": data.unit,
                "signature": signatures,
                "target_ref": measure["measurement_id"],
                "group_ref": groups["measurement_id"] if groups else None,
            }
        elif signatures != expected["signature"]:
            raise InvalidInputError(
                "The frozen meaning or coding of a compared column differs across samples."
            )
        selections[choice.label] = {
            **_source(data, weighting=rule),
            "weighting": rule,
            "target_column": target,
            "group_column": group,
        }
        if choice.sample_ref and group:
            selections[choice.label]["source_read"]["arguments"]["estimate"] = {
                "outcome_id":target, "category":query.category,
                "contrast":{**query.contrast.model_dump(), "column":group},
            }
        if choice.design and not choice.scenario_ref:
            selections[choice.label]["source_read"]["arguments"]["design"] = (
                choice.design.model_dump()
            )
        inputs[choice.label] = data, target, group
    category = None
    if query.category is not None:
        (category,) = _selected_codes(inputs, [query.category])
    contrast = None
    if query.contrast:
        contrast = _selected_codes(
            inputs, (query.contrast.reference, query.contrast.comparison), grouping=True
        )
    empty_string_is_category = category is not None and any(
        data.columns[target].get("empty_string_is_category") is True
        for data, target, _ in inputs.values()
    )
    if query.within:
        within, strata_details = compare_strata(
            query,
            inputs,
            statistic,
            category=category,
            contrast=contrast,
            empty_string_is_category=empty_string_is_category,
        )
    baseline = inputs.pop(query.baseline.label)
    details, alternatives = {}, {}
    contrast_options = dict(
        target_key=expected["target_ref"],
        statistic=statistic,
        category=category,
        contrast=contrast,
        empty_string_is_category=empty_string_is_category,
        bootstrap_replicates=query.bootstrap_replicates,
        fixed_reference=query.fixed_reference,
        seed=query.seed,
    )
    if not inputs:
        analysis = compare_sensitivity(sensitivity_rows(*baseline), {}, **contrast_options)
    for label, alternative in inputs.items():
        before, after, basis, alignment = align_sensitivity(baseline, alternative)
        try:
            analysis = compare_sensitivity(
                before,
                {label: after},
                **contrast_options,
            )
        except ValueError as exc:
            raise InvalidInputError(str(exc)) from exc
        comparison = alternatives[label] = analysis["alternatives"][label]
        members = {**comparison.pop("support"), **alignment}
        if basis:
            comparison["pairing_alignment"] = basis
        details[label] = members
        comparison["support_counts"] = {status: len(keys) for status, keys in members.items()}
    if query.within:
        analysis["within"] = within
        for label, rows in strata_details.items():
            details.setdefault(label, {})["within"] = rows
    analysis["alternatives"] = alternatives
    return {
        "question": query.question,
        **({"comparison": planned_target} if planned_target else {}),
        "method_references": method_references(
            *(["bootstrap"] if query.bootstrap_replicates and inputs else []),
            *(["direct-standardization"] if query.within else []),
            *(
                ["unit-weighting"]
                if any(s["weighting"] == "equal_language" for s in selections.values())
                else []
            ),
            *(
                ["within-group-weighting"]
                if any(s["weighting"] == "equal_language_within_group" for s in selections.values())
                else []
            ),
        ),
        "target": measure,
        "grouping": groups,
        "baseline_label": query.baseline.label,
        "samples": selections,
        **analysis,
        "details": details,
    }


def masked_prediction(service, owner, study, args):
    query = MaskingRequest.model_validate(args)
    data = read_sample_validation_data(
        service, owner, study, sample_ref=query.sample_ref, scenario_ref=query.scenario_ref
    )
    target = resolve_column(data, query.target_column)
    predictors = [resolve_column(data, ref) for ref in query.predictor_columns]
    if len({data.columns[k]["measurement_id"] for k in predictors}) != len(predictors):
        raise InvalidInputError("Select each auxiliary measurement once.")
    from .prediction_frames import observation_endpoints

    rows = masking_rows(data, target, predictors)
    try:
        analysis = compare_masked_predictions(
            rows,
            target_kind=_kind(data, target),
            predictor_kinds={k: _kind(data, k) for k in predictors},
            within_group_key=query.within_group_key,
            seed=query.seed,
            include_neighbors=False,
            endpoints=observation_endpoints(data, target),
        )
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    details = {"missing_target_unit_ids": analysis.pop("missing_target_unit_ids")}
    for name, protocol in analysis["protocols"].items():
        details[name] = {
            key: protocol.pop(key) for key in ("folds", "excluded_unknown_group_unit_ids")
        }
    # Keep one locator per original, independently of how often the observation was masked.
    observations = {}
    for row in data.rows:
        identity = row["observation_keys"][target]
        if identity in observations:
            continue
        original = row["lineage"][target]
        observations[identity] = {
            key: original.get(key)
            for key in (
                "object_key",
                "label",
                "glottocode",
                "observation_id",
                "location",
                "uploaded_file",
                "execution_ref",
            )
            if original.get(key) is not None
        }
    details["target_observations"] = observations
    return {
        "source": _source(data),
        "method_references": method_references(
            "blocked-validation",
            "prediction-leakage",
            "mixed-distance",
            *(["probability-score"] if _kind(data, target) == "categorical" else []),
        ),
        "evaluation_population": "known target observations in the frozen jointly usable sample",
        "evaluation_scope": "Fixed profiles. Check shared endpoints for transfer claims. "
        "An outcome-informed nomination is exploratory.",
        "classification": {
            "family": "frozen Glottolog family root",
            "area": "frozen area of the target endpoint",
        },
        "methods": {
            "baseline": "training category frequencies or numeric median",
            "informative": "nearest training profiles, including distance ties",
            "scoring": "equal weight per held-out original target observation",
        },
        "target": _measure(data, target),
        "predictors": [_measure(data, k) for k in predictors],
        **analysis,
        "details": details,
    }
