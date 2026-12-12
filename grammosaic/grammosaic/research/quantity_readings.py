"""Scientific meaning and numbers at a cited location in a frozen model read."""

import re
from typing import Literal

from pydantic import JsonValue

from grammosaic.platform.contracts import Model


class CitedQuantity(Model):
    reference: str
    kind: Literal[
        "paired_elpd_difference",
        "held_out_score_difference",
        "category_probability",
        "category_probability_difference",
    ]
    values: dict[str, float | None]
    semantics: dict[str, JsonValue]
    context: dict[str, JsonValue]

    def select_value(self, field):
        semantics = dict(self.semantics)
        if self.kind in {"category_probability", "category_probability_difference"}:
            others = semantics.pop("other_statistics", {})
            semantics.pop("point_statistic", None)
            semantics["selected_statistic"] = others.get(
                field, semantics.get("selected_statistic", field)
            )
            interval = semantics.get("interval") or {}
            if field not in (interval.get("lower_field"), interval.get("upper_field")):
                semantics.pop("interval", None)
        return self.model_copy(
            update={"values": {field: self.values[field]}, "semantics": semantics}
        )


def _category(reference, scientific, row, field, handle):
    saved = scientific.get("quantity_semantics") or {}
    difference = "from_code_id" in row
    kind = "category_probability_difference" if difference else "category_probability"
    meaning = saved.get(kind)
    posterior = saved.get("posterior_summary")
    if not meaning or not posterior:
        return None
    values = row.get("posterior")
    if not values:
        return None
    if field and field not in values:
        return None
    frozen = scientific.get("input") or {}
    variable = row["variable_id"]
    term = next((t for t in frozen.get("terms", []) if t["variable_id"] == variable), {})
    labels = {level["code_id"]: level.get("label") for level in term.get("levels", [])}
    outcome = frozen.get("outcome", {})
    projection = (scientific.get("category_probabilities") or {}).get("result") or {}
    context = {
        "input_id": projection.get("input_id") or frozen.get("input_id"),
        "result_handle": handle,
        "content_result_id": projection.get("result_id") or scientific.get("result_id"),
        "variable_id": variable,
        "outcome": {
            **{k: outcome[k] for k in ("variable_id", "name") if k in outcome},
            "event": {
                k: v
                for k, v in (outcome.get("event") or {}).items()
                if k in ("code_id", "label", "definition")
            }
            if isinstance(outcome.get("event"), dict)
            else outcome.get("event"),
        },
        "languages": frozen.get("sample", {}).get("languages"),
    }
    for key in ("from_code_id", "to_code_id") if difference else ("code_id",):
        code = row[key]
        context[key] = code
        context[key.replace("code_id", "label")] = labels.get(code) or code
    reading = CitedQuantity(
        reference=reference,
        kind=kind,
        values=values,
        semantics={
            **{
                k: v
                for k, v in meaning.items()
                if k not in {"collection_pointer", "identity_fields", "posterior_field"}
            },
            **{
                k: posterior[k]
                for k in ("point_statistic", "other_statistics", "interval")
                if k in posterior
            },
        },
        context=context,
    )
    return reading.select_value(field) if field else reading


def _comparison_context(owned, score, row=None):
    context = {side: owned[side] for side in ("left", "right") if side in owned}
    designs, flagged = {}, {}
    for side, member in (("left", "old"), ("right", "new")):
        endpoint = score.get(member) or {}
        frozen = endpoint.get("input") or {}
        terms = frozen.get("terms", (frozen.get("specification") or {}).get("terms"))
        if terms is not None:
            names = {m["variable_id"]: m["name"] for m in frozen.get("measurements", [])}
            designs[side] = [
                term.get("label")
                or term.get("name")
                or names.get(term["variable_id"])
                or term["variable_id"]
                for term in terms
            ]
        diagnostics = (endpoint.get("loo") or {}).get("result") or {}
        if row is None:
            if count := diagnostics.get("bad_pareto_k_count"):
                flagged[side] = count
        else:
            # A warning on another held-out language does not apply to this point.
            threshold = diagnostics.get("pareto_k_threshold")
            key = member + "_pareto_k"
            if threshold is not None and key in row and (row[key] is None or row[key] >= threshold):
                flagged[side] = 1
    if designs:
        context["predictors"] = designs
    if flagged:
        context["unreliable_holdouts"] = flagged
    return context


