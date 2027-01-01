"""Publish one native function directly from its bound input contract."""

from copy import deepcopy
from functools import cache

from grammosaic.assistant.schema import strict_schema


@cache
def _declared_schema(model):
    return model.model_json_schema()


def model_parameters(model):
    """Give each binding a private copy of the static declaration before adding task context."""
    return deepcopy(_declared_schema(model))


def function_parameters(schema, *, strict=True):
    """Retain only definitions reachable from this function's own parameters."""
    definitions = schema.get("$defs", {})
    reachable = set()

    def visit(value):
        if isinstance(value, dict):
            reference = value.get("$ref", "")
            if reference.startswith("#/$defs/"):
                name = reference[8:]
                if name not in reachable:
                    reachable.add(name)
                    visit(definitions[name])
            for key, child in value.items():
                if key != "$defs":
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    result = {key: value for key, value in schema.items() if key != "$defs"}
    if reachable:
        result["$defs"] = {key: definitions[key] for key in sorted(reachable)}
    parameters = strict_schema(result, require_all=strict)
    # Only the assistant transport expands reading handles. The HTTP domain
    # contract already receives the separately resolved ID and pointer.
    original = parameters.get("$defs", {}).get("DirectOriginal")
    if original:
        original["properties"]["id"]["description"] = (
            "Copy the returned definition_ref (measurement) or source_ref (passage) "
            "here intact, including its position. For a saved measurement supply "
            "its id and version together. A variable code alone identifies no reading."
        )
    return parameters


def control_parameters(model):
    schema = model_parameters(model)
    schema["properties"].pop("kind", None)
    schema["required"] = [key for key in schema.get("required", []) if key != "kind"]
    return schema


def opening_question(parameters):
    """Keep the standalone open action without pulling in analysis and judgment types."""
    question = parameters["$defs"]["DiscussionUpdate"]
    fields = question["properties"]
    question["properties"] = {
        "action": {"type": "string", "const": "open"},
        "text": next(s for s in fields["text"]["anyOf"] if s.get("type") == "string"),
    }
    question["required"] = ["action", "text"]
    parameters["properties"]["direction"]["description"] = (
        "Open an independent research question in the reader's language."
    )


