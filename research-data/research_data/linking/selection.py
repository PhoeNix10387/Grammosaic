"""Index lookups shared by the geographic and phylogenetic association stores."""


def require_objects(connection, object_ids):
    """Check identity independently of source, collection and eligibility filters."""
    if not object_ids:
        return
    selected = set(object_ids)
    markers = ",".join("?" for _ in selected)
    known = connection.execute(
        f"SELECT object_id FROM objects WHERE object_id IN ({markers})", tuple(selected)
    )
    if missing := selected.difference(row[0] for row in known):
        raise KeyError(f"Unknown namespaced object IDs: {sorted(missing)}")


def reference_records(connection, reference_ids, description):
    """Yield selected JSON records in the store's canonical reference order."""
    pending = set()
    parameters = ()
    query = "SELECT reference_id,data FROM refs"
    if reference_ids is not None:
        pending = {reference_ids} if isinstance(reference_ids, str) else set(reference_ids)
        if not pending:
            return
        parameters = tuple(pending)
        query += " WHERE reference_id IN (" + ",".join("?" for _ in parameters) + ")"
    for ref_id, data in connection.execute(query + " ORDER BY reference_id", parameters):
        pending.discard(ref_id)
        yield data
    if pending:
        raise KeyError(f"Unknown {description}: {sorted(pending)}")