def cited_quantities(reference, artifact, pointer):
    """Read the selected quantities only. A whole fit does not cite every plotted point."""
    tool = artifact.get("tool")
    owned = (artifact.get("data") or {}).get("value") or {}
    if not isinstance(owned, dict):
        return []
    if tool in {"research.record.read", "research.record.save"}:
        readings = owned.get("quantity_readings") or []
        if pointer in {
            "",
            "/data",
            "/data/value",
            "/data/value/quantity_readings",
            "/data/value/content",
            "/data/value/summary",
        }:
            return [CitedQuantity.model_validate(q) for q in readings]
        match = re.fullmatch(
            r"/data/value/quantity_readings/(0|[1-9][0-9]*)(?:/values(?:/([^/]+))?)?", pointer
        )
        if match and int(match[1]) < len(readings):
            reading = CitedQuantity.model_validate(readings[int(match[1])])
            if match[2] is None:
                return [reading]
            if match[2] in reading.values:
                return [reading.select_value(match[2])]
        return []
    if tool == "analysis.model_comparison":
        score = owned.get("value") or {}
        if not score.get("score_semantics") or not score.get("comparable"):
            return []
        point = re.fullmatch(
            r"/data/value/value/pointwise/(0|[1-9][0-9]*)(?:/elpd_new_minus_old)?", pointer
        )
        if point and int(point[1]) < len(score.get("pointwise", [])):
            row = score["pointwise"][int(point[1])]
            meaning = score["score_semantics"]
            return [
                CitedQuantity(
                    reference=reference,
                    kind="held_out_score_difference",
                    values={"elpd_new_minus_old": row["elpd_new_minus_old"]},
                    semantics={k: meaning[k] for k in ("unit", "observation_unit", "direction")},
                    context={
                        **_comparison_context(owned, score, row),
                        "object_key": row.get("language_object_key", row.get("observation_key")),
                    },
                )
            ]
        keys = ("elpd_new_minus_old", "paired_se")
        if pointer in {"", "/data", "/data/value", "/data/value/value"}:
            selected = keys
        elif pointer in {"/data/value/value/" + key for key in keys}:
            selected = (pointer.rsplit("/", 1)[1],)
        else:
            return []
        return [
            CitedQuantity(
                reference=reference,
                kind="paired_elpd_difference",
                values={key: score[key] for key in selected},
                semantics=score["score_semantics"],
                context=_comparison_context(owned, score),
            )
        ]
    if tool == "workspace.reference" and owned.get("kind") == "result":
        result = owned.get("value") or {}
        scientific, handle = result.get("value") or {}, result.get("id")
        prefix = "/data/value/category_differences"
        if pointer in {"", "/data", "/data/value", prefix}:
            rows = owned.get("category_differences") or []
            return [q for row in rows if (q := _category(reference, scientific, row, None, handle))]
        if pointer.startswith(prefix + "/"):
            path = pointer[len(prefix) :]
            rows = owned.get("category_differences") or []
        else:
            pointer = pointer.removeprefix("/data/value/value/value")
            return _result_location(reference, scientific, handle, pointer)
    elif tool == "analysis.result":
        handle = (artifact["data"].get("binding") or {}).get("analysis_result")
        return _result_location(reference, owned, handle, pointer.removeprefix("/data/value"))
    else:
        return []
    return _row_location(reference, scientific, handle, rows, path)


def _result_location(reference, scientific, handle, pointer):
    prefix = "/category_probabilities/result/"
    if not pointer.startswith(prefix):
        return []
    collection, sep, tail = pointer[len(prefix) :].partition("/")
    if not sep or collection not in {"categories", "differences"}:
        return []
    rows = ((scientific.get("category_probabilities") or {}).get("result") or {}).get(
        collection, []
    )
    return _row_location(reference, scientific, handle, rows, "/" + tail)


def _row_location(reference, scientific, handle, rows, path):
    match = re.fullmatch(r"/(0|[1-9][0-9]*)(?:/posterior(?:/(mean|median|sd|q025|q975))?)?", path)
    if not match or int(match[1]) >= len(rows):
        return []
    q = _category(reference, scientific, rows[int(match[1])], match[2], handle)
    return [q] if q else []
