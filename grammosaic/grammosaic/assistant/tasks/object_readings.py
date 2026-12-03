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
    snapshot = None
    if from_screen and any(
        ref.get(key) is not None
        for key in ("category_difference_selection", "contrast_index", "family_comparison")
    ):
        from grammosaic.app.research.discussions import freeze_discussion
        from grammosaic.research.objects import ResultDiscussion

        snapshot, _ = freeze_discussion(
            service, ctx.owner, ctx.research_id, ResultDiscussion.model_validate(ref), {}
        )
        owned = snapshot["value"]
    if owned and owned.get("scope") == "selection":
        from grammosaic.assistant.workflows.result_reading import selected_result_reading

        binding = owned["binding"]
        frozen = owned["value"]["input"]
        return {
            "result_handle": owned["id"],
            "related_ids": [binding["analysis_plan"], binding["analysis_input_job"]],
            "frozen_measurements": [
                frozen["outcome"]["variable_id"],
                *(term["variable_id"] for term in frozen["terms"]),
            ],
            **(
                selected_result_reading(snapshot)
                if snapshot is not None
                else {"in_requested_read": True}
            ),
        }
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
    from grammosaic.research.code_views import read_view, read_visual_selection

    run_id, name = ref["run_id"], ref["artifact_name"]
    if ref.get("selection_ids"):
        from grammosaic.assistant.workflows.code_feedback import chart_selection_reading

        saved = read_visual_selection(service, ctx.owner, ctx.research_id, run_id, name, ref["selection_ids"])
        return {
            "run_id": run_id, "artifact_name": name,
            "selected_marks": chart_selection_reading(saved.model_dump(mode="json")),
            "read": {"tool": "code.artifact", "arguments": {
                "run_id": run_id, "name": name, "selection_ids": ref["selection_ids"]}},
        }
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
                if captured and captured.get("scope") == "selection":
                    continue  # Frozen marks, axes and source rows are in requested_reads.
                reading = code_chart(service, ctx, ref, captured)
            elif ref["kind"] == "visualization" and captured is None:
                from grammosaic.research.visualizations import saved_reading

                args = fields(
                    ref,
                    "visualization_id",
                    "reading",
                    "coverage",
                    "missing_pattern",
                    "observation_material_id",
                    "object_keys",
                )
                if any(
                    ref.get(key) is not None
                    for key in ("object_keys", "coverage", "missing_pattern")
                ):
                    from grammosaic.app.research.discussions import freeze_reference
                    from grammosaic.assistant.workflows.sample_feedback import (
                        selected_exploration_reading,
                    )
                    from grammosaic.research.objects import VisualizationReference

                    snapshot = freeze_reference(
                        service,
                        ctx.owner,
                        ctx.research_id,
                        VisualizationReference.model_validate(ref),
                    )
                    reading = selected_exploration_reading(snapshot)
                    if ref.get("missing_pattern") is not None:
                        args["missing_pattern"] = [
                            {"column_id": key, "reason": reason} for key, reason in ref["missing_pattern"].items()
                        ]
                    if ref.get("missing_pattern") is not None or ref.get("coverage") is not None:
                        args.pop("object_keys", None)
                else:
                    reading = saved_reading(
                        service, ctx.owner, ctx.research_id, ref["visualization_id"]
                    )
                reading["read"] = {"tool": "workspace.visualization.read", "arguments": args}
            else:
                continue  # Other explicit selections already have a captured requested_read.
        except (GrammosaicError, FileNotFoundError):
            # Keep the question usable when its original object is unavailable.
            reading = {"status": "unavailable"}
        readings.append({"source": source, "kind": ref["kind"], **reading})
    return readings
