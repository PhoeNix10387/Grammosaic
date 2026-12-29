"""Expose comparison findings immediately and allow addressed reads of the saved audit."""

from .bulk_feedback import INLINE_ROWS

READERS = {"exploration.sensitivity", "exploration.masked_prediction", "exploration.imputation"}


def _label_path(name):
    return "/details/" + name.replace("~", "~0").replace("/", "~1") + "/within/"


def _support_changes(value, name, base):
    """Link actual groups on both sides, including groups absent from one frame."""
    baseline = value["within"]["baseline_label"]
    if name == baseline:
        return {}

    def index(label):
        groups = value["details"][label]["within"]["strata"]
        return {tuple(g["stratum"]): (i, g) for i, g in enumerate(groups)}

    before, after = index(baseline), index(name)
    changes = []
    for key in dict.fromkeys((*before, *after)):
        i, a = before.get(key, (None, None))
        j, b = after.get(key, (None, None))
        originally = a is not None and a["mass"] > 0
        currently = b is not None and b["mass"] > 0
        if originally == currently:
            continue
        unsupported = b if originally else a
        changes.append(
            {
                "stratum": list(key),
                "change": "lost" if originally else "gained",
                "reason": unsupported["exclusion_reason"] if unsupported else "absent_from_frame",
                "baseline_ref": base + _label_path(baseline) + f"strata/{i}" if a else None,
                "alternative_ref": base + _label_path(name) + f"strata/{j}" if b else None,
            }
        )
    return {"support_changes": changes}


def overview(value, base):
    summary = {key: item for key, item in value.items() if key != "details"}
    summary["details_read"] = {
        "tool": "evidence.result",
        "arguments": {"result_ref": base + "/details"},
    }
    if "within" in value:
        summary["within"] = {
            **value["within"],
            "estimates": {
                name: {
                    **est,
                    **{
                        key + "_ref": base + _label_path(name) + key
                        for key in ("observations", "exclusions")
                        if key in value["details"][name]["within"]
                    },
                    "strata_ref": base + _label_path(name) + "strata",
                }
                for name, est in value["within"]["estimates"].items()
            },
        }
    if "profile_support" in value:
        summary["profile_support"] = {
            **value["profile_support"],
            "profiles_ref": base + "/details/profile_by_unit",
        }
    if "profile_support" in value or value.get("evaluation_population") and "protocols" in value:
        source = value.get("source", value)
        binding = "scenario_ref" if source.get("scenario_ref") else "sample_ref"
        predictors = value.get("auxiliaries", value.get("predictors", []))
        summary["prediction_input"] = dict(
            kind="prediction_frame",
            name="records",
            population="eligible" if "profile_support" in value else "joint",
            target_column=value["target"]["column"],
            predictor_columns=[x["column"] for x in predictors],
            **{binding: source[binding]},
        )
    if value.get("method") == "sample_multiple_imputation":
        summary["coding_notes_read"] = {
            "tool": "exploration.sample",
            "arguments": {
                "view": "observations",
                "sample_ref": value["sample_ref"].partition("/")[0],
                "note_terms": [],
                "limit": INLINE_ROWS,
            },
        }
        if ids := summary.pop("definition_ids", None):
            summary["definitions_read"] = {"tool": "variables.read", "arguments": {"ids": ids}}
        if value.get("mode") == "analyze":
            summary["support"] = dict(value["support"])
            for status in ("supported", "unsupported"):
                if value["support"][status + "_missing_count"]:
                    summary["support"][status + "_cases_read"] = {
                        "tool": "evidence.result",
                        "arguments": {
                            "result_ref": base + "/details/missing_cases/" + status + "/0"
                        },
                    }
            summary["support"]["examples"] = {
                k: {**case, "result_ref": base + "/details/population/units/" + case["unit_id"]}
                for k, case in value["support"]["examples"].items()
            }
        if value["target"]["kind"] != "continuous":
            summary["target_levels_read"] = {
                "tool": "exploration.sample",
                "arguments": {
                    "sample_ref": value["sample_ref"],
                    "view": "levels",
                    "column_id": value["target"]["column"],
                },
            }
    return summary


