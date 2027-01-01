"""Small scientific readings of the original objects present at message send time."""

import json

from grammosaic.assistant.tools.types import CODE_WRITES
from grammosaic.assistant.workflows.object_facts import (
    artifact_access,
    fields,
    upload_access,
)
from grammosaic.assistant.workflows.tabular_feedback import (
    COMPLETE_TABLE_CHARACTERS,
    COMPLETE_TABLE_ROWS,
    compact_table,
)
from grammosaic.errors import GrammosaicError


def plotted_values(view):
    """Return the complete plotted channels when compact; hidden source columns stay on demand."""
    if len(view.rows) > COMPLETE_TABLE_ROWS:
        return None
    chart = view.chart
    columns = list(
        dict.fromkeys(c for c in (
            chart.x, chart.y, chart.group, chart.lower, chart.upper,
            *chart.numerator_columns, *chart.denominator_columns,
        ) if c)
    )
    indices = [view.columns.index(c) for c in columns]
    values = {"columns": columns, "rows": [[row[i] for i in indices] for row in view.rows]}
    return (
        values if len(json.dumps(values, ensure_ascii=False)) <= COMPLETE_TABLE_CHARACTERS else None
    )


def code_chart(service, ctx, ref, captured):
    from grammosaic.research.code_views import read_view, read_visual_selection

    run_id, name = ref["run_id"], ref["artifact_name"]
    if ref.get("selection_ids"):
        from grammosaic.assistant.workflows.code_feedback import chart_selection_reading
        from grammosaic.research.objects import ChartMemberFocus

        saved = read_visual_selection(
            service, ctx.owner, ctx.research_id, run_id, name, ref["selection_ids"]
        )
        if focus := ref.get("member_focus"):
            saved.verify_focus(ChartMemberFocus.model_validate(focus))
        selection = saved.model_dump(mode="json")
        record_root = None
        location = {}
        if not ctx.references and any(
            link["row_indices"]
            for item in selection["items"] for link in item.get("linked_rows") or ()
        ):
            from grammosaic.assistant.tasks.actions import register_reference
            from grammosaic.assistant.workflows.analysis_evidence import evidence_read

            # Keep the verified positions, never the whole underlying table, in
            # the passive screen receipt. Preserve mark order for JSON pointers.
            observed = register_reference(ctx, {
                "kind": "screen", "request": ref,
                "visual_selection": {
                    "items": [fields(item, "id", "linked_rows") for item in selection["items"]],
                },
            })
            base = observed["result_ref"] + "#/data/value"
            record_root = base + "/visual_selection"
            location["request_read"] = evidence_read(base + "/request")
        return {
            "run_id": run_id, "artifact_name": name,
            **location,
            "selected_marks": chart_selection_reading(
                selection, run_id=run_id, artifact_name=name,
                member_focus=ref.get("member_focus"), record_root=record_root,
            ),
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
                "contributions",
                "measure",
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
    if rates := view.group_rates:
        reading["within_group_composition" if rates.partition else "group_shares"] = {
            "counting_unit": rates.unit, "scale": rates.scale,
            "coverage": (
                "Each group is partitioned into disjoint, exhaustive categories of original rows."
                if rates.partition else
                "Each mark has its own verified numerator and denominator. Do not sum the shares."
            ),
        }
    for role, columns in (
        ("numerators", chart.numerator_columns), ("denominators", chart.denominator_columns),
    ):
        if not columns:
            continue
        from grammosaic.assistant.workflows.tabular_feedback import column_ranges

        indexes = [view.columns.index(col) for col in columns]
        _, ranges = column_ranges(
            columns, ([row[i] for i in indexes] for row in view.rows)
        )
        reading[role] = {
            "declared_columns": columns,
            "source_ranges": ranges,
        }
    if not chart.denominator_columns:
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
    from grammosaic.assistant.workflows.literature_feedback import (
        related_measurements,
        search_passage,
    )
    from grammosaic.research.evidence_readings import saved_literature_context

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
    if scope := (value.get("reading") or {}).get("scope"):
        reading["scope"] = scope
    content = value.get("content") or {}
    if content.get("hit"):
        item = {"context": content, "source": source}
        passage = search_passage(item, origin, release=release)
        reading.update(citation=passage["source"], **fields(passage, "location", "text"))
    else:
        reading["citation"] = {**fields(source, "work_id", "title", "authors", "year", "doi",
                                     "document_id", "chapter", "doi_conflict"),
                                 **related_measurements(source),
                             "release": source.get("release") or release}
        block = content or value
        location = {**(value.get("reading") or {}).get("location", {}),
                    **fields(block, "id", "unit_id", "anchor", "section_path", "page",
                             "start", "end", "precision", "quote_mode",
                             "continuous_source", "limitations")}
        if location:
            reading["location"] = location
        if text := block.get("source_text") or block.get("text"):
            reading["text"] = text
    return reading


def bind_screen_selection(ctx, screen, readings):
    """Address only the send-time row locations. A passive page is never an attachment."""
    from grammosaic.assistant.tasks.actions import register_reference
    from grammosaic.assistant.workflows.analysis_evidence import evidence_read

    if (
        not screen or screen.get("kind") not in {"code", "upload"}
        or ctx.references or len(readings) != 1
    ):
        return None
    reading = readings[0]
    if reading.get("source") != "screen" or reading.get("status") == "unavailable":
        return None
    if reading.get("selected_marks") and (issued := reading.get("request_read")):
        return ctx.results[issued["arguments"]["result_ref"].partition("#")[0]]
    focus = screen.get("member_focus") or screen
    if all(compact_table(focus.get(key) or []) for key in ("row_indices", "reference_rows")):
        return None
    observed = register_reference(ctx, {"kind": "screen", "request": screen})
    reading["request_read"] = evidence_read(observed["result_ref"] + "#/data/value/request")
    return observed


def bind_previous_tables(ctx, prior):
    """Keep the inherited row order, independently of any newly focused screen."""
    from grammosaic.assistant.tasks.actions import register_reference
    from grammosaic.assistant.workflows.object_facts import large_table_position

    for index, target in enumerate(prior["targets"]):
        if large_table_position(target):
            address = {"kind": "previous_subject", "request": target}
            yield str(index), register_reference(ctx, address)


def visualization_reader(request):
    """Use the frozen selection and the same denominator on screen and on a later turn."""
    args = fields(
        request,
        "visualization_id",
        "reading",
        "coverage",
        "observation_material_id",
        "matrix_base",
        "selection_mode",
        "site_indices",
        "missing_scope",
    )
    if (pattern := request.get("missing_pattern")) is not None:
        args["missing_pattern"] = [
            {"column_id": column, "reason": reason} for column, reason in pattern.items()
        ]
    elif request.get("coverage") is None and request.get("object_keys"):
        args["object_keys"] = request["object_keys"]
    return {"tool": "workspace.visualization.read", "arguments": args}


def object_readings(service, ctx, screen, *, code_writes=CODE_WRITES):
    """Attachments take precedence. A passive page remains a location, never an instruction."""
    subjects = [(item["request"], item.get("value"), "attachment") for item in ctx.references]
    if not subjects and screen:
        subjects.append((screen, None, "screen"))
    readings = []
    for ref, captured, source in subjects:
        try:
            if ref["kind"] == "literature" and ref.get("identity"):
                from grammosaic.research.publication import pinned_passage

                reading = pinned_passage(service.config, ref)
            elif ref["kind"] == "literature" and ref.get("source_ref"):
                try:
                    reading = literature_selection(service, ctx, ref["source_ref"])
                except ValueError:
                    reading = {"status": "unavailable"}
            elif ref["kind"] == "common_sample" and captured is None:
                from grammosaic.assistant.workflows.object_facts import common_sample_locator
                from grammosaic.research.common_samples import read_sample_location
                from grammosaic.research.discussion_contracts import CommonSampleReference

                selection = CommonSampleReference.model_validate(ref)
                value = read_sample_location(
                    service,
                    ctx.owner,
                    ctx.research_id,
                    selection.sample_ref,
                    selection.sample_reading,
                    source_record=selection.source_record,
                )
                reading = common_sample_locator("exploration.sample", value, include_source=True)
                if selection.sample_reading and selection.sample_reading.member_index is not None:
                    reading.update(sample_reading=ref["sample_reading"], members=value["members"])
            elif source == "screen" and ref["kind"] == "exploration" and ref.get("matrix_base"):
                from grammosaic.assistant.workflows.sample_feedback import matrix_location

                reading = {
                    **matrix_location(ref, ref["query"]),
                    **fields(ref, "selection_mode", "selection_label", "common_sample_ref"),
                }
            elif ref["kind"] == "upload":
                from grammosaic.research.files import read_file

                item = captured or read_file(service, ctx.owner, ctx.research_id, ref["file_id"])
                if item["sha256"] != ref["sha256"]:
                    reading = {"status": "unavailable"}
                else:
                    reading = {
                        **fields(item, "filename", "purpose", "archive"),
                        **upload_access(item, ref),
                    }
            elif ref["kind"] == "material":
                material_id = ref["material_id"]
                if source == "attachment":
                    if not captured or not captured.get("adoption"):
                        continue
                    reading = {"distribution_read": {
                        "tool": "exploration.read",
                        "arguments": {"query": {
                            "variables": [material_id], "input_materials": [captured],
                        }},
                    }}
                elif digest := ref.get("adoption_digest"):
                    reading = {"read": {
                        "tool": "measurement.read",
                        "arguments": {"material_id": material_id, "adoption_digest": digest},
                    }}
                else:
                    continue
            elif ref["kind"] == "code" and (ref.get("artifact_name") or "").endswith(".view.json"):
                if captured and captured.get("scope") == "selection":
                    continue  # Frozen marks, axes and source rows are in requested_reads.
                reading = code_chart(service, ctx, ref, captured)
            elif ref["kind"] == "code" and (ref.get("artifact_name") or "").lower().endswith(
                (".csv", ".tsv", ".xlsx")
            ):
                if captured:
                    continue  # A cited table already has its frozen requested_read.
                from grammosaic.research.code import read_run_fields

                # Resolve the program at this run, without opening the artifact or inputs.
                project = read_run_fields(
                    service, ctx.owner, ctx.research_id, ref["run_id"], "project",
                )["project"] if service is not None else None
                reading = artifact_access(
                    ref["run_id"], ref["artifact_name"], ref.get("row_indices"),
                    code_writes=code_writes, project=project,
                )
            elif ref["kind"] == "visualization" and captured is None:
                from grammosaic.research.visualizations import saved_reading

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
                else:
                    reading = saved_reading(
                        service, ctx.owner, ctx.research_id, ref["visualization_id"]
                    )
                reading["read"] = visualization_reader(ref)
            else:
                continue  # Other explicit selections already have a captured requested_read.
        except (GrammosaicError, FileNotFoundError):
            # Keep the question usable when its original object is unavailable.
            reading = {"status": "unavailable"}
        readings.append({"source": source, "kind": ref["kind"], **reading})
    return readings
