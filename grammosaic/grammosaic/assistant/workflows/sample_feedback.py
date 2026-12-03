"""Measurement discovery, adopted meanings and descriptive sample feedback."""

from .analysis_evidence import evidence_read


def candidate_card_summary(card):
    """Source metadata for triage; operational definitions stay at the original card."""
    if "variable_id" in card and "parameter" not in card:
        # The normalized descriptor already contains exactly the issued source facts.
        return dict(card)

    from grammosaic.data.variables.definitions import measurement_semantics

    parameter = card["parameter"]
    documentation = card.get("documentation", {})
    return {
        **{
            key: card[key]
            for key in (
                "database",
                "source_snapshot",
                "source_table",
                "unit_of_record",
                "field_role",
            )
            if key in card
        },
        "title": parameter.get("Name"),
        "source_scale": measurement_semantics(card)["source_scale"],
        "definition_status": documentation.get("definition_status"),
        "code_count": len(card["codes"]) if "codes" in card else None,
        **({"warnings": documentation["warnings"]} if documentation.get("warnings") else {}),
    }


def candidate_definition_summaries(items, items_ref, *, directory=False):
    summaries = []
    for index, item in enumerate(items):
        definition = item["definition"]
        shown = {
            key: definition[key]
            for key in (
                "id",
                "name",
                "definition",
                "object_kind",
                "observation_unit",
                "value_domain",
            )
            if key in definition
        }
        if directory:
            summaries.append(
                {
                    "measurement": item["measurement"],
                    "definition": {
                        k: shown[k]
                        for k in ("id", "name", "object_kind", "observation_unit")
                        if k in shown
                    },
                    "definition_ref": items_ref + f"/{index}",
                }
            )
            continue
        domain = shown.get("value_domain")
        if isinstance(domain, dict) and isinstance(domain.get("categories"), list):
            shown["value_domain"] = {
                **domain,
                "categories": [
                    {key: value for key, value in category.items() if key != "evidence"}
                    for category in domain["categories"]
                ],
            }
        summaries.append(
            {
                "measurement": item["measurement"],
                "definition": shown,
                **(
                    {
                        "source_directory_read": {
                            "tool": "variables.source",
                            "arguments": {"ids": [item["measurement"]["id"]]},
                        }
                    }
                    if not shown.get("definition")
                    else {}
                ),
                "interpretations": [
                    {
                        k: v
                        for k, v in reading.items()
                        if k not in {"evidence", "measurement", "research_id"}
                    }
                    for reading in item.get("interpretations", [])
                ],
                "definition_ref": items_ref + f"/{index}",
            }
        )
    return summaries


def candidate_card_view(item, reference, *, card_reference=None):
    """Field definitions/codes once; full source chapters remain at their saved locations."""
    card = item["card"]
    if "variable_id" in card and "parameter" not in card:
        return {
            **item,
            "card": dict(card),
            "reading_note": "Source variable metadata and codes are visible. This remains a "
            "search descriptor; use variables.read for the measurement definition and "
            "its source evidence. Read source documents for full chapters when needed.",
        }
    card_reference = card_reference or reference + "/card"
    context = dict(card.get("context", {}))
    if "chapter_text" in context:
        context.pop("chapter_text")
        context["chapter_read"] = card_reference + "/context/chapter_text"
    if isinstance(context.get("wiki"), dict) and "text" in context["wiki"]:
        context["wiki"] = {key: value for key, value in context["wiki"].items() if key != "text"}
        context["wiki"]["text_read"] = card_reference + "/context/wiki/text"
    return {
        **item,
        "card": {**card, "context": context},
        "semantics": {
            key: value for key, value in item.get("semantics", {}).items() if key != "codes"
        },
        "reading_note": "Original field definition and codes are visible; full chapter/wiki "
        "bodies are not expanded. For a source without a field definition, the title and "
        "code descriptions are the visible facts, not a full operational definition. "
        "Use the chapter_read/text_read with evidence.result when needed. Do not infer "
        "exceptions, coverage or author claims from an unexpanded chapter.",
    }


