"""Posterior and prior predictive summaries with pointers to the saved checks."""

from grammosaic.assistant.workflows.analysis_evidence import evidence_read


def is_predictive_group(value):
    return (
        isinstance(value, dict)
        and {"dimension", "unit", "denominator", "event_fraction"} <= value.keys()
        and isinstance(value["event_fraction"], dict)
    )


def predictive_group_summary(group, base):
    """Retain every saved group statistic; locate original draws and members."""
    members = {"language_object_keys", "society_object_keys", "contribution_indices"}
    distribution = group["event_fraction"]
    details = {
        **group.get("detail_reads", {}),
        **{
            field: {"tool": "evidence.result", "arguments": {"result_ref": base + "/" + field}}
            for field in sorted(members)
            if field in group
        },
    }
    if "draws" in distribution:
        details["event_fraction/draws"] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": base + "/event_fraction/draws"},
        }
    return {
        **{k: v for k, v in group.items() if k not in members},
        **{
            count: len(group[field])
            for field, count in (
                ("language_object_keys", "language_count"),
                ("society_object_keys", "society_count"),
                ("contribution_indices", "contribution_count"),
            )
            if field in group
        },
        "event_fraction": {k: v for k, v in distribution.items() if k != "draws"},
        "detail_read": {"tool": "evidence.result", "arguments": {"result_ref": base}},
        "detail_reads": details,
    }


def predictive_check_summary(check, base):
    statistic = check.get("statistic")
    return {
        **check,
        "statistic": {k: v for k, v in statistic.items() if k != "draws"} if statistic else None,
        "detail_read": evidence_read(base),
        **(
            {"draws_read": evidence_read(base + "/statistic/draws")}
            if statistic and "draws" in statistic
            else {}
        ),
    }


def _predictive_interval_position(observed, interval):
    if observed is None or interval is None:
        return None
    if observed < interval[0]:
        return "below"
    if observed > interval[1]:
        return "above"
    return "within"


def _predictive_check_directory(checks, base):
    directory = []
    kinds = {}
    for index, check in enumerate(checks):
        row = {
            field: check[field]
            for field in ("check_id", "kind", "label", "status", "variable_id", "unit")
            if check.get(field) is not None
        }
        row["detail_read"] = evidence_read(base + f"/{index}")
        if check.get("unavailable_reason") is not None:
            row["unavailable_reason"] = check["unavailable_reason"]
        kind = kinds.setdefault(
            check["kind"],
            {"check_count": 0, "status_counts": {}, "outside_saved_interval_count": 0},
        )
        kind["check_count"] += 1
        if "status" in row:
            status_counts = kind["status_counts"]
            status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        statistic = check.get("statistic") or {}
        position = _predictive_interval_position(
            statistic.get("observed"), statistic.get("interval")
        )
        outside = position in {"below", "above"}
        kind["outside_saved_interval_count"] += outside
        if statistic and (outside or check["kind"] == "group_dispersion"):
            row["highlight"] = {
                **{key: item for key, item in statistic.items() if key != "draws"},
                "position_relative_to_saved_interval": position,
            }
        directory.append(row)
    return directory, kinds


def bind_predictive_readers(item, root):
    if isinstance(item, dict):
        return {key: bind_predictive_readers(value, root) for key, value in item.items()}
    if isinstance(item, list):
        return [bind_predictive_readers(value, root) for value in item]
    if isinstance(item, str) and item.startswith("@PPC/value/"):
        return root + "#/original/" + item.removeprefix("@PPC/value/")
    return item