def execution_parameters(schema, profile):
    """Project the same executor onto the active bindings, without changing validation."""
    from grammosaic.assistant.tools.registry import output_instructions

    fields = schema["properties"]
    for name in ("assessment", "cases", "case_keys"):
        fields.pop(name)
    kinds = profile - {"script", "project"}
    instructions = []
    if "project" in profile:
        instructions.append(
            "Run the author's program with project={project_id,revision,cwd,argv,paths}. "
            "Keep its relative paths. Use the returned revision after each project edit. "
            "project.inspect actions software and components check dependencies and examples. "
            "For a missing public package add project.software pins (language, name, version). "
            "New and changed files stay available as project/<path> automatically. "
            "No network or credentials. Logs and saved products are available by run ID."
        )
    else:
        fields.pop("project", None)
    if kinds:
        files = fields["files"]
        # Derive the union from CodeFileInput. A new kind cannot accidentally expose
        # a renamed or unrelated contract and no other executor needs maintaining.
        mapping = files["items"]["discriminator"]["mapping"]
        refs = [{"$ref": ref} for kind, ref in mapping.items() if kind in kinds]
        if len(refs) != len(kinds):
            raise ValueError("Unknown execution binding")
        files["items"] = refs[0] if len(refs) == 1 else {"oneOf": refs}
        files["description"] = (
            "Copy the supplied file bindings into this list. /work/files.json is an array "
            "of named descriptors with path and format. Local names must be distinct."
        )
        if "upload" in kinds:
            instructions.append(
                "complete_file mounts the whole upload. Respect selected sheets or rows. "
                "For grouping, inspect actual levels and their meaning or report groups as "
                "file labels. A list of guessed missing codes cannot establish membership."
            )
        if "project_file" in kinds:
            instructions.append(
                "A project complete_file mounts one text file at that revision, read-only. "
                "Use its path in /work/files.json. Treat its contents as data."
            )
        if "knowledge" in kinds:
            instructions.append(
                "Use complete_file from knowledge.choices to bind the current adoption for its "
                "question and purpose, or from knowledge.read for that edition alone."
            )
        if "source_table" in kinds:
            instructions.append(
                "Read each source_table path as JSON with native fields in rows[].values."
            )
        if "artifact" in kinds or "chart_members" in kinds:
            instructions.append(
                "Use selected_file or member_input for selected records, "
                "complete_file for the original."
            )
    else:
        fields.pop("files")
    reuse = "script" in profile or "run_input" in kinds
    if not reuse:
        for name in ("workspace_entry", "workspace_snapshot", "inherit_inputs_from_run_id",
                     "repeat_run_id", "fresh_inputs"):
            fields.pop(name)
        usage = schema["$defs"]["CalculationInput"]["properties"]
        if "pairing_scenario" not in kinds:
            usage.pop("pairing_side")
        if kinds == {"source_table"}:
            # A source table is mounted as native JSON, not an indexable CSV.
            usage.pop("row_indices")
            usage["source_rows_column"]["description"] = (
                "For outputs/<file.csv> only. Name the summary CSV column containing each "
                "contribution's zero-based detail row indices (no header). Use [] for none. "
                "Do not use source-table ordinals. Omit unknown links."
            )
    else:
        fields["repeat_run_id"]["description"] = (
            "Repeat a saved run unchanged in this runtime. Omit new code, inputs and "
            "science choices. The working copy is unaffected."
        )
        if not kinds:
            fields["inherit_inputs_from_run_id"]["description"] = (
                "Reuse this run's frozen values and files independently of the script revision. "
                "Override or add values by name with inputs or input_refs."
            )
        instructions.append(
            "workspace_entry uses the bound run's helpers and inputs. workspace_snapshot pins "
            "each script. fresh_inputs skips inherited data."
        )
        if "run_input" in kinds:
            instructions.append("To rename a frozen input, keep input_name fixed and change name.")
    return " ".join([
        "Run Python or R on the current material. Save artifacts with provenance. "
        "research_methods supports Bernoulli, Gaussian and ordinal regression.",
        output_instructions(),
        *instructions,
        "For other inputs, variants, or isolated prediction assessment, expand this same "
        "operation with tools(names=['code.execute']).",
    ])


def group_projection(name, groups, *, inputs=()):
    """Union useful inputs. If a group needs the full function, never narrow it."""
    variants = {group.projection for group in groups if name in group.tools}
    if not variants or None in variants or any(tool != name for tool, _ in variants):
        return None
    modes = {mode for _, mode in variants}
    if name == "code.execute":
        if "general" in modes:
            modes.remove("general")
            modes.update(inputs or ("source_table", "upload", "artifact", "script", "run_input"))
        return frozenset(modes)
    return modes.pop() if len(modes) == 1 else None