def exploration_column(variable, reference):
    """Keep column meaning and counts; locate full scientific declarations once."""
    deferred = {
        "definition",
        "measurement",
        "object_binding",
        "interpretation",
        "adopted_interpretations",
    }
    view = {key: value for key, value in variable.items() if key not in deferred}
    view["column_read"] = evidence_read(reference)
    if "source_code_counts" in variable:
        view["source_code_counts_read"] = evidence_read(reference + "/source_code_counts")
    for field in ("measurement", "object_binding", "interpretation", "adopted_interpretations"):
        if variable.get(field) is not None:
            view[field + "_read"] = evidence_read(reference + "/" + field)
    measurement = variable.get("measurement")
    if measurement:
        view["measurement"] = {
            key: item
            for key, item in measurement.items()
            if key not in {"definition", "evidence", "bindings", "derivation"}
        }
        domain = measurement.get("value_domain") or {}
        view["measurement"]["value_domain"] = {
            **domain,
            "categories": [
                {key: item for key, item in category.items() if key != "evidence"}
                for category in domain.get("categories", [])
            ],
        }
    # Interpretations are ordered declarations. Keep their scientific statements
    # and limitations, but show each effective category rule only once, after
    # later adopted declarations have replaced earlier rules for that JSON code.
    import json

    interpretations = []
    default = variable.get("interpretation")
    adopted = variable.get("adopted_interpretations") or []
    if default and default not in adopted:
        interpretations.append(default)
    interpretations.extend(adopted)
    rules = {}
    view["interpretation_summary"] = []
    for interpretation in interpretations:
        view["interpretation_summary"].append(
            {
                key: item
                for key, item in interpretation.items()
                if key not in {"evidence", "category_rules", "author", "research_id"}
                and item is not None
            }
        )
        for rule in interpretation.get("category_rules", []):
            rules[json.dumps(rule["code"], sort_keys=True)] = {
                key: item for key, item in rule.items() if key != "evidence" and item is not None
            }
    view["effective_category_rules"] = list(rules.values())
    return view


def sample_comparison_feedback(result, data, value):
    view = dict(value)
    base = result["result_ref"] + "#/data/value"
    for side in ("left", "right"):
        if isinstance(value.get(side), dict) and "columns" in value[side]:
            view[side] = {
                **value[side],
                "columns": [
                    exploration_column(column, base + f"/{side}/columns/{index}")
                    for index, column in enumerate(value[side]["columns"])
                ],
            }
    return {
        **result,
        "data": {**data, "value": view},
        "projection": "sample_comparison",
        "reading_note": "Each side retains its adopted column meanings, scope, coverage "
        "and sample counts. Effective category rules apply later adopted declarations "
        "after the source reading; actual value validity is reported in counts and reasons. "
        "Full definitions, provenance and interpretation "
        "declarations are saved at each column's detail reads; column_read retrieves "
        "the complete original column. Comparison counts, weights and differences "
        "retain their original counting basis.",
    }