def predictive_overview(value, base):
    """Compact one bound PPC reader, with paths into its original saved artifact."""
    if (value.get("value") or {}).get("status") == "replicated_data_check":
        from research_methods.method_references import method_references

        refs = ["predictive-check"]
        if value.get("kind") == "posterior":
            refs.append("ppc-discrepancy")
        value = {**value, "method_references": method_references(*refs)}
    if value.get("edition"):
        root = base.partition("#")[0]
        view = bind_predictive_readers(value, root)
        view["original_read"] = evidence_read(root + "#/original")
        return view
    owned = dict(value)
    check = owned.get("value")
    if check is not None:
        deferred = []

        def without_draws(distribution, pointer):
            if "draws" in distribution:
                deferred.append(base + "/value" + pointer + "/draws")
            return {k: v for k, v in distribution.items() if k != "draws"}

        omitted = (
            "joint_probability_draws",
            "replicated_language_y",
            "contributions",
            "language_probabilities",
            "language_object_keys",
            "nominal_terms",
        )
        overview = {k: v for k, v in check.items() if k not in omitted}
        for key in omitted:
            if key in check:
                deferred.append(base + "/value/" + key)
        group_base = base + "/value/groups"

        def group_summary(group, index):
            return predictive_group_summary(group, group_base + f"/{index}")

        overview["groups"] = [
            group_summary(g, i)
            for i, g in enumerate(check["groups"])
            if g["dimension"] == "overall"
        ]
        dimensions = {}
        for i, group in enumerate(check["groups"]):
            if group["dimension"] == "overall":
                continue
            dimension = dimensions.setdefault(
                group["dimension"],
                {
                    "group_count": 0,
                    "outside_saved_interval": [],
                    "wide_interval_group_count": 0,
                    "support_range": {},
                },
            )
            dimension["group_count"] += 1
            for key, number in (
                ("language_count", len(group.get("language_object_keys", []))),
                ("society_count", len(group.get("society_object_keys", []))),
                ("denominator", group.get("denominator")),
            ):
                if isinstance(number, (int, float)):
                    extent = dimension["support_range"].setdefault(key, [number, number])
                    extent[:] = [min(extent[0], number), max(extent[1], number)]
            distribution = group["event_fraction"]
            observed, interval = distribution.get("observed"), distribution.get("interval")
            if interval is not None and interval[0] <= 0 and interval[1] >= 1:
                dimension["wide_interval_group_count"] += 1
            if _predictive_interval_position(observed, interval) in {"below", "above"}:
                dimension["outside_saved_interval"].append(group_summary(group, i))
        for dimension in dimensions.values():
            dimension["outside_saved_interval_count"] = len(dimension["outside_saved_interval"])
            dimension["display_order"] = "original saved group order"
        overview["group_overview"] = dimensions
        overview["group_detail_read"] = {
            "tool": "evidence.result",
            "arguments": {"result_ref": group_base},
        }
        check_base = base + "/value/checks"
        overview["checks"], overview["check_overview"] = _predictive_check_directory(
            check.get("checks", []), check_base
        )
        deferred.append(group_base)
        if "checks" in check:
            overview["check_detail_read"] = evidence_read(check_base)
            deferred.append(check_base)
        overview["extreme_probability_share"] = without_draws(
            check["extreme_probability_share"], "/extreme_probability_share"
        )
        histogram = check["probability_histogram"]
        overview["probability_histogram"] = {
            k: v for k, v in histogram.items() if k != "counts_by_draw"
        }
        if "counts_by_draw" in histogram:
            deferred.append(base + "/value/probability_histogram/counts_by_draw")
        overview["report_figure_choices"] = {
            **(
                {"result_handle": owned["result_handle"]}
                if owned.get("result_handle")
                else {
                    "input_job_id": owned.get("input_job_id"),
                    "input_id": owned.get("input_id"),
                    "binding_note": (
                        "Prior checks belong to this frozen input. For narrative figure selection, "
                        "use an owned report result_handle from the same input; before any "
                        "completed fit, read these checks in the native progress report."
                    ),
                }
            ),
            "kind": "predictive",
            "predictive_kind": owned.get("kind"),
            "check_ids": ["overall", *[item["check_id"] for item in check.get("checks", [])]],
            "series_check_ids": list(
                dict.fromkeys("kind:" + item["kind"] for item in check.get("checks", []))
            ),
        }
        owned["value"] = overview
        owned["deferred_evidence_refs"] = deferred
        owned["reading_note"] = (
            "The check directory includes every saved check, grouped counts and status. "
            "Highlights show group dispersion and observations strictly outside their saved "
            "predictive interval. Read a check's detail_read or check_detail_read for the "
            "original definitions, units, support and observed and replicated statistics. "
            "group_overview shows group support and observations outside their saved intervals. "
            "Wide event-fraction intervals spanning [0,1] have limited discrimination. "
            + (
                "Prior replication uses the frozen design and prior parameter/effect draws "
                "before conditioning on Y. "
                if owned["kind"] == "prior"
                else "Posterior replication uses the observed design and fitted effects; "
                "new-group validation is a separate target. "
            )
            + "Intervals are pointwise predictive ranges, not parameter credible intervals "
            "or calibrated tests. "
            "Weight sums are contribution denominators, not society counts or ESS. "
            "Read exact group/check detail references before local claims; "
            "draws and members remain deferred."
        )
    return owned
