"""Reader index of actual web passages, independent of search leads and attribution."""

import json

from sqlalchemy import func, literal_column, select

from grammosaic.platform.contracts import Model
from grammosaic.research.passages import verification_only, verification_title
from grammosaic.research.source_locations import web_source
from grammosaic.storage.workspace import ArtifactRow, EventRow, TaskRow


class WebPosition(Model):
    reference: str
    page: int | None = None
    line: int | None = None
    section: str | None = None
    hit: bool = False


class WebDocument(Model):
    title: str
    url: str
    positions: list[WebPosition]


def saved_verification_only(session, task_id, ref, title):
    """Keep normal access indexes metadata-only. A title alone cannot exclude a page."""
    if not verification_title(title):
        return False
    value = session.scalar(select(ArtifactRow.payload["data"]["value"]).where(
        ArtifactRow.task_id == task_id, ArtifactRow.ref == ref,
    ))
    return verification_only(value)


def web_candidates(service, owner, research_id, *, task_id, current):
    """Locate saved native leads and acquired editions without loading article bodies."""
    from grammosaic.research.task_history import parent_links

    candidates = {}
    payload = ArtifactRow.payload
    tool = func.json_extract(payload, literal_column("'$.tool'"))
    status = func.json_extract(payload, literal_column("'$.status'"))

    def field(path, fallback):
        return func.coalesce(
            func.json_extract(payload, "$.data.value." + path),
            func.json_extract(payload, "$.data.value." + fallback),
        )

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        query = (
            select(
                ArtifactRow.task_id, ArtifactRow.ref, tool,
                field("url", "source.url"), field("title", "source.title"),
                field("citation.doi", "source.doi"), field("reading_scope", "reading.scope"),
            )
            .join(TaskRow)
            .where(
                TaskRow.research_id == research_id, status == "ok",
                tool.in_(("literature.web", "web.fetch")),
            )
            .order_by(ArtifactRow.task_id, ArtifactRow.ref)
        )
        if task_id:
            branch = parent_links(session, research_id, task_id, task_id)
            query = query.where(TaskRow.id.in_(branch))
        for task, ref, name, url, title, doi, scope in session.execute(query):
            if name == "web.fetch" and saved_verification_only(session, task, ref, title):
                continue
            candidates[ref] = name, url, title, doi, scope
    for ref, receipt in current.items():
        name = receipt.get("tool")
        if (
            name not in {"literature.web", "web.fetch"} or receipt.get("status") != "ok"
            or receipt.get("research_id") != research_id
        ):
            continue
        page = receipt["data"]["value"]
        if name == "web.fetch" and verification_only(page):
            continue
        source = page.get("source") or page
        candidates[ref] = (
            name, source.get("url"), source.get("title"),
            (page.get("citation") or source).get("doi"),
            page.get("reading_scope") or (page.get("reading") or {}).get("scope"),
        )
    for ref, (name, url, title, identifier, scope) in candidates.items():
        if address := web_source(url, title):
            yield {
                "origin": name, "url": url, "title": address["title"],
                "doi": identifier or address.get("doi"),
                "saved_scope": scope or "citation_only", "result_ref": ref,
            }