def exploration_feedback(result, data, value):
    from copy import deepcopy

    view = deepcopy(value)
    details = {}
    descriptive = view["descriptive"]
    for parent, field, pointer in (
        (view, "observations", "/observations"),
        (view.get("topology"), "roots", "/topology/roots"),
        (descriptive, "sample_sites", "/descriptive/sample_sites"),
        (descriptive, "common_member_keys", "/descriptive/common_member_keys"),
        (descriptive.get("pair"), "points", "/descriptive/pair/points"),
    ):
        if parent is not None and field in parent:
            rows = parent.pop(field)
            details[pointer] = {
                "records": len(rows),
                "tool": "evidence.result",
                "arguments": {"result_ref": result["result_ref"] + "#/data/value" + pointer},
            }
    base = result["result_ref"] + "#/data/value"
    if "variables" in value:
        view["variables"] = [
            exploration_column(variable, base + f"/variables/{i}")
            for i, variable in enumerate(value["variables"])
        ]
    if len(view.get("variables", [])) > 1:
        for column in view["variables"]:
            column.pop("source_code_counts", None)
        for index, distribution in enumerate(descriptive.get("variables", [])):
            for field in ("categories", "histogram"):
                if distribution.get(field):
                    distribution.pop(field)
                    distribution[field + "_read"] = evidence_read(
                        base + f"/descriptive/variables/{index}/{field}"
                    )
    if "cells" in (descriptive.get("pair") or {}):
        pointer = "/descriptive/pair/cells"
        details[pointer] = {
            "records": len(descriptive["pair"]["cells"]),
            **evidence_read(base + pointer),
        }
    # Composition rows enumerate the joint sample, not candidate availability.
    # Keep its extent and counting weights visible without repeating every
    # named family and Area. Explicit list reads remain exact saved evidence.
    for field, group_key in (("family_composition", "root"), ("area_composition", "area")):
        if field not in descriptive:
            continue
        rows = descriptive.pop(field)
        pointer = "/descriptive/" + field
        read = {"records": len(rows), **evidence_read(base + pointer)}
        details[pointer] = read
        named = [row for row in rows if row.get(group_key) is not None]
        unassigned = [row for row in rows if row.get(group_key) is None]
        summary = {
            "groups": len(rows),
            "named_groups": len(named),
            "named_units": sum(row["units"] for row in named),
            "unassigned_units": sum(row["units"] for row in unassigned),
            "rows_read": read,
        }
        units = sum(row["units"] for row in rows)
        largest_units = max((row["units"] for row in named), default=0)
        summary["largest_named_group_units"] = largest_units
        summary["largest_named_group_unit_share"] = largest_units / units if units else None
        if all("weight" in row for row in rows):
            summary["named_weight"] = sum(row["weight"] for row in named)
            summary["unassigned_weight"] = sum(row["weight"] for row in unassigned)
            weight = sum(row["weight"] for row in rows)
            largest_weight = max((row["weight"] for row in named), default=0)
            summary["largest_named_group_weight"] = largest_weight
            summary["largest_named_group_weight_share"] = (
                largest_weight / weight if weight else None
            )
        descriptive[field + "_summary"] = summary
    # Overall missing patterns and category counts remain visible. Per-group
    # missingness cells are a separate reading from common-sample composition.
    for i, dimension in enumerate(descriptive.get("grouped_coverage", [])):
        if "rows" not in dimension:
            continue
        rows = dimension.pop("rows")
        pointer = f"/descriptive/grouped_coverage/{i}/rows"
        read = {
            "tool": "evidence.result",
            "arguments": {"result_ref": result["result_ref"] + "#/data/value" + pointer},
        }
        dimension["groups"] = len(rows)
        dimension["named_groups_with_common_units"] = sum(
            row["key"] is not None and row["common_count"] > 0 for row in rows
        )
        dimension["unassigned_common_units"] = sum(
            row["common_count"] for row in rows if row["key"] is None
        )
        dimension["rows_read"] = read
        details[pointer] = read
    return {
        **result,
        "data": {**data, "value": view},
        "projection": "descriptive_statistics",
        "detail_reads": details,
        "reading_note": "descriptive.sample_column_ids identifies the adopted columns required "
        "for this common descriptive sample; sample_variables retains source measurement IDs. "
        "Column summaries retain category labels, effective category rules and interpretation "
        "statements and limitations; later adopted rules replace earlier declarations for "
        "the same code; actual value validity is reported in counts and reasons. "
        "Joint readings link to marginal frequencies and histograms. Full definitions and interpretations remain "
        "at each column's detail reads; column_read retrieves the exact original column. "
        "Use column_id to distinguish readings and original object keys to count samples. "
        "pair.cells retains category numerators "
        "(weight) and row/column proportions. descriptive.basis, common_units and "
        "contribution_count state its units. family_composition_summary and "
        "area_composition_summary describe named and unassigned joint-sample membership "
        "and weights; largest named group shares divide by all composition units or weights, "
        "including unassigned, and unit and weight maxima may refer to different groups. "
        "rows_read retrieves every saved composition row. Family units count "
        "original languages when language columns are present, otherwise original societies; "
        "Area units count original societies. These are distinct from candidate availability "
        "in grouped_coverage. common_language_categories, when present, counts "
        "the saved codes once per original language in this joint sample and summarizes "
        "whether multiple observed codes coexist within named families. This is descriptive "
        "support, independent of any model event coding. If further within-family checks "
        "are needed, use mixed_family_roots to target query.family_roots or a calculation "
        "on saved sample inputs. grouped_coverage rows give "
        "availability and missingness by group, without code counts or within-group "
        "association estimates. Observations are a saved "
        "page: total/offset/limit/has_more retain "
        "its pagination, not a complete dataset. Read that page through detail_reads or "
        "request another page with exploration.read. Source chapter/wiki bodies, original "
        "members, topology roots and points remain readable at their references. Pass "
        "large detail references to code.execute input_refs for targeted summaries. This "
        "descriptive sample can differ from a model requiring additional covariates, "
        "classification or positions.",
    }


