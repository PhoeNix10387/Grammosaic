"""Native society collection identity and installed matching availability."""


def society_collection(card, native_collection_ids):
    """A measurement contribution names a population only if societies declare it."""
    contribution = card.source_metadata.get("parameter", {}).get("Contribution_ID")
    return contribution if contribution in native_collection_ids else None


def installed_collections(handle, language_source=None):
    """Expose installed matching collections with names from their original source cards."""
    with handle.connect() as db:
        ids = [
            row[0]
            for row in db.execute(
                "SELECT DISTINCT collection_id FROM matching_profiles "
                "WHERE (? IS NULL OR source=?) ORDER BY collection_id",
                (language_source, language_source),
            )
        ]
        names = dict(
            db.execute(
                "SELECT DISTINCT "
                "json_extract(payload, '$.source_metadata.context.contribution.ID'), "
                "json_extract(payload, '$.source_metadata.context.contribution.Name') "
                "FROM variables WHERE json_extract(payload, '$.database')='dplace'"
            )
        )
    return [
        {"id": identity, "name": names.get(identity) or identity}
        for identity in ids
    ]
