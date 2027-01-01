"""Pure CLDF Source-cell readings for the data store and isolated study scripts."""


def citation_strings(raw):
    """Accept a raw CLDF cell or its decoded list, preserving page locators."""
    if raw is None:
        return []
    parts = raw.split(";") if isinstance(raw, str) else raw
    return [part.strip() for part in parts if part and part.strip()]


def cited_works(cell):
    """Return local bibliography IDs, without converting locators into separate works.

    A key is scoped to the same bibliography. An empty list leaves the source unknown.
    Keep the original cell to look up pages or examine the basis of the coding.
    """
    works = {part.partition("[")[0].strip() for part in citation_strings(cell)}
    return sorted(works - {""})
