"""Research retrieval priorities shared by assistant tools and the workbench."""


def search_literature(search, arguments):
    """Prefer P1 within the requested scope, then fill by relevance without excluding works."""
    arguments = dict(arguments)
    prefer_p1 = arguments.pop("prefer_p1", True)
    limit = arguments.get("limit", 20)
    if limit <= 0:
        return []
    preferred = search(**arguments, priority="P1") if prefer_p1 else []
    if len(preferred) >= limit:
        return preferred
    seen = {item["hit"]["ordinal"] for item in preferred}
    return (
        preferred + [item for item in search(**arguments) if item["hit"]["ordinal"] not in seen]
    )[:limit]


def catalogue_literature(library, **arguments):
    """Show priority works first while retaining the library's stable order within each tier."""
    items = library.catalogue(**arguments)
    return sorted(items, key=lambda item: item["classification"].get("priority") != "P1")
