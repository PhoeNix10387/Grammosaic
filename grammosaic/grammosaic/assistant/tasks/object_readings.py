"""Small scientific readings of the original objects present at message send time."""

from grammosaic.assistant.workflows.result_reading import (
    adopted_definition,
    category_probability_chart,
    fields,
    probability_variables,
)
from grammosaic.errors import GrammosaicError


def result_reading(service, ctx, ref, owned):
    from_screen = owned is None
    if from_screen:
        owned = service.relationships.result(
            ctx.owner,
            ctx.research_id,
            ref["result_handle"],
            ref["input_id"],
            ref["content_result_id"],
        )
    value = owned["value"]
    frozen = value["input"]
    index = ref.get("contrast_index")
    available = probability_variables(value)
    selection = ref.get("category_difference_selection") or {}
    predictor = selection.get("variable_id")
    selected = {}
    contrasts = value.get("contrasts", [])
    if index is not None and 0 <= index < len(contrasts):
        contrast = contrasts[index]
        predictor = contrast["definition"]["variable_id"]
        selected = {
            "contrast": fields(contrast, "definition", "log_odds", "odds_ratio")
            if from_screen
            else {"in_requested_read": True}
        }
    result = {
        **selected,
        "result_handle": owned["id"],
        "related_ids": [owned["plan"]["id"], owned["input_job_id"]],
        "frozen_measurements": [m["variable_id"] for m in frozen["measurements"]],
        "sample": fields(frozen["sample"], "languages", "societies", "contributions"),
        "outcome": fields(frozen["outcome"], "name", "variable_id", "event"),
        "read": {
            "tool": "analysis.result",
            "arguments": {"result_id": owned["id"], "reading": "findings"},
        },
    }
    if index is not None and not (0 <= index < len(contrasts)):
        return {**result, "status": "selection_unavailable"}
    if from_screen and selection:
        from grammosaic.app.research.discussions import selected_category_differences
        from grammosaic.research.objects import CategoryDifferenceSelection

        result["selected_differences"] = selected_category_differences(
            value, CategoryDifferenceSelection.model_validate(selection)
        )
    if ref.get("family_comparison"):
        if from_screen:
            from grammosaic.modeling.methods.additive_contracts import FamilyComparisonRequest

            comparison = service.relationships.family_comparison(
                ctx.owner,
                ctx.research_id,
                owned["id"],
                ref["input_id"],
                ref["content_result_id"],
                FamilyComparisonRequest.model_validate(ref["family_comparison"]),
            )
            result["family_comparison"] = (
                comparison.model_dump(mode="json")
                if hasattr(comparison, "model_dump")
                else comparison
            )
        return result
    if available:
        chart = category_probability_chart(value, predictor, None)
        if chart["status"] == "complete":
            try:
                measured = service.relationships.measurement(
                    ctx.owner,
                    ctx.research_id,
                    owned["input_job_id"],
                    frozen["input_id"],
                    frozen["outcome"]["variable_id"],
                )
                chart["outcome_reading"] = adopted_definition(measured)
            except (GrammosaicError, FileNotFoundError):
                chart["outcome_reading"] = {"status": "unavailable"}
            result["read"]["arguments"].update(
                reading="category_probability", variable_id=chart["variable_id"]
            )
        result["category_probability"] = chart
    return result


def code_chart(service, ctx, ref, captured):
    from grammosaic.research.code_views import chart_mark_directory, read_view

    run_id, name = ref["run_id"], ref["artifact_name"]
    view = read_view(service, ctx.owner, ctx.research_id, run_id, name)
    chart = view.chart
    y = view.columns.index(chart.y)
    values = [float(row[y]) for row in view.rows]
    reading = {
        "run_id": run_id,
        "artifact_name": name,
        "title": view.title,
        "caption": view.description,
        "encoding": chart.model_dump(
            include={
                "kind",
                "source",
                "x",
                "y",
                "x_label",
                "y_label",
                "group",
                "lower",
                "upper",
                "x_scale",
                "category_order",
                "group_order",
                "category_labels",
                "group_labels",
            },
            exclude_none=True,
        ),
        "plotted_rows": len(values),
        "y_range": [min(values), max(values)],
        "mark_read": {
            "tool": "code.artifact",
            "arguments": {
                "run_id": run_id,
                "name": name,
                "mark_query": "",
            },
        },
    }
    # Extremes identify the visible rows without converting every mark into conversation.
    keys = [f for f in (chart.x, chart.group, chart.lower, chart.upper) if f]
    if min(values) == max(values):
        reading["constant_y"] = values[0]
    else:
        extremes = []
        for bound in reading["y_range"]:
            matching = [i for i, v in enumerate(values) if v == bound]
            extremes.append(
                {
                    "y": bound,
                    "tied_rows": len(matching),
                    **(
                        {"values": {k: view.rows[matching[0]][view.columns.index(k)] for k in keys}}
                        if len(matching) == 1
                        else {}
                    ),
                }
            )
        reading["extremes"] = extremes
    if view.resolved_key_comparisons:
        reading["comparisons"] = view.model_dump(mode="json", include={"resolved_key_comparisons"})[
            "resolved_key_comparisons"
        ]
    if captured is None and ref.get("selection_ids"):
        reading["selected_marks"] = chart_mark_directory(view, "", selection_ids=set(ref["selection_ids"]))
    return reading


def object_readings(service, ctx, screen):
    """Attachments take precedence. A passive page remains a location, never an instruction."""
    subjects = [(item["request"], item.get("value"), "attachment") for item in ctx.references]
    if not subjects and screen:
        subjects.append((screen, None, "screen"))
    readings = []
    for ref, captured, source in subjects:
        try:
            if ref["kind"] == "result":
                reading = result_reading(service, ctx, ref, captured)
            elif ref["kind"] == "code" and (ref.get("artifact_name") or "").endswith(".view.json"):
                reading = code_chart(service, ctx, ref, captured)
            elif ref["kind"] == "visualization" and captured is None:
                from grammosaic.research.visualizations import saved_reading

                reading = saved_reading(
                    service, ctx.owner, ctx.research_id, ref["visualization_id"]
                )
                reading["read"] = {
                    "tool": "workspace.visualization.read",
                    "arguments": fields(
                        ref, "visualization_id", "reading", "coverage", "object_keys"
                    ),
                }
            else:
                continue  # Other explicit selections already have a captured requested_read.
        except (GrammosaicError, FileNotFoundError):
            # Keep the question usable when its original object is unavailable.
            reading = {"status": "unavailable"}
        readings.append({"source": source, "kind": ref["kind"], **reading})
    return readings
