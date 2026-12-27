"""Hold outcome and orientation constant while changing support and aggregation."""

from typing import Literal

from pydantic import Field, model_validator
from research_methods.robustness import group_contrasts

from grammosaic.data.exploration.sampling import allocate_rows
from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model

from .sample_validation_data import sensitivity_rows


class StrataComparison(Model):
    by: list[Literal["family_root", "language_area", "society_area"]] = Field(min_length=1)
    minimum: int = Field(
        default=1,
        ge=1,
        strict=True,
        description="Minimum distinct original outcome observations per side in each stratum.",
    )
    require_disjoint: bool = Field(
        default=True,
        strict=True,
        description="Require that both sides can reach the minimum simultaneously without "
        "sharing an outcome observation. False permits reuse across sides. Eligible strata "
        "retain all contributing rows in either case.",
    )
    weighting: Literal["equal", "size"] = Field(
        default="equal",
        description="Weight supported baseline groups equally or by contributing rows.",
    )

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.by)) != len(self.by):
            raise ValueError("Choose each stratification variable once.")
        return self


def _axis(data, target, group):
    for row, original in zip(sensitivity_rows(data, target, group), data.rows, strict=True):
        yield {
            **row,
            "family_root": original["family"],
            "language_area": original["language_area"],
            "society_area": original["society_area"],
            "observation": original["observation_keys"][target],
        }


def _delta(a, b):
    return b - a if a is not None and b is not None else None


def _location(record):
    """Retain the frozen source addresses, including inputs of a recoded group."""
    fields = ("object_key", "observation_id", "location", "measurement_id")
    entry = {k: record[k] for k in fields if record.get(k) is not None}
    if record.get("inputs"):
        entry["inputs"] = [
            {k: item[k] for k in fields if item.get(k) is not None} for item in record["inputs"]
        ]
    return entry


def _exclusions(result):
    excluded = {
        reason: {"rows": positions, "strata": []}
        for reason, positions in result["excluded_rows"].items()
        if positions
    }
    for i, group in enumerate(result["groups"]):
        if reason := group["exclusion_reason"]:
            excluded.setdefault(reason, {"rows": [], "strata": []})["strata"].append(i)
    return excluded


def compare_strata(query, inputs, statistic, *, category, contrast, empty_string_is_category):
    by = query.within.by
    if not query.contrast:
        raise InvalidInputError("Supply the reference and comparison codes for the groups.")
    results, details = {}, {}
    masses = None
    options = dict(
        strata=by,
        contrast=contrast,
        statistic=statistic,
        category=category,
        empty_string_is_category=empty_string_is_category,
        minimum=query.within.minimum,
        require_disjoint=query.within.require_disjoint,
        observation="observation",
    )
    for label, (data, target, group) in inputs.items():
        if (
            "society_area" in by
            and data.unit == "original_language"
            or any(d in by for d in ("family_root", "language_area"))
            and data.unit == "original_society"
        ):
            raise InvalidInputError("Choose a grouping on an endpoint in the sample.")
        rows = list(_axis(data, target, group))

        def run(weighting, source):
            try:
                return group_contrasts(source, weighting=weighting, **options)
            except (ValueError, KeyError) as error:
                raise InvalidInputError(str(error)) from error

        result = run(query.within.weighting, rows)
        supported = result["rows"]
        original = result["all"]["estimate"]
        selected = result["pooled"]["estimate"]
        weight = data.membership["weighting"]
        allocated, redistributed = None, {}
        if weight in {"equal_language", "equal_language_within_group"}:
            # Reallocate on the retained members only, keeping the original group convention.
            adjusted = allocate_rows(rows, weight, positions=supported)
            allocated = run(query.within.weighting, adjusted)
            redistributed = {
                i: member["weight"]
                for i, member in zip(adjusted["rows"], adjusted["members"], strict=True)
            }
        if masses is None:
            masses = {g["stratum"]: g["mass"] for g in result["groups"] if g["mass"] > 0}
        locked = run(masses, rows) if masses else None
        exclusions = _exclusions(result)
        details[label] = {
            "observations": [
                dict(
                    position=i,
                    unit=r["unit_key"],
                    language=r["language_id"],
                    source=r["observation"],
                    weight=r["weight"],
                    **({"redistributed_weight": redistributed[i]} if i in redistributed else {}),
                    arm=r["group"],
                    value=r["value"],
                    origins={
                        column: _location(record)
                        for column in (target, group)
                        if (record := data.rows[i].get("lineage", {}).get(column))
                    },
                )
                for i, r in enumerate(rows)
            ],
            "strata": [dict(g, stratum=list(g["stratum"])) for g in result["groups"]],
            "exclusions": exclusions,
            "unknown": result["unknown_rows"],
            "retained": supported,
            "retained_sides": result["pooled"]["groups"],
            "missing_baseline_strata": [list(key) for key in locked["missing_strata"]]
            if locked
            else [],
        }
        results[label] = dict(
            all_pooled=original,
            retained_pooled=selected,
            retained_sides=[
                {k: v for k, v in side.items() if k not in {"rows", "event_rows"}}
                for side in result["pooled"]["groups"]
            ],
            excluded_by_reason={
                reason: {k: len(ids) for k, ids in detail.items()}
                for reason, detail in exclusions.items()
            },
            counts=dict(
                frame=len(rows),
                all=sum(g["contributing_units"] for g in result["all"]["groups"]),
                retained=len(supported),
                languages=len(
                    {rows[i]["language_id"] for i in supported if rows[i]["language_id"]}
                ),
                known_strata=len(result["groups"]),
                unknown_stratum_rows=len(result["unknown_rows"]),
                supported_strata=sum(g["mass"] > 0 for g in result["groups"]),
            ),
            within_supported=result["estimate"],
            within_baseline_strata=locked["estimate"] if locked else None,
            missing_baseline_strata=len(locked["missing_strata"]) if locked else None,
            observed_path=dict(
                membership=_delta(original, selected),
                aggregation_at_original_weights=_delta(selected, result["estimate"]),
            ),
        )
        if allocated is not None:
            recalculated = allocated["pooled"]["estimate"]
            results[label]["redistributed_path"] = dict(
                weighting=weight,
                retained_pooled=recalculated,
                within_supported=allocated["estimate"],
                reallocation=_delta(selected, recalculated),
                aggregation=_delta(recalculated, allocated["estimate"]),
            )
    return {
        **query.within.model_dump(),
        "support_unit": "original_outcome_observation",
        "direction": "comparison_minus_reference",
        "baseline_label": query.baseline.label,
        "fixed_strata_count": len(masses),
        "estimates": results,
    }, details
