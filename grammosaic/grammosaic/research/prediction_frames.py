"""Auditable original-unit projections for diagnostics, validation and completion."""

from __future__ import annotations

from collections import defaultdict

from research_methods.auxiliary_support import profile_support

from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.errors import InvalidInputError

from .imputation_population import read_imputation_population
from .sample_validation_data import (
    masking_rows,
    read_sample_validation_data,
    resolve_column,
    source_work_keys,
)


def _only(keys):
    identifiable = set(keys) - {None}
    return next(iter(identifiable)) if len(identifiable) == 1 else None


def eligibility_rows(pop):
    """Resolve language aliases from actual accepted links, never a guessed nearest language."""
    for observation, unit in zip(pop.rows, pop.details["units"], strict=True):
        grain = pop.columns[pop.target]["unit"]
        languages = observation["linked_languages"]
        yield dict(
            unit_id=observation["unit_id"],
            object_key=unit["object_key"],
            label=unit.get("label"),
            language=unit["object_key"] if grain == LANGUAGE else _only(languages),
            society=unit["object_key"] if grain == SOCIETY else None,
            linked_languages=languages,
            source_works=observation["source_works"],
            family=observation["family"],
            area=observation["area"],
            target=observation["target"],
            **observation["predictors"],
        )


def support_for(pop):
    rows = [dict(unit_id=r["unit_id"], target=r["target"], **r["predictors"]) for r in pop.rows]
    kinds = {
        k: "numeric" if pop.columns[k]["kind"] == "continuous" else "categorical"
        for k in pop.predictors
    }
    return profile_support(rows, unit="unit_id", target="target", kinds=kinds)


def _measurements(data, target, predictors):
    return {
        k: {
            key: data.columns[k].get(key)
            for key in ("name", "measurement_id", "unit", "kind", "definition", "categories")
        }
        for k in [target, *predictors]
    }


def _holdout_links(service, owner, study, pop, rows, current, trials):
    """Union only validation links. Unknown coverage on any arm stays unresolved."""
    fields = ("linked_languages", "source_works")
    units = {r["unit_id"]: r for r in rows}
    common = {k: {f: set(r[f] or []) for f in fields} for k, r in units.items()}
    for ref in [None, *trials]:
        if ref == current:
            continue
        arm = read_imputation_population(
            service,
            owner,
            study,
            sample_ref=pop.sample_ref,
            scenario_ref=ref,
            target_column=pop.target,
            predictor_columns=pop.predictors,
        )
        if len(arm.rows) != len(units):
            raise InvalidInputError("Pairing trials must use the same original target population.")
        for other in arm.rows:
            k = other["unit_id"]
            if k not in units or units[k]["target"] != other["target"]:
                raise InvalidInputError("Pairing trials must use the same original measurements.")
            for field in fields:
                if not other[field]:
                    common[k][field].clear()
                elif common[k][field]:
                    common[k][field].update(other[field])
    for k, observation in units.items():
        observation["holdout_links"] = {f: sorted(ids) for f, ids in common[k].items()}


def prediction_frame(service, owner, study, request):
    """A workbench file. Its expanded provenance stays on the host during masked runs."""
    sample_ref = request.sample_ref
    if request.population == "eligible":
        pop = read_imputation_population(
            service,
            owner,
            study,
            sample_ref=sample_ref,
            target_column=request.target_column,
            predictor_columns=request.predictor_columns,
            scenario_ref=request.scenario_ref,
        )
        sample_ref = pop.sample_ref
        rows = list(eligibility_rows(pop))
        if request.isolate_with:
            trials = sorted(
                set(request.isolate_with)
                | ({request.scenario_ref} if request.scenario_ref else set())
            )
            _holdout_links(service, owner, study, pop, rows, request.scenario_ref, trials)
        data, target, predictors = pop, pop.target, pop.predictors
        audit = dict(
            summary=pop.summary,
            exclusions=[
                {
                    k: x.get(k)
                    for k in ("unit_id", "object_key", "status", "reasons", "applicability")
                }
                for x in pop.details["excluded_targets"]
            ],
            statuses=[
                dict(
                    unit_id=u["unit_id"],
                    target=u["status"],
                    applicability=u["applicability"],
                    reasons=u["reasons"],
                    predictors={k: a["status"] for k, a in u["auxiliary"].items()},
                )
                for u in pop.details["units"]
            ],
        )
    else:
        data = read_sample_validation_data(
            service, owner, study, sample_ref=sample_ref, scenario_ref=request.scenario_ref
        )
        sample_ref = data.sample_ref
        target = resolve_column(data, request.target_column)
        predictors = [resolve_column(data, k) for k in request.predictor_columns]
        if len(set(predictors)) != len(predictors):
            raise InvalidInputError("Select distinct predictor columns.")
        original = masking_rows(data, target, predictors)
        keys = defaultdict(list)
        for row in data.rows:
            keys[row["observation_keys"][target]].append(row)
        rows = []
        for obs in original:
            unit = obs["unit_id"]
            members = keys[unit]
            rows.append(
                dict(
                    unit_id=unit,
                    label=_only(r["lineage"][target].get("label") for r in members),
                    object_key=_only(r["object_keys"][target] for r in members),
                    language=_only(r["language_id"] for r in members),
                    society=_only(r["society_id"] for r in members),
                    linked_languages=sorted(
                        {r["language_id"] for r in members if r["language_id"]}
                    ),
                    source_works=source_work_keys(
                        r["lineage"].get(col) for r in members for col in (target, *predictors)
                    ),
                    family=obs["family"],
                    area=obs["area"],
                    target=obs["target"],
                    **obs["predictors"],
                )
            )
        audit = dict(
            summary={"complete_sample_members": len(data.rows), "original_units": len(original)}
        )
    provenance = dict(
        sample_ref=sample_ref,
        scenario_ref=request.scenario_ref,
        read_assets_id=data.read_assets_id,
        target_column=target,
        target_name=data.columns[target]["name"],
        predictor_columns=predictors,
        population=request.population,
        unit=data.columns[target]["unit"],
        target_key="target",
        unit_key="unit_id",
    )
    if request.isolate_with:
        provenance["isolate_with"] = trials
        audit["shared_holdout_support"] = {
            key: sum(r["target"] is not None and bool(r["holdout_links"][key]) for r in rows)
            for key in ("linked_languages", "source_works")
        }
    return dict(
        **provenance, rows=rows, measurements=_measurements(data, target, predictors), audit=audit
    ), provenance


def observation_endpoints(data, target):
    """One original target can occur in several matched rows."""
    result = {}
    for axis, field in (("language", "language_id"), ("society", "society_id")):
        links = defaultdict(set)
        for r in data.rows:
            if r[field]:
                links[r["observation_keys"][target]].add(r[field])
        result[axis] = {key: tuple(sorted(values)) for key, values in links.items()}
    return result
