"""Identify a cited contribution independently of its container and reading position."""

from research_literature.catalog.bibliography import doi


def contribution(source, work):
    """Return the identifiable work and the attribution suitable for its byline."""
    chapter = source.get("chapter") or {}
    if not isinstance(chapter, dict):
        return None, work
    # Keeping the whole volume on the shelf does not credit its editors for a chapter.
    if (
        chapter
        and work.get("work_id")
        and work["work_id"] in (source.get("work_id"), source.get("canonical_work_id"))
    ):
        work = {}
    if url := chapter.get("url"):
        return ("url", url), work
    if identity := work.get("work_id"):
        return ("work", identity), work
    library_id = source.get("canonical_work_id") or source.get("work_id")
    if chapter:
        if library_id and chapter.get("id"):
            return ("chapter", library_id, str(chapter["id"])), work
        return None, work
    if library_id:
        return ("work", library_id), work
    if not source.get("upload_id") and not source.get("doi_conflict"):
        if identifier := doi(source.get("doi")) or doi(source.get("url")):
            return ("doi", identifier), work
        # A public definition may point directly to a chapter served by another reader.
        if source.get("url") and not source.get("doi"):
            return ("url", source["url"]), work
    return None, work


def bibliography_entry(source, work, reference):
    """Keep the original bibliography's display grouping for unidentified sources."""
    identity, work = contribution(source, work)
    if identity:
        return identity, work
    chapter = source.get("chapter") or {}
    identifier = (
        "upload:" + str(source["upload_id"]) + ":" + str(source.get("sha256", ""))
        if source.get("upload_id")
        else source.get("work_id") or source.get("doi")
    )
    durable = str(identifier).strip().lower() if identifier else str(source.get("url") or "")
    if not durable and not chapter:
        return ("unidentified", reference), work
    return (
        durable,
        "" if durable else str(source.get("title", "")),
        "" if durable else str(source.get("authors", "")),
        "" if durable else str(source.get("year", "")),
        str(chapter.get("id") or chapter.get("title") or ""),
    ), work