def variable_search_feedback(result, data):
    return {
        **result,
        "data": {
            **data,
            "items": [
                {
                    **item,
                    "card": candidate_card_summary(item["card"]),
                    "card_evidence_ref": result["result_ref"] + f"#/data/items/{index}/card",
                }
                for index, item in enumerate(data["items"])
            ],
            "reading_note": "Read card_evidence_ref with evidence.result or use variables.read "
            "for the original definition and codes before assessing a match. Read selectors "
            "open exact source sections directly. Default search ranks basic definitions. "
            "Full-source keyword matches are supplementary; check their applicability "
            "to the selected measurement before using them as evidence.",
        },
    }


def selected_exploration_reading(snapshot):
    """Count actual selected source objects and observations with their own units."""
    from collections import Counter

    members = snapshot["members"]
    keys = members["object_keys"]
    variables = members["variables"]
    sample = members.get("sample") or snapshot.get("sample") or {}
    reading = {
        "selected_objects": len(keys),
        **{
            key: value
            for key, value in (snapshot.get("request") or {}).items()
            if key in ("visualization_id", "selection_label", "observation_material_id")
            and value is not None
        },
        "columns": {
            v.get("column_id") or v["variable_id"]: v.get("column_name")
            or v.get("name")
            or v["variable_id"]
            for v in variables
        },
        "query_counts": {
            key: sample[key]
            for key in ("candidate_units", "common_units", "candidate_unit")
            if key in sample
        },
    }
    if members.get("missing_pattern") is not None:
        reading.update(
            selected_missing_pattern=members["missing_pattern"],
            unit=sample.get("missing_pattern_unit"),
        )
    if members.get("coverage") is not None:
        reading["selected_coverage"] = members["coverage"]
    observations = members["observations"]
    if len(keys) == 1:
        reading["object_key"] = keys[0]
        reading["observations"] = [
            {
                k: row[k]
                for k in (
                    "column_id",
                    "variable_id",
                    "name",
                    "unit",
                    "value",
                    "status",
                    "semantic_reason",
                )
                if row.get(k) is not None
            }
            for row in observations
        ]
    elif "selected_coverage" not in reading and "selected_missing_pattern" not in reading:
        counts = {}
        for row in observations:
            column = row.get("column_id") or row["variable_id"]
            counts.setdefault(column, Counter())[row["status"]] += 1
        reading["observation_counts_by_column_and_status"] = {
            key: dict(count) for key, count in counts.items()
        }
    return reading
