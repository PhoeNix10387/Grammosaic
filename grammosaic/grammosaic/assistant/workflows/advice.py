"""Native question choices reuse the host action and target contracts."""

from copy import deepcopy


def native_choice_schema(definition, target):
    """Show the host's exact target requirements in each native action branch."""
    branches = []
    for action, fields in {
        "read": [],
        "adopt_proposal": ["proposal_id"],
        "execute": ["workspace_plan_id", "workspace_plan_version"],
        "defer": [],
    }.items():
        branch = deepcopy(definition)
        branch["properties"]["action"] = {"type": "string", "const": action}
        if not fields:
            # Reading/discussion/defer have no saved execution target. Let the host's
            # existing empty default apply, rather than asking the model for a dummy object.
            branch["properties"].pop("target", None)
            branch["required"] = [f for f in branch["required"] if f != "target"]
            branches.append(branch)
            continue
        properties = {}
        for field in fields:
            schema = deepcopy(target["properties"][field])
            variants = schema.pop("anyOf", None)
            if variants:
                schema.update(next(v for v in variants if v.get("type") != "null"))
            schema.pop("default", None)
            properties[field] = schema
        branch["properties"]["target"] = {
            "type": "object",
            "properties": properties,
            "required": fields,
            "additionalProperties": False,
        }
        branch["required"] = list(dict.fromkeys([*branch["required"], "target"]))
        branches.append(branch)
    return {"title": definition.get("title", "ResearchChoice"), "anyOf": branches}
