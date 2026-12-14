"""Readable directories of shared research objects; full records remain separately readable."""


def product_meanings(service, research_id, identities):
    """Read saved scientific fields together, without loading observations or manifests.

    The caller has already obtained the owned research directory. These immutable
    definitions describe the saved products, rather than recomputing transformations.
    """
    import json

    from sqlalchemy import func, select

    from grammosaic.app.storage import TransformRow

    fields = {
        "definition": "$.definition",
        "interpretation": "$.interpretation",
        "fixed_parameters": "$.fixed_parameters",
        "estimation_status": "$.estimation_status",
        "counts": "$.counts",
        "scope": "$.command.scope",
    }
    with service.database.session() as session:
        rows = session.execute(
            select(
                TransformRow.variable_id,
                *(func.json_extract(TransformRow.payload, path) for path in fields.values()),
                func.json_array_length(TransformRow.payload, "$.estimation_members"),
                func.json_type(TransformRow.payload, "$.estimation_members"),
                func.json_array_length(TransformRow.payload, "$.application_members"),
                func.json_type(TransformRow.payload, "$.application_members"),
            ).where(
                TransformRow.research_id == research_id,
                TransformRow.variable_id.in_(identities),
            )
        ).all()
    result = {}
    for row in rows:
        values = {
            key: json.loads(value) if key != "estimation_status" and value is not None else value
            for key, value in zip(fields, row[1:7], strict=True)
        }
        values["command"] = {"scope": values.pop("scope")}
        values["estimation_object_count"] = row[7] if row[8] == "array" else None
        values["application_object_count"] = row[9] if row[10] == "array" else None
        result[row[0]] = values
    return result


def current_requirements(requirements):
    """Current guidance only; corrections remain readable on the saved record."""
    return [
        {
            **{
                key: value
                for key, value in item.items()
                if key not in {"history", "source_message"}
            },
            "record_id": f"requirement:{item['id']}:{item['version']}",
        }
        for item in requirements
        if item.get("status", "active") == "active"
    ]


def plan_overview(plan, reading):
    """What is adopted and ready, without expanding the editable scientific definition."""
    from grammosaic.modeling.methods.method_reading import comparison_design

    materials = {item["id"]: item for item in plan["variables"]}
    return {
        **{key: plan[key] for key in ("id", "title", "question", "version")},
        "variables": [
            {
                "id": variable["id"],
                "material_id": variable["material_id"],
                "measurement": materials[variable["material_id"]]["measurement"],
                "scope": materials[variable["material_id"]]["scope"],
                "name": variable["name"],
                "role": variable["role"],
                "categories": [
                    {"label": item["label"], "event": item["event"]}
                    for item in variable["categories"]
                ],
            }
            for variable in reading["variables"]
        ],
        "objective": reading["objective"],
        "comparison_design": comparison_design(plan["definition"]),
        "model": {
            key: plan["definition"].get(key)
            for key in (
                "intercept_prior",
                "terms",
                "parameters",
                "family_heterogeneity",
                "family_decomposition",
            )
        },
        "scope": plan["scope"],
        "planned_outputs": reading["planned_outputs"],
        "method_readiness": reading["method_readiness"],
        "preparation": reading["preparation"],
        "analysis_plan_id": plan["analysis_plan_id"],
        "choice_reasons": plan["choice_reasons"],
        "read": {
            "method": {
                "tool": "workspace.plan.read",
                "arguments": {"plan_id": plan["id"], "part": "method"},
            },
            "definition": {
                "tool": "workspace.plan.read",
                "arguments": {"plan_id": plan["id"], "part": "definition"},
            },
        },
    }


