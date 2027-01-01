"""Measurement discovery, adopted meanings and descriptive sample feedback."""

from .analysis_evidence import evidence_read


def variable_read_view(receipt, *, directory=False):
    data, root = receipt["data"], receipt["result_ref"]
    view = {**data, "items": candidate_definition_summaries(
        data["items"], root + "#/data/items", directory=directory,
    )}
    if "source_tables" in data:
        tables = []
        for index, table in enumerate(data["source_tables"]):
            lookup = table.get("object_lookup")
            if isinstance(lookup, dict) and isinstance(lookup.get("objects"), list):
                pointer = f"{root}#/data/source_tables/{index}/object_lookup/objects"
                table = {**table, "object_lookup": {**lookup, "objects_ref": pointer}}
            tables.append(table)
        view["source_tables"] = tables
    if receipt.get("object_ref") != root + "#/data/items":
        view["items_ref"] = root + "#/data/items"
    return view


def candidate_definition_summaries(items, items_ref, *, directory=False):
    from .literature_feedback import publication_view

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
        domain_ref = ({"value_domain_ref": items_ref + f"/{index}/definition/value_domain"}
                      if isinstance(shown.get("value_domain"), dict) else {})
        if directory:
            summaries.append(
                {
                    "measurement": item["measurement"],
                    "definition": {
                        k: shown[k]
                        for k in ("id", "name", "object_kind", "observation_unit")
                        if k in shown
                    },
                    **domain_ref,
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
                **({"publication": publication_view(item["publication"])} if item.get("publication") else {}),
                **domain_ref,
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
    if member_list := view.get("member_list"):
        unmatched = member_list.pop("unmatched")
        member_list["unmatched_count"] = len(unmatched)
        if unmatched:
            member_list["unmatched_read"] = evidence_read(base + "/member_list/unmatched")
    view["descriptive_ref"] = base + "/descriptive"
    from grammosaic.research.sample_table import descriptive_table

    if table_read := descriptive_table(descriptive):
        view["table_read"] = {"tool":"exploration.sample","arguments":table_read}
    if "matching" in descriptive:
        descriptive["matching_ref"] = base + "/descriptive/matching"
    if "variables" in value:
        view["variables"] = [
            exploration_column(variable, base + f"/variables/{i}")
            for i, variable in enumerate(value["variables"])
        ]
    columns = view.get("variables", [])
    if len(columns) == 1 and any("source_cell_counts" in code for code in columns[0].get("source_code_counts", [])):
        view["count_basis"] = (
            "source_cell_counts tabulate the literal source values of observed records in each column's scope. "
            "Coverage counts source objects, including those without an observation. "
            "The descriptive sample uses the selected materials and their adopted readings."
        )
    if len(columns) > 1:
        for column in columns:
            column.pop("source_code_counts", None)
    for index, distribution in enumerate(descriptive.get("variables", [])):
        for field in ("categories", "histogram"):
            if distribution.get(field):
                if len(columns) > 1:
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
        if len(descriptive["pair"]["cells"]) > 20:
            descriptive["pair"].pop("cells")
            descriptive["pair"]["cells_read"] = details[pointer]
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
        "reading_note": (
            "sample_column_ids identifies required adopted columns; sample_variables identifies source measurements. "
            + (
                "For paired data, common_units counts usable pairs out of pair_coverage.pairs. "
                "candidate_units also includes unmatched objects from either side. "
                if descriptive.get("pair_coverage")
                else ""
            )
            + "Later adopted rules replace earlier rules for the same code; counts and reasons "
            "give actual value validity. Pair cells give weights and row/column proportions. Composition shares "
            "include unassigned units or weights in the denominator; the maxima can describe different groups. "
            "Family units are languages if language columns are present, otherwise societies; Area units are societies. "
            "Grouped coverage measures availability, not within-group associations. common_language_categories counts "
            "codes once per original language in the joint sample, independently of model event coding. Observation "
            "rows are paged. A fitted sample may require additional covariates, classification or positions."
        ),
        "detail_guide": (
            "column_read opens the original adopted column; marginal distributions, composition rows, topology and "
            "source documents have their own readers. Use mixed_family_roots to request family-specific samples. "
            "Use exploration.read for another observation page. A sample_ref opens the actual joint members with exploration.sample or a common_sample code file."
        ),
    }


def search_descriptor(card):
    """Only the discovery descriptor belongs in the search index, never embedded sources."""
    return {
        key: card[key]
        for key in (
            "id",
            "database",
            "measurement_id",
            "variable_id",
            "name",
            "description",
            "object_kind",
            "unit",
            "source_type",
            "source_version",
            "dataset_id",
            "category",
            "sha256",
            "read",
            "codes",
        )
        if key in card
    }


def variable_search_feedback(result, data):
    return {
        **result,
        "data": {
            **data,
            "items": [
                {
                    **item,
                    **({"card": search_descriptor(item["card"])} if "card" in item else {}),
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


def _missing_diagnosis_reading(diagnosis, members_ref):
    """Surface the directly relevant groups; the entire denominator table stays addressable."""
    from collections import defaultdict

    groups = defaultdict(list)
    for row in diagnosis["distributions"]:
        if row["selected"]:
            groups[(row["dimension"], row["unit"])].append(row)
    highlights = []
    for rows in groups.values():
        # Compare numbers of affected members, not unqualified percentages in tiny groups.
        rows.sort(key=lambda r: (-r["selected"], -r["eligible"], r["label"]))
        highlights.extend(rows[:2])
    reading = {
        k: v for k, v in diagnosis.items()
        if k not in {"distributions", "causes", "sample_ref", "site_indices"}
    }
    if diagnosis.get("sample_ref") and diagnosis.get("pair_coverage"):
        reading["all_corresponding_pairs_read"] = {
            "tool": "exploration.diagnose",
            "arguments": {
                "sample_ref": diagnosis["sample_ref"],
                "audit": {"base": "corresponding"},
                "view": "overview",
            },
        }
    causes = diagnosis["causes"]
    reading.update(
        causes=causes[:6],
        cause_entries=len(causes),
        groups_with_most_selected_members=highlights,
        total_group_rows=len(diagnosis["distributions"]),
    )
    if members_ref:
        read = {"selection_ref": members_ref}
        reading["original_records_read"] = {
            "tool": "exploration.missing_records",
            "arguments": read,
        }
        reading["member_names_read"] = {
            "tool": "exploration.missing_records",
            "arguments": {**read, "view": "members", "limit": 50},
        }
        reading["all_groups_read"] = {
            "tool": "exploration.missing_records",
            "arguments": {**read, "view": "groups", "limit": 20},
        }
        if len(causes) > 6:
            reading["all_causes_read"] = {
                "tool": "evidence.result",
                "arguments": {"result_ref": members_ref + "/missing_diagnosis/causes"},
            }
    return reading


def _selection_statistics(statistics, members_ref):
    """Keep valid and excluded originals distinct from joint sample counts."""
    view = {"shared_objects": statistics["shared_objects"]}
    for name in ("full", "selected", "remainder"):
        if name not in statistics:
            continue
        scope = statistics[name]
        columns = []
        for i, variable in enumerate(scope["variables"]):
            column = {
                key: variable[key] for key in (
                    "column_id", "variable_id", "valid_units", "excluded_units",
                    "exclusion_reasons", "numeric",
                ) if variable.get(key) is not None
            }
            categories = variable["categories"]
            if len(categories) > 20:
                column["category_count"] = len(categories)
                if members_ref:
                    column["categories_read"] = evidence_read(
                        f"{members_ref}/statistics/{name}/variables/{i}/categories"
                    )
            elif categories:
                column["categories"] = [
                    {"code": c["code"], "label": c["label"], "count": int(c["weight"])}
                    for c in categories
                ]
            columns.append(column)
        side = {
            "candidate_units": scope["candidate_units"],
            "common_units": scope["common_units"],
            "variables": columns,
        }
        if matrix := scope.get("matrix"):
            side["matrix"] = {
                "column_ids": matrix["column_ids"],
                "total_weight": matrix["total_weight"],
                "cell_count": len(matrix["cells"]),
            }
            if members_ref:
                base = f"{members_ref}/statistics/{name}/matrix"
                for field in ("cells", "row_totals", "column_totals"):
                    side["matrix"][field + "_read"] = evidence_read(f"{base}/{field}")
        view[name] = side
    return view


def _focused_cell(statistics, base):
    """An exact single-cell overlap need not mean that the entire cell was selected."""
    selected = statistics["selected"].get("matrix")
    if not selected:
        return None
    positive = [c for c in selected["cells"] if c["weight"] > 0]
    if len(positive) != 1:
        return None
    focus = positive[0]
    full = statistics["full"]["matrix"]
    row, column = focus["row"], focus["column"]
    cell = next(c for c in full["cells"] if c["row"] == row and c["column"] == column)
    denominator = {
        "joint": full["total_weight"],
        "row": full["row_totals"][row],
        "column": full["column_totals"][column],
    }[base]
    return {
        "row": row,
        "column": column,
        "weight_selected": focus["weight"],
        "cell_weight": cell["weight"],
        "denominator_weight": denominator,
        "proportion": cell[base + "_proportion"],
    }


def matrix_location(request, query):
    """Reading orientation is expressed in source column order, even if the display rotated."""
    columns = query["variables"]
    base = request["matrix_base"]
    return {
        "matrix_base": base,
        "column_ids": columns,
        "denominator": {
            "joint": "All jointly usable weighted records.",
            "row": "Weight within each category of the first column.",
            "column": "Weight within each category of the second column.",
        }[base],
        "full_table_read": {"tool": "exploration.read", "arguments": {"query": query}},
    }


def selected_exploration_reading(snapshot, members_ref=None):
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
            if key in (
                "visualization_id", "reading", "selection_label", "observation_material_id",
                "selection_mode", "common_sample_ref", "matrix_base",
            )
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
    if (query := snapshot.get("read_query")) and query.get("member_list_ref"):
        reading["member_list_ref"] = query["member_list_ref"]
        reading["list_scope"] = (
            "This list defines the full query. Keep query.member_list_ref across measurements. "
            "Use exploration.lists to inspect membership and changes."
        )
    if reading.get("matrix_base"):
        reading["matrix_scope"] = {
            "displayed": {
                "compare": ["selected", "remainder"], "selected": ["selected"]
            }.get(reading.get("selection_mode"), ["full"]),
            "basis": sample.get("basis"),
            "weighting": (
                "Cells retain original common-sample weights on each side. Single columns "
                "count original records separately. Row and column follow column_ids in order."
            ),
        }
    if statistics := members.get("statistics"):
        reading["statistics"] = _selection_statistics(statistics, members_ref)
        if matrix := statistics["full"].get("matrix"):
            from grammosaic.research.sample_table import descriptive_table

            if not reading.get("selection_mode") and reading.get("matrix_base"):
                if cell := _focused_cell(statistics, reading["matrix_base"]):
                    reading["statistics"]["full"]["matrix"]["selection_in_cell"] = cell
            full = {
                **sample,
                "sample_ref": reading.get("common_sample_ref"),
                "pair": {"kind": "category_category", "column_ids": matrix["column_ids"]},
            }
            if arguments := descriptive_table(full):
                reading["statistics"]["full"]["matrix"]["table_read"] = {
                    "tool": "exploration.sample", "arguments": arguments,
                }
    if members.get("missing_pattern") is not None:
        reading.update(
            selected_missing_pattern=members["missing_pattern"],
            unit=sample.get("missing_pattern_unit"),
        )
    if (diagnosis := members.get("missing_diagnosis")) is not None:
        if diagnosis.get("sample_ref"):
            reading["common_sample_ref"] = diagnosis["sample_ref"]
        reading["missing_diagnosis"] = _missing_diagnosis_reading(diagnosis, members_ref)
        if scope := diagnosis.get("displayed_comparison"):
            reading["selected_missing_pattern"] = {
                "reasons": members["missing_pattern"]["reasons"],
                "units": scope["selected_in_group"],
            }
        reading["member_examples"] = [
            {k: site[k] for k in ("language_key", "society_key", "name") if site.get(k)}
            for site in (members.get("sample_sites") or [])[:3]
        ]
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


def missing_records_reading(page, base):
    """Expose exact source addresses while keeping full row payloads in their receipt."""
    if "members" not in page:
        return page
    members = []
    for i, member in enumerate(page["members"][:3]):
        site = member["site"]
        columns = []
        for j, column in enumerate(member["columns"]):
            records = column["observations"]
            ref = f"{base}/members/{i}/columns/{j}/observations"
            examples = []
            for k, record in enumerate(records[:2]):
                row = record["observation"]
                examples.append(
                    {
                        "record_kind": record["record_kind"],
                        **{
                            field: row[field]
                            for field in (
                                "name",
                                "observation_id",
                                "ordinal",
                                "status",
                                "semantic_reason",
                                "physical_state",
                                "source",
                                "source_version",
                                "raw_code",
                            )
                            if row.get(field) is not None
                            and isinstance(row[field], (str, int, float))
                        },
                        "original_read": {
                            "tool": "evidence.result",
                            "arguments": {"result_ref": f"{ref}/{k}"},
                        },
                    }
                )
            columns.append(
                {
                    **{
                        key: column[key]
                        for key in ("column_id", "variable_id", "name", "reason", "cause")
                        if column.get(key) is not None
                    },
                    **({"exclusions": column["exclusions"]}
                       if set(column.get("exclusions", ())) - {column["reason"]} else {}),
                    "record_count": len(records),
                    "examples": examples,
                    **({"records_ref": ref} if records else {}),
                }
            )
        summary = {
            "site": {
                k: site[k]
                for k in (
                    "language_key", "society_key", "name", "common_usable",
                    "complete_societies", "weight",
                )
                if site.get(k) is not None
            },
            "columns": columns,
        }
        if (index := member.get("site_index")) is not None:
            summary["site_index"] = index
            if page.get("sample_ref"):
                summary["sample_record_read"] = {
                    "tool": "exploration.diagnose",
                    "arguments": {
                        "sample_ref": page["sample_ref"],
                        "audit": {"site_indices": [index]},
                        "view": "records",
                    },
                }
        members.append(summary)
    if len(page["members"]) > len(members):
        return {
            **page,
            "members": members,
            "page_member_count": len(page["members"]),
            "member_ref_template": base + "/members/INDEX",
            "reading_note": "Three example members. Open the exact member or column by page "
            "index. Use view=members for the list of all selected names.",
        }
    return {**page, "members": members}