def web_documents(service, owner, research_id, task_id=None):
    """Only project locations. A separate owned trace retrieves the selected text."""
    from grammosaic.research.task_history import parent_links

    with service.database.session() as session:
        service.require_owner(session, owner, research_id)
        event = EventRow.payload["data"]
        value = ArtifactRow.payload["data"]["value"]
        receipts = (
            select(ArtifactRow.ref)
            .select_from(TaskRow)
            .join(EventRow, TaskRow.id == EventRow.task_id)
            .join(
                ArtifactRow,
                (ArtifactRow.task_id == TaskRow.id)
                & (ArtifactRow.ref == event["result_ref"].as_string()),
            )
            .where(
                TaskRow.research_id == research_id,
                EventRow.generation == TaskRow.generation,
                EventRow.payload["kind"].as_string().in_(("tool_completed", "evidence_reused")),
                event["status"].as_string() == "ok",
            )
            .order_by(EventRow.id)
        )
        if task_id:
            branch = parent_links(session, research_id, task_id, task_id)
            receipts = receipts.where(TaskRow.id.in_(branch))
        pages = {}
        for task, ref, url, title in session.execute(
            receipts.with_only_columns(
                ArtifactRow.task_id, ArtifactRow.ref,
                value["url"].as_string(), value["title"].as_string(),
            ).where(event["tool"].as_string() == "web.fetch")
        ):
            if saved_verification_only(session, task, ref, title):
                continue
            if address := web_source(url, title):
                pages[ref] = WebDocument(url=url, title=address["title"], positions=[])
        if not pages:
            return []
        positions = {}
        # Project the keys only. Search outlines and matches without returned text
        # are not reads. A second lookup of a block may add a direct search hit.
        texts = func.json_each(ArtifactRow.payload, "$.data.value.original_text").table_valued(
            "key", "value"
        )
        keys = (
            select(func.json_group_array(texts.c.key))
            .where(func.length(texts.c.value) > 0)
            .scalar_subquery()
        )
        for refs, places, returned in session.execute(
            receipts.with_only_columns(value["matched_passages"], value["locations"], keys).where(
                event["tool"].as_string() == "evidence.find_passages"
            )
        ):
            present = set(json.loads(returned))
            for ref, place in zip(refs or (), places or (), strict=True):
                root, _, path = ref.partition("#")
                if (
                    root not in pages
                    or ref not in present
                    or not path.startswith("/data/value/passages/")
                ):
                    continue
                if ref in positions:
                    positions[ref].hit |= bool(place.get("hit_lines"))
                    continue
                section = place.get("section_path") or []
                position = WebPosition(
                    reference=ref,
                    page=place.get("page"),
                    line=place.get("start_line"),
                    section=section[-1] if section else None,
                    hit=bool(place.get("hit_lines")),
                )
                positions[ref] = position
                pages[root].positions.append(position)
        return [doc for doc in pages.values() if doc.positions]


def _page_text(blocks):
    """Join extracted PDF blocks without doubling line breaks from the reader."""
    return "".join(
        block if block.endswith(("\n", "\r")) else block + "\n"
        for block in blocks if block
    ).strip("\r\n")


def web_excerpt(saved, pointer, *, include_page=False):
    """Project the exact selection with its immediate reading context, never a fresh download."""
    from grammosaic.research.evidence_readings import public_document_reading
    from grammosaic.research.passages import split_span

    if saved.get("tool") != "web.fetch":
        return None
    reading = public_document_reading(saved, pointer)
    if not reading or reading["reading"]["scope"] not in {"page_read", "abstract_only"}:
        return None
    location = reading["reading"].get("location") or {}
    index = location.get("passage_index")
    if index is None:
        if pointer == "/data/value/passages":
            page = saved["data"]["value"]
            first_heading = next((
                i for i, place in enumerate(page.get("locations") or []) if place.get("heading")
            ), 0)
            return {
                "url": reading["source"]["url"],
                "title": reading["source"]["title"],
                "collection": True,
                "format": page.get("format"),
                "scope": reading["reading"]["scope"],
                "first_heading": first_heading,
                "location": {},
            }
        return None
    page = saved["data"]["value"]
    units = page["passages"]
    _, span = split_span(pointer)
    start, end = span or (0, len(units[index]))
    # Keep the surrounding lines of a selected span in the same text block.
    # Adjacent blocks only supply context, never part of the marked quotation.
    before = units[index][:start].splitlines(keepends=True)
    after = units[index][end:].splitlines(keepends=True)
    places = page.get("locations") or []

    def adjacent(i, previous):
        if i < 0 or i >= len(units) or (places and places[i].get("page") != location.get("page")):
            return ""
        lines = units[i].splitlines(keepends=True)
        return "".join(lines[-2:] if previous else lines[:2])

    excerpt = {
        "url": reading["source"]["url"],
        "title": reading["source"]["title"],
        "scope": reading["reading"]["scope"],
        "location": location,
        "before": "".join(before[-2:]) if before else adjacent(index - 1, True),
        "after": "".join(after[:2]) if after else adjacent(index + 1, False),
    }
    # Only a saved PDF has physical pages. Stay within the selected page and
    # keep unquoted context separate from the addressable, immutable span.
    number = location.get("page")
    if page.get("format") != "pdf" or not number or len(places) != len(units):
        return excerpt
    left = right = index
    while left and places[left - 1].get("page") == number:
        left -= 1
    while right + 1 < len(places) and places[right + 1].get("page") == number:
        right += 1
    prefix = start + sum(len(units[i]) for i in range(left, index))
    suffix = len(units[index]) - end + sum(len(units[i]) for i in range(index + 1, right + 1))
    if prefix > len(excerpt["before"]) or suffix > len(excerpt["after"]):
        excerpt["more_on_page"] = True
        if include_page:
            excerpt["before"] = _page_text([*units[left:index], units[index][:start]])
            excerpt["after"] = _page_text([units[index][end:], *units[index + 1:right + 1]])
    return excerpt