def detail_view(value, pointer, base):
    path = pointer.removeprefix("/data/value")
    if pointer in ("/data", "/data/value"):
        reading = overview(value, base)
        return {"value": reading} if pointer == "/data" else reading
    if path == "/details":
        return {
            name: {"result_ref": base + "/details/" + name.replace("~", "~0").replace("/", "~1")}
            for name in value["details"]
        }
    parts = path.split("/")
    if len(parts) < 3 or parts[1] != "details":
        return None
    if value.get("method") == "sample_multiple_imputation":
        return _imputation_detail(value, parts[2:], base, path)
    name = parts[2].replace("~1", "/").replace("~0", "~")
    detail = value["details"].get(name)
    if "within" in value and len(parts) > 3 and parts[3] == "within":
        item = detail["within"]
        if len(parts) == 4:
            return {
                k: {"count": len(v), "result_ref": base + path + "/" + k} for k, v in item.items()
            }
        if len(parts) == 5 and parts[4] == "observations":
            return {
                "count": len(item["observations"]),
                "observation_ref_template": base + path + "/INDEX",
            }
        if len(parts) == 5 and parts[4] == "exclusions":
            return {
                key: {
                    "strata": len(data["strata"]),
                    "rows": len(data["rows"]),
                    "result_ref": base + path + "/" + key.replace("~", "~0").replace("/", "~1"),
                }
                for key, data in item["exclusions"].items()
            }
        if len(parts) == 5 and parts[4] == "strata":
            return {
                "groups": len(item["strata"]),
                **_support_changes(value, name, base),
                "exclusions_ref": base + path.rsplit("/", 1)[0] + "/exclusions",
                "excluded_by_reason": {
                    key: {"strata": len(data["strata"]), "rows": len(data["rows"])}
                    for key, data in item.get("exclusions", {}).items()
                },
                "supported": [
                    {
                        "stratum": group["stratum"],
                        "estimate": group["estimate"],
                        "result_ref": base + path + "/" + str(i),
                    }
                    for i, group in enumerate(item["strata"])
                    if group["mass"] > 0
                ],
                "group_ref_template": base + path + "/INDEX",
                "observations_ref": base + path.rsplit("/", 1)[0] + "/observations",
            }
    if "protocols" in value and parts[2] == "target_observations" and len(parts) == 3:
        return {"count": len(detail), "observation_ref_template": base + path + "/UNIT_ID"}
    if isinstance(detail, dict) and len(parts) == 3:
        return {
            field: {"count": len(rows), "result_ref": base + path + "/" + field}
            for field, rows in detail.items()
        }
    if "protocols" in value and len(parts) >= 4 and parts[3] == "folds":
        folds = detail["folds"]
        if len(parts) == 4:
            return [
                {
                    "group": f["group"],
                    "partition": f["partition"],
                    "masked_units": f["masked_units"],
                    "paired_scored_units": f["paired_scored_units"],
                    "result_ref": base + path + f"/{i}",
                }
                for i, f in enumerate(folds)
            ]
        if len(parts) == 6 and parts[5] == "predictions" and parts[4].isdigit():
            return {
                "count": len(folds[int(parts[4])]["predictions"]),
                "case_ref_template": base + path + "/INDEX",
            }
        if len(parts) == 5 and parts[4].isdigit():
            fold = folds[int(parts[4])]
            return {
                key: item
                for key, item in fold.items()
                if key not in ("test_unit_ids", "predictions")
            } | {"case_ref_template": base + path + "/predictions/INDEX"}
    return None


def _imputation_detail(value, parts, base, path):
    node = value["details"]
    for encoded in parts:
        part = encoded.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    location = base + path
    if parts in (["population", "units"], ["profile_by_unit"]):
        return {
            "count": len(node),
            "unit_ref_template": location + "/UNIT_ID",
            "first_unit_ref": location + "/" + next(iter(node)) if node else None,
        }
    if parts[0] == "missing_cases" and len(parts) == 3:
        pages = value["details"]["missing_cases"][parts[1]]
        index = int(parts[2])
        return {
            "items": node,
            "page": index,
            "page_count": len(pages),
            "next_ref": location.rsplit("/", 1)[0] + f"/{index + 1}"
            if index + 1 < len(pages)
            else None,
            "unit_ref_template": base + "/details/population/units/UNIT_ID",
        }
    if parts[-1].endswith("_reliability") and isinstance(node, list):
        return node
    if isinstance(node, list):
        return {
            "count": len(node),
            "item_ref_template": location + "/INDEX",
            "first_item_ref": location + "/0" if node else None,
        }
    if isinstance(node, dict):
        return {
            key: (
                {
                    "count": len(item),
                    "result_ref": location + "/" + key.replace("~", "~0").replace("/", "~1"),
                }
                if isinstance(item, (list, dict))
                else item
            )
            for key, item in node.items()
        }
    return node
