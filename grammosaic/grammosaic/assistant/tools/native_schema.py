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
    return strict_schema(result, require_all=strict)


def control_parameters(model):
    schema = model_parameters(model)
    schema["properties"].pop("kind", None)
    schema["required"] = [key for key in schema.get("required", []) if key != "kind"]
    return schema


def execution_parameters(schema, profile):
    """Project the same executor onto the active bindings, without changing validation."""
    fields = schema["properties"]
    for name in ("assessment", "cases", "case_keys"):
        fields.pop(name)
    kinds = profile - {"script"}
    instructions = []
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
                "complete_file mounts the whole upload. Respect any selected sheet or rows."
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
    if "script" not in profile and "run_input" not in kinds:
        for name in ("workspace_entry", "workspace_snapshot", "inherit_inputs_from_run_id",
                     "repeat_run_id", "fresh_inputs"):
            fields.pop(name)
    else:
        instructions.append(
            "For a script use workspace_entry or a pinned workspace_snapshot, retaining its "
            "inputs and helpers unless you choose fresh_inputs."
        )
        if "run_input" in kinds:
            instructions.append("To rename a frozen input, keep input_name fixed and change name.")
    return " ".join([
        "Run Python or R on the current material. Save artifacts with provenance. "
        "research_methods supports Bernoulli, Gaussian and ordinal regression.",
        *instructions,
        "For other inputs, variants, or isolated prediction assessment, expand this same "
        "operation with tools(names=['code execution']).",
    ])
