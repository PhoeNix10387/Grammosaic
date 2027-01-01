"""Short names for saved readings in an answer. Never fetch the original rows here."""

from sqlalchemy import JSON, case, func, select

from grammosaic.research.code_basis import array_fields
from grammosaic.storage.workspace import ArtifactRow, TaskRow


def _features():
    """Keep array positions, including the distinction between [] and an unknown result."""
    items = func.json_each(ArtifactRow.payload, "$.data.value.items").table_valued("value")
    item = items.c.value
    observations = func.json_each(item, "$.observations").table_valued("value")
    ids = (
        select(func.json_group_array(func.json_object(
            "observation_id", func.json_extract(observations.c.value, "$.observation_id"),
            "ordinal", func.json_extract(observations.c.value, "$.source_location.ordinal"),
        )))
        .select_from(observations).correlate(items).scalar_subquery()
    )
    feature = func.json_object(
        "object_id", func.json_extract(item, "$.object_id"),
        "measurement_id", func.json_extract(item, "$.measurement_id"),
        "name", func.json_extract(item, "$.name"),
        "observations", func.json(case((func.json_type(item, "$.observations") == "array", ids))),
    )
    return (
        select(func.json_group_array(feature, type_=JSON))
        .select_from(items).correlate(ArtifactRow).scalar_subquery()
    )


def reading_headers(session, research_id, roots):
    """One projection for uncaptioned evidence, from the same study and receipt edition."""
    if not roots:
        return {}
    payload = ArtifactRow.payload
    tool = payload["tool"].as_string()
    kind = func.json_extract(payload, "$.data.value.kind")
    features = kind.in_(("objects", "object_features")) & (
        func.json_type(payload, "$.data.value.items") == "array"
    )
    fields = {
        "offset": "offset", "next_offset": "next_offset", "total": "total",
        "filters": "summary.filters", "object_id": "summary.object.object_id",
        "name": "summary.object.name", "source": "source_location.source.source",
        "variable": "observation.variable_id", "observation_id": "observation.observation_id",
        "language": "language.name", "language_id": "language.language_id",
        "society": "society.name", "society_id": "society.society_id",
        "observed_language": "observation.language_id",
        "observed_society": "observation.society_id",
    }
    query = (
        select(
            ArtifactRow.ref, tool, kind,
            array_fields(ArtifactRow, "data.items", {
                "id": "measurement.id", "name": "definition.name",
                "variable": "source_details.variable.name",
            }),
            case((features, _features())),
            payload["input"]["measurement_ids"],
            func.json_extract(
                payload, *("$.data.value." + path for path in fields.values()), type_=JSON,
            ),
        )
        .join(TaskRow, TaskRow.id == ArtifactRow.task_id)
        .where(
            TaskRow.research_id == research_id, ArtifactRow.ref.in_(roots),
            payload["research_id"].as_string() == research_id,
            payload["result_ref"].as_string() == ArtifactRow.ref,
            payload["status"].as_string() == "ok",
            tool.in_(("data.connections", "variables.read", "variables.source")),
        )
        .order_by(TaskRow.id)
    )
    headers = {}
    for ref, tool, kind, variables, items, requested, projected in session.execute(query):
        row = dict(zip(fields, projected, strict=True))
        unit = "society" if row["source"] == "dplace" else "language"
        identity = row[unit + "_id"]
        value = {
            "kind": kind, "items": items, "offset": row["offset"],
            "next_offset": row["next_offset"], "total": row["total"],
            "summary": {
                "filters": row["filters"],
                "object": {"object_id": row["object_id"], "name": row["name"]},
            },
            "observation": {
                "source": row["source"], "variable": row["variable"], "id": row["observation_id"],
                "name": row[unit] if identity and identity == row["observed_" + unit] else None,
            },
        }
        headers.setdefault(ref, {
            "tool": tool, "status": "ok", "input": {"measurement_ids": requested},
            "data": {"value": value, "items": variables},
        })
    return headers


def source_name(source):
    return {"grambank": "Grambank", "wals": "WALS", "dplace": "D-PLACE"}.get(source, source)


def variable_label(*identities):
    sources = {identity.partition(":")[0] for identity in identities}
    if len(sources) == 1 and all(":" in identity for identity in identities):
        keys = "、".join(identity.partition(":")[2] for identity in identities)
        return f"{source_name(sources.pop())} {keys}"
    return "、".join(identities)