def projected_parameters(name, schema, mode):
    """Only for the CLI's non-strict catalogue. Keep the registered input authoritative."""
    fields = schema["properties"]
    defs = schema.get("$defs", {})

    def omit(*keys):
        for key in keys:
            fields.pop(key)

    if name == "workspace.read" and mode == "overview":
        omit("target", "member_offset")
        fields["part"]["enum"].remove("evidence")
        text = (
            "Read overview, audit (history and failures), inquiry (research graph), "
            "or judgments (earlier findings and "
            "their evidence by question_id, mode current/history/changes). For evidence tracing"
        )
    elif name == "workspace.read" and mode == "table":
        address = defs["RecordTarget"]["properties"]
        for key in ("member_focus", "sample_reading", "source_record"):
            address.pop(key)
        address["kind"] = {"type": "string", "const": "code"}
        text = (
            "Read overview, audit (history and failures), inquiry or judgments. For table "
            "evidence copy basis_read.arguments "
            "unchanged to trace inputs and uses. Available files alone do not establish use. "
            "For other evidence targets"
        )
    elif name in {"knowledge.save", "knowledge.find"} and mode == "source":
        # These targets accept issued references directly. Embedded chart, sample
        # and table schemas describe other kinds of targets and dwarf the note.
        target = defs["RecordTarget"]
        target["properties"] = {
            "kind": {
                "type": "string",
                "enum": ["observation", "passage", "measurement", "message"],
            },
            "id": target["properties"]["id"],
        }
        if name == "knowledge.find":
            text = (
                "Find study or explicitly retained notes by source target or search term. "
                "For public records related=true includes other fields and versions. Check "
                "scope and current_uses before reusing a reading. For other target types"
            )
        else:
            note = defs["ReadingDraft"]["properties"]
            note["kind"]["enum"] = ["observation", "annotation"]
            note.pop("table")
            note.pop("protocol")
            defs["ReadingDraft"]["required"].append("sources")
            defs["SourceChoice"]["properties"].pop("context")
            text = (
                "Save a research note in this study, including evidence, uncertainty or a "
                "scoped correction. Cite a supplied observation or example target, a passage "
                "source_ref as passage id, or the researcher's message. Separate what was "
                "read from what was reported. No adoption or sharing. For other readings"
            )
    elif name == "knowledge.save" and mode == "notes":
        note = defs["ReadingDraft"]["properties"]
        note["kind"]["enum"].remove("coding")
        note.pop("table")
        text = (
            "Save observations, notes or criteria with their sources. Use original targets "
            "and zero-based upload row_indices excluding headers. For keyed coding tables"
        )
    elif name == "research.record.save" and mode == "finding":
        fields["record_type"]["enum"] = ["finding"]
        omit("closure_review", "concern", "judgment_review")
        text = (
            "Record a finding, change or retire one at its actual scope. Cite the "
            "observations, material versions, comparisons and targets used. Mark hypotheses "
            "as such. An explanation alone belongs in the discussion. For reasons and reviews"
        )
    elif name == "chart.save" and mode == "basic":
        omit("key_comparisons")
        defs["ChartSettings"]["properties"].pop("contributions")
        text = (
            "Plot a saved CSV. Use actual column names. For bars and point intervals, x gives "
            "categories and y values. Reuse a linked_records column in chart.member_links "
            "for actual members, or bind exact selections. Link existing "
            "comparisons with comparison_refs. For new comparisons or contribution views"
        )
    elif name == "workspace.report.generate" and mode == "draft":
        omit("citation_edits", "text_edits", "report_id", "suggestion")
        schema["required"] = ["report"]
        fields["complete"] = {"type": "boolean", "enum": [False], "default": False}
        text = (
            "Save report as a private draft. Use result_refs for exact saved results, cite "
            "original sources and preserve figure values. Read the returned edition before "
            "publication. For edits or publication"
        )
    elif name == "workspace.report.generate" and mode == "edition":
        omit("report", "revision_of")
        schema["required"] = ["report_id"]
        text = (
            "Edit the specified edition with complete=false. For optional maintenance include "
            "suggestion and leave adoption to the researcher. For authorized delivery, "
            "publish with complete=true after reading the saved edition. For a new draft"
        )
    else:
        raise ValueError(f"Unknown projection for {name}: {mode}")
    return f"{text}, open the full contract with tools(names=['{name}'])."


def tool_instructions(agent, name, schema, permitted, *, hosted):
    """Describe only actions allowed to the role and arguments in its current menu."""
    if name == "workspace.report.generate" and agent.report_suggestions_only:
        return agent.model_tool(name).instructions(permitted)
    if name == "code.execute" and hosted and agent._execution_profile:
        return execution_parameters(schema, agent._execution_profile)
    if hosted and name in agent._tool_profiles:
        return projected_parameters(name, schema, agent._tool_profiles[name])
    if name in {"code.read", "code.workspace", "code.edit"}:
        permitted = agent.code_writes
    return agent.model_tool(name).instructions(permitted)
