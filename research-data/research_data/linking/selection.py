"""Index lookups shared by the geographic and phylogenetic association stores."""

from ..selection import identifiers


def _selection(connection, table, field, values, description):
    """Validate the full list before yielding any row or applying other filters."""
    selected = identifiers(values)
    if not selected:
        return "0", []
    condition = field + " IN (" + ",".join("?" for _ in selected) + ")"
    known = connection.execute(f"SELECT DISTINCT {field} FROM {table} WHERE {condition}", selected)
    if missing := set(selected).difference(row[0] for row in known):
        raise KeyError(f"Unknown {description}: {sorted(missing)}")
    return condition, selected


def object_records(connection, source, object_ids, collection_ids, *, eligible_only=False):
    """Check each identity against the complete object catalog before intersection."""
    conditions = ["eligible=1"] if eligible_only else []
    parameters = []
    for field, values, description in (
        ("source", source, "sources"),
        ("object_id", object_ids, "namespaced object IDs"),
        ("collection_id", collection_ids, "society collections"),
    ):
        if values is not None:
            condition, ids = _selection(connection, "objects", field, values, description)
            conditions.append(condition)
            parameters.extend(ids)
    where = " AND ".join(conditions) or "1"
    sql = f"SELECT data FROM objects WHERE {where} ORDER BY rowid"
    for (data,) in connection.execute(sql, parameters):
        yield data


def reference_records(connection, reference_ids, description):
    """Yield selected JSON records in the store's canonical reference order."""
    condition, parameters = "1", ()
    if reference_ids is not None:
        condition, parameters = _selection(
            connection, "refs", "reference_id", reference_ids, description
        )
    sql = f"SELECT data FROM refs WHERE {condition} ORDER BY reference_id"
    for (data,) in connection.execute(sql, parameters):
        yield data