def research_overview(service, owner, research_id, research):
    """One named object view for conversation, whole-research reads and write receipts."""
    products = {p["measurement"]["id"]: p for p in research.get("products", [])}
    names = {}
    if products:
        from sqlalchemy import select

        from grammosaic.app.storage import TransformRow

        with service.database.session() as session:
            inputs = session.scalars(
                select(TransformRow.payload["input_definitions"]).where(
                    TransformRow.research_id == research_id,
                    TransformRow.variable_id.in_(products),
                )
            )
            for definitions in inputs:
                for definition in definitions or []:
                    if definition["id"].startswith("uploaded:"):
                        names[definition["id"]] = definition["name"]

    def variable(measurement):
        identity = measurement["id"]
        if identity not in names:
            names[identity] = (
                products[identity]["name"]
                if identity in products
                else service.evidence.foundation.definition(identity).name
            )
        return {**measurement, "name": names[identity]}

    result = {
        key: research.get(key)
        for key in (
            "id",
            "title",
            "question",
            "goal_origin",
            "notes",
            "version",
            "exclusions",
            "exploration",
        )
    }
    result["analyses"] = research.get("analyses", [])
    result["requirements"] = current_requirements(research.get("requirements", []))
    from grammosaic.research.bibliography import work_summary

    result["literature"] = [
        {
            **work_summary(item),
            "body_read": False,
            "reading_note": (
                "Source metadata with its saved reading scope; use read to recover the "
                "actual observation. This directory does not read page text or adopt its claims."
                if item.get("origin") in {"web", "upload"}
                else "Bibliography only; full text has not been read by this directory."
            ),
            "read": {
                "tool": "literature.read",
                "arguments": {"source_ref": item["source_ref"]},
            }
            if item.get("source_ref")
            else {
                "tool": "literature.contents",
                "arguments": {"document_id": item["document_id"]},
            }
            if item["readable"] and item["document_id"]
            else None,
        }
        for item in research.get("literature", [])
    ]
    result["bag"] = research.get("bag", [])
    shelf_ids = set(result["bag"])
    result["measurement_readings"] = research.get("measurement_readings", {})
    result["materials"] = [
        {
            **{key: item[key] for key in ("id", "name", "measurement", "scope")},
            "in_bag": item["id"] in shelf_ids,
        }
        for item in research.get("materials", [])
    ]
    result["products"] = [
        {
            "measurement": variable(p["measurement"]),
            "name": p["name"],
            "method": p["method"],
            "input_variable_ids": p["input_variable_ids"],
            "inputs": [variable({"id": identity}) for identity in p["input_variable_ids"]],
            "read": {
                "tool": "workspace.transform.read",
                "arguments": {"variable_id": p["measurement"]["id"]},
            },
        }
        for p in products.values()
    ]
    result["reductions"] = [
        {
            **item,
            "inputs": [variable({"id": identity}) for identity in item["input_variable_ids"]],
            "read": {
                "tool": "workspace.reduction.read",
                "arguments": {"calculation_id": item["id"]},
            },
        }
        for item in research.get("reductions", [])
    ]
    result["plans"] = [
        plan_overview(plan, service.plan_reading(owner, research_id, plan))
        for plan in research.get("plans", [])
    ]
    trial = research.get("trial")
    result["trial"] = (
        {
            **{key: trial[key] for key in ("id", "version", "focus")},
            "transform_draft": trial.get("transform_draft"),
            "variables": [
                {**item, "measurement": variable(item["measurement"])}
                for item in trial["variables"]
            ],
        }
        if trial
        else None
    )
    result["delegations"] = [
        {
            **{key: item[key] for key in ("id", "request", "deliverable", "status", "waiting")},
            **{
                key: item[key]
                for key in ("origin", "message_event_id", "source_task_id", "targets", "feedback")
                if key in item
            },
            "plan": {key: item["plan"][key] for key in ("id", "title", "version")}
            if item.get("plan")
            else None,
            **{
                key: item[key]
                for key in ("preparation_job_id", "input_job_id", "run_job_id", "result", "failure")
                if item.get(key) is not None
            },
        }
        for item in research.get("delegations", [])
    ]
    return result
