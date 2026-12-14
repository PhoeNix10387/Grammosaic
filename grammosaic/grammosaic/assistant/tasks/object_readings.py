"""Small scientific readings of the original objects present at message send time."""

import json

from grammosaic.assistant.workflows.tabular_feedback import COMPLETE_TABLE_CHARACTERS, COMPLETE_TABLE_ROWS
from grammosaic.assistant.workflows.result_reading import (
    adopted_definition,
    category_probability_chart,
    fields,
    probability_variables,
)
from grammosaic.errors import GrammosaicError


def result_origin(plan_id, input_job_id):
    return {
        "plan_id": plan_id,
        "frozen_input_read": {"tool": "analysis.input", "arguments": {"input_job_id": input_job_id}},
    }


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
    if snapshot is not None and owned.get("scope") == "selection":
        from grammosaic.assistant.workflows.result_reading import selected_result_reading

        frozen = owned["value"]["input"]
        return {
            "result_handle": owned["id"],
            "frozen_measurements": [
                frozen["outcome"]["variable_id"],
                *(term["variable_id"] for term in frozen["terms"]),
            ],
            **selected_result_reading(snapshot),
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
        **result_origin(owned["plan"]["id"], owned["input_job_id"]),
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


def plotted_values(view):
    """Return the complete plotted channels when compact; hidden source columns stay on demand."""
    if len(view.rows) > COMPLETE_TABLE_ROWS:
        return None
    chart = view.chart
    columns = list(dict.fromkeys(c for c in (chart.x, chart.y, chart.group, chart.lower, chart.upper) if c))
    indices = [view.columns.index(c) for c in columns]
    values = {"columns": columns, "rows": [[row[i] for i in indices] for row in view.rows]}
    return values if len(json.dumps(values, ensure_ascii=False)) <= COMPLETE_TABLE_CHARACTERS else None


def code_chart(service, ctx, ref, captured):
    from grammosaic.research.code_views import read_view, read_visual_selection

    run_id, name = ref["run_id"], ref["artifact_name"]
    if ref.get("selection_ids"):
        from grammosaic.assistant.workflows.code_feedback import chart_selection_reading

        saved = read_visual_selection(service, ctx.owner, ctx.research_id, run_id, name, ref["selection_ids"])
        return {
            "run_id": run_id, "artifact_name": name,
            "selected_marks": chart_selection_reading(saved.model_dump(mode="json"), run_id=run_id, artifact_name=name),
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
    reading["table_read"] = {"tool": "code.artifact", "arguments": {
        "run_id": chart.source.run_id or run_id, "name": chart.source.artifact_name,
    }}
    reading["table_read"]["column_count"] = len(view.columns)
    if len(json.dumps(view.columns, ensure_ascii=False)) <= COMPLETE_TABLE_CHARACTERS:
        reading["table_read"]["source_columns"] = view.columns
    if chart.row_unit:
        reading["declared_row_unit"] = chart.row_unit
    if chart.denominator_columns:
        from grammosaic.assistant.workflows.tabular_feedback import column_ranges

        indexes = [view.columns.index(col) for col in chart.denominator_columns]
        _, ranges = column_ranges(chart.denominator_columns, ([row[i] for i in indexes] for row in view.rows))
        reading["denominators"] = {"declared_columns": chart.denominator_columns, "source_ranges": ranges}
    else:
        reading["denominators"] = {"status": "no declared denominator columns"}
    # When the whole encoding is supplied the reader can compare intermediate
    # values too. Large charts retain a summary and an exact source address.
    plotted = plotted_values(view)
    keys = [f for f in (chart.x, chart.group, chart.lower, chart.upper) if f]
    if plotted is not None:
        reading["all_plotted_values"] = plotted
    elif min(values) == max(values):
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


def literature_selection(service, ctx, source_ref):
    from grammosaic.app.evidence.references import saved_literature_context
    from grammosaic.assistant.workflows.literature_feedback import search_passage

    artifact, selection = saved_literature_context(service, ctx.owner, ctx.research_id, source_ref)
    value, origin = selection.value, selection.object_ref
    source = value["source"]
    release = (artifact.get("resource_versions") or {}).get("literature")
    reading = {"read": {"tool": "literature.read", "arguments": {"source_ref": origin}}}
    from grammosaic.research.bibliography import attribution

    if work := attribution(ctx.research.get("literature", []), origin, source=source,
                           location=(value.get("reading") or {}).get("location")):
        reading["work"] = work
    if source.get("kind") == "upload":
        return {**reading, "citation": fields(source, "title", "upload_id", "filename"),
                "reading": value["reading"], "text": value["content"]["text"]}
    if source.get("kind") == "web":
        reading.update(citation=fields(source, "title", "url"), reading=value["reading"])
        content = value.get("content") or {}
        if value["reading"]["scope"] == "search_snippet":
            reading.update(fields(content, "summary", "snippet"))
        elif "/passages/" in origin and len(content.get("passages", [])) == 1:
            reading["text"] = content["passages"][0]
        return reading
    content = value.get("context") or value.get("content") or {}
    if content.get("hit"):
        item = {"context": content, "source": source}
        passage = search_passage(item, origin, release=release)
        reading.update(citation=passage["source"], **fields(passage, "location", "text"))
    else:
        reading["citation"] = {**fields(source, "work_id", "title", "authors", "year", "doi",
                                     "document_id", "chapter"), "release": release}
        block = content or value
        location = {**(value.get("reading") or {}).get("location", {}),
                    **fields(block, "id", "unit_id", "anchor", "section_path", "page",
                             "start", "end", "precision", "quote_mode", "continuous_source", "limitations")}
        if location:
            reading["location"] = location
        if text := block.get("source_text") or block.get("text"):
            reading["text"] = text
    return reading


def object_readings(service, ctx, screen):
    """Attachments take precedence. A passive page remains a location, never an instruction."""
    subjects = [(item["request"], item.get("value"), "attachment") for item in ctx.references]
    if not subjects and screen:
        subjects.append((screen, None, "screen"))
    readings = []
    for ref, captured, source in subjects:
        try:
            if ref["kind"] == "literature" and ref.get("source_ref"):
                try:
                    reading = literature_selection(service, ctx, ref["source_ref"])
                except ValueError:
                    reading = {"status": "unavailable"}
            elif ref["kind"] == "common_sample" and captured is None:
                from grammosaic.assistant.workflows.object_facts import common_sample_locator
                from grammosaic.research.common_samples import CommonSampleRead, read_sample

                value = read_sample(service, ctx.owner, ctx.research_id, CommonSampleRead(
                    sample_ref=ref["sample_ref"]))
                reading = common_sample_locator("exploration.sample", value)
            elif ref["kind"] == "material":
                material_id = ref["material_id"]
                if not any(m["id"] == material_id for m in ctx.research.get("materials", [])):
                    continue
                reading = {"current_distribution_read": {
                    "tool": "exploration.read", "arguments": {"query": {"variables": [material_id]}},
                }}
            elif ref["kind"] == "result":
                if captured and captured.get("scope") == "selection":
                    continue  # Its evidence and frozen input address are already in requested_reads.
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
