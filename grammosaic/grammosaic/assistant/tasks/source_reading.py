"""Project book readings for the workspace, keeping the original shards untouched."""

import logging
import sqlite3

from grammosaic.research.publication import native_table


def measurement_links(publication, catalog):
    """Only the installed source edition may be offered as a live measurement."""
    from grammosaic.data.sources.foundation import source_version

    database = publication["database"]
    available = False
    foundation = getattr(catalog, "foundation", None)
    if foundation is not None and publication["measurements"]:
        try:
            with foundation.open(database) as reader:
                available = source_version(reader) == publication["version"]
        except (KeyError, ValueError, OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("Source unavailable for publication: %s", database)
    rows = []
    for row in publication["measurements"]:
        identifier = f"{database}:{row['variable_id']}"
        rows.append({
            "variable_id": row["variable_id"],
            "name": row["name"],
            "card_id": identifier if available and identifier in catalog.cards else None,
        })
    return {**publication, "measurements": rows}


def present_book(value, library, catalog):
    """Keep directory browsing and an explicitly selected position separate."""
    source, page = value["source"], value["content"]
    if source.get("location_kind") != "chapter" or page.get("view") == "overview":
        return
    # When browsing across authored contributions, use the first visible chapter
    # only for the reader header. Citations and tool receipts remain per passage.
    units = page.get("units") or []
    focus = page.get("hit") or (units[0] if units else None)
    if focus and focus.get("chapter") and not source.get("chapter"):
        source["chapter"] = focus["chapter"]
        source["publication"] = library.concordance.related(source["document_id"], focus)
    if info := source.get("publication"):
        source["publication"] = measurement_links(info, catalog)
    for unit in [*units, *page.get("adjacent_blocks", []), *page.get("related_units", []),
                 *([page["hit"]] if page.get("hit") else [])]:
        unit.update(native_table(unit))
        if unit.get("text"):
            unit.pop("raw", None)
            unit.pop("segments", None)
