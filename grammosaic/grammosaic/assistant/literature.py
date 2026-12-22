"""Research retrieval priorities shared by assistant tools and the workbench."""


def search_literature(search, arguments):
    """Let the shared reader apply relevance, curation and grouping in one scope."""
    return search(**{"prefer_p1": True, **arguments})


def catalogue_literature(library, **arguments):
    """Show priority works first while retaining the library's stable order within each tier."""
    items = library.catalogue(**arguments)
    return sorted(items, key=lambda item: (
        not item.get("matched_chapters"), item["classification"].get("priority") != "P1"
    ))
