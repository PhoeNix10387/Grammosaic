"""Hold outcome and orientation constant while changing support and aggregation."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator
from research_methods.robustness import group_contrasts

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model

from .sample_validation_data import sensitivity_rows


class StrataComparison(Model):
    by: list[Literal["family_root", "language_area", "society_area"]] = Field(min_length=1)
    minimum: int = Field(
        default=1, ge=1, description="Minimum number of distinct observation pairs per stratum."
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


def compare_strata(query, inputs, statistic):
    by = query.within.by
    if not query.contrast:
        raise InvalidInputError("Supply the reference and comparison codes for the groups.")
    results, details = {}, {}
    masses = None
    options = dict(
        strata=by,
        contrast=(query.contrast.reference, query.contrast.comparison),
        statistic=statistic,
        category=query.category,
        minimum=query.within.minimum,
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
        if weight == "equal_language":
            # Excluding one pairing can change a retained language's total.
            # Compare old and reallocated mass on exactly the retained rows.
            counts = Counter(rows[i]["language_id"] for i in supported)
            used = set(supported)
            adjusted = [
                dict(row, weight=1 / counts[row["language_id"]]) if i in used else row
                for i, row in enumerate(rows)
            ]
            allocated = run(query.within.weighting, adjusted)
        else:
            allocated = result
        recalculated = allocated["pooled"]["estimate"]
        if masses is None:
            masses = {g["stratum"]: g["mass"] for g in result["groups"] if g["mass"] > 0}
        locked = run(masses, rows) if masses else None
        details[label] = {
            "observations": [
                dict(
                    unit=r["unit_key"],
                    language=r["language_id"],
                    source=r["observation"],
                    weight=r["weight"],
                    arm=r["group"],
                    value=r["value"],
                )
                for r in rows
            ],
            "strata": [dict(g, stratum=list(g["stratum"])) for g in result["groups"]],
            "unknown": result["unknown_rows"],
            "retained": supported,
            "missing_baseline_strata": [list(key) for key in locked["missing_strata"]]
            if locked
            else [],
        }
        results[label] = dict(
            all_pooled=original,
            retained_pooled=selected,
            retained_sides=result["pooled"]["groups"],
            counts=dict(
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
        if weight == "equal_language":
            results[label]["redistributed_path"] = dict(
                retained_pooled=recalculated,
                within_supported=allocated["estimate"],
                reallocation=_delta(selected, recalculated),
                aggregation=_delta(recalculated, allocated["estimate"]),
            )
    return {
        **query.within.model_dump(),
        "baseline_label": query.baseline.label,
        "fixed_strata_count": len(masses),
        "estimates": results,
    }, details
