"""Model-facing projections of literature searches, locations and saved passages."""

import json
import re

from research_literature.catalog.bibliography import doi
from research_literature.reading.chunks import navigation_kind

from grammosaic.assistant.workflows.analysis_evidence import evidence_read
from grammosaic.research.library_readings import library_page
from grammosaic.research.passages import document_outline, reading_lines, source_units


def pdf_layout_info(page, root):
    """A text search can miss a figure or table even on a nonempty PDF page."""
    pages = page.get("visual_gap_pages") or []
    count = page.get("visual_gap_page_count")
    if not pages and not count and not page.get("visual_gap") and not any(
        isinstance(item, dict) and item.get("visual_gap")
        for field in ("locations", "items", "pages") for item in page.get(field) or ()
    ):
        return {}
    info = {
        "visual_gap_note": (
            "Marked PDF pages have visible content outside the extracted text. "
            "Tables or figures may be missing. Check the page image or another edition "
            "before interpreting an apparent absence."
        ),
    }
    if count:
        info["visual_gap_page_count"] = count
        info["visual_gap_note"] = (
            "This search covers extracted text only. Some pages may have untranscribed "
            "content even if there are no hits. Use the file status to locate those pages."
        )
    if pages:
        info["visual_gap_pages"] = pages[:16]
        if len(pages) > 16:
            info["visual_gap_page_count"] = len(pages)
            info["visual_gap_pages_ref"] = root + "#/data/value/visual_gap_pages"
    return info


def passage_matches_view(result):
    """Keep every selection with its wording. Share only identical section paths."""
    page = result["data"]["value"]
    positions = page["locations"]
    per_passage = {"matched_passages", "locations", "original_text"}
    info = {k: v for k, v in page.items() if k not in per_passage}
    info.update(pdf_layout_info(page, result["result_ref"]))
    common = positions[0].get("section_path") if len(positions) > 1 else None
    if common and all(where.get("section_path") == common for where in positions):
        info["common_section_path"] = common

    passages = []
    for ref, where in zip(page["matched_passages"], positions, strict=True):
        location = dict(where)
        path = location.get("section_path")
        if path and location.get("section") == " / ".join(path):
            del location["section"]
        if "common_section_path" in info:
            del location["section_path"]
        # A document unit is addressed by the source_ref, including any exact
        # character range. Keep the extraction ID in the original locator list.
        if "#/data/value/units/" in ref and str(location.get("id")).startswith("unit:"):
            del location["id"]
            info["full_locations_ref"] = result["result_ref"] + "#/data/value/locations"
        hit = {"source_ref": ref, "location": location}
        if "original_text" in page:
            hit["text"] = page["original_text"][ref]
        passages.append(hit)
    return {**result, "data": {"value": {**info, "passages": passages}}}


def _source_read(identity, **selector):
    return {"tool": "variables.source", "arguments": {"ids": [identity], **selector}}


def publication_view(link):
    """Give the host's exact read selectors. The original stays in its own reading."""
    chapter = link["chapter"]
    identifier = link["database"] + ":" + link["variable_id"]
    return {
        "chapter": {k: chapter[k] for k in ("id", "title", "authors") if chapter.get(k)},
        "scope": link["scope"], "kind": link["kind"],
        "read": {"tool": "literature.read", "arguments": {
            "document_id": link["document_id"], "identity": link["unit_id"], "kind": "units",
        }},
        "sections": [{
            "title": row["title"], "scope": row["scope"],
            **({"shared_by": row["variable_ids"]} if row["scope"] == "group" else {}),
            "read": _source_read(identifier, section_id=row["section_id"]),
        } for row in link["sections"]],
    }


def _bind_directory_links(details):
    """Show the applicability of each section beside its selector, only for a bijection."""
    sections, links = details.get("sections"), details.get("links")
    if not sections or not links or len(sections) != len(links):
        return

    def key(item):
        return item.get("document_id"), item.get("section_id")

    positions = {key(row) for row in sections}
    if len(positions) != len(sections) or any(not all(pair) for pair in positions):
        return
    scope = {
        key(link): {k: v for k, v in link.items() if k not in {"document_id", "section_id"}}
        for link in links
    }
    if positions != scope.keys():
        return
    shared = next(iter(scope.values()))
    if all(value == shared for value in scope.values()):
        details["applies_to_all_sections"] = shared
    else:
        for row in sections:
            row["section_link"] = scope[key(row)]
    del details["links"]


def measurement_sources(result):
    """A directory opens each original directly. A chosen text stays verbatim and citable."""
    items = []
    for index, item in enumerate(result["data"]["items"]):
        base = f"{result['result_ref']}#/data/items/{index}"
        identity = item["measurement"]["id"]
        details = dict(item.get("source_details") or {})
        if link := details.get("publication"):
            publication = publication_view(link)
            # The data source's own directory below includes the exact scopes
            # and selectors. A selected section has already supplied its text.
            publication.pop("sections")
            details["publication"] = publication
        for kind in ("section", "document"):
            if (details.get(kind) or {}).get("text") is not None:
                details["text_read"] = evidence_read(f"{base}/source_details/{kind}/text")
            if directory := details.get(kind + "s"):
                field = kind + "_id"
                details[kind + "s"] = [
                    {
                        **{k: v for k, v in entry.items() if k not in {
                            "content_sha256", "source_version", "source_locator",
                        }},
                        "read": _source_read(identity, **{field: entry[field]}),
                    }
                    for entry in directory
                ]
        if not details.get("section") and not details.get("document"):
            _bind_directory_links(details)
        items.append({**item, "source_details": details, "source_ref": base})
    return {**result, "data": {**result["data"], "items": items}}


def related_measurements(source, *, include_chapter=True):
    info = source.get("publication")
    if not info:
        return {}
    scope = {"passage_scope": info["scope"], "applies_to": info["variable_ids"]}
    if include_chapter:
        scope["chapter_measurements"] = [
            info["database"] + ":" + v["variable_id"] for v in info.get("measurements", [])
        ]
    return scope


def selected_wording(page, root):
    """A complete text reader for this page of units, independent of catalogue offsets."""
    count = sum(
        1 for unit in page["units"] for _ in reading_lines(unit.get("text") or "")
    )
    if not count:
        return {}
    return {
        "text_read": {
            "tool": "evidence.find_passages",
            "arguments": {
                "result_ref": root, "start_line": 1, "limit": count, "include_text": True,
            },
        },
        "reading_note": (
            "Read a phrase or section with locate_text, or use text_read for this page's "
            "wording with citable locations. full_read_ref also expands the extraction and "
            "layout records. next_offset continues the source catalogue."
        ),
    }


def literature_units_view(result):
    page = result["data"]["value"]
    units = page["units"]
    shared = {}
    for key in ("work_id", "document_id", "file_sha256", "representation_sha256", "chapter"):
        if units and key in units[0] and all(key in row and row[key] == units[0][key] for row in units):
            shared[key] = units[0][key]
    projected = []
    units_ref = result["result_ref"] + "#/data/value/units"
    for index, unit in enumerate(units):
        deferred = {"bbox", "block_index", "block_ordinal"}
        if unit.get("text"):
            deferred.update(("raw", "segments"))
        row = {k: v for k, v in unit.items() if k not in shared and k not in deferred}
        row["unit_ref"] = f"{units_ref}/{index}"
        if unit.get("text"):
            row["text_ref"] = row["unit_ref"] + "/text"
        projected.append(row)
    return {
        **result,
        "data": {**result["data"], "value": {
            **page, "units": projected, "shared_unit_metadata": shared,
            "full_units_ref": units_ref,
            "locate_text": {"tool": "evidence.find_passages", "result_ref": result["result_ref"]},
        }},
        "reading_note": "All requested units retain their saved text and order. Shared "
        "metadata applies to every unit. Use unit_ref for its "
        "complete extraction record, including raw content and segments. "
        "Use locate_text with the terms needed to find wording in these saved units.",
    }


def source_block(value, *, metadata_only=False):
    """Retain original location/precision; retrieval renderings are not quotations."""
    omitted = {"search_text", "semantic_text", "rerank_text"}
    if metadata_only:
        omitted.update({"text", "source_text"})
    view = {key: value[key] for key in value if key not in omitted}
    if metadata_only:
        view["omitted_text_fields"] = sorted(omitted.intersection(value))
    return view


def source_context(value):
    view = dict(value)
    view["hit"] = source_block(value["hit"])
    for key in ("adjacent_blocks", "related_units"):
        if key in value:
            view[key] = [source_block(block) for block in value[key]]
    if value.get("reading_span") is not None:
        view["reading_span"] = source_block(value["reading_span"], metadata_only=True)
    if "chunks" in value:
        view["chunks"] = [
            source_block(block, metadata_only=True)
            for block in value["chunks"]
        ]
    return view


def _matched_wording(item):
    hit = item["context"]["hit"]
    kind = navigation_kind(hit)
    if kind in {"work", "chapter"}:
        source = item.get("source") or {}
        title = source if kind == "work" else source.get("chapter") or {}
        return (item.get("hit") or {}).get("text") or title.get("title") or ""
    return hit.get("source_text") or hit.get("text") or ""


def search_passage(item, reference, *, release=None):
    """Read the matched passage once, with its source and original quotation limits."""
    context = item["context"]
    hit = context["hit"]
    source = item.get("source") or {}
    origin = {k: source[k] for k in (
        "kind", "work_id", "document_id", "title", "authors", "year", "venue", "doi", "doi_conflict", "url",
        "release", "file_sha256", "representation_sha256", "source_format", "location_kind",
    ) if source.get(k) not in (None, [], "")}
    origin.update(related_measurements(source))
    if release:
        origin.setdefault("release", release)
    chapter = source.get("chapter")
    if chapter:
        origin["chapter"] = {k: chapter[k] for k in ("id", "title", "authors", "url", "citation") if chapter.get(k)}
    location = {k: hit[k] for k in (
        "id", "section_path", "section", "anchor", "chapter", "unit_id", "precision",
        "location_precision", "quote_mode", "limitations",
    ) if hit.get(k) not in (None, [], "")}
    if source.get("location_kind") == "chapter":
        if hit.get("section_path"):
            location["section"] = hit["section_path"][-1]
    else:
        location.update({k: hit[k] for k in ("page", "pages") if hit.get(k) not in (None, [], "")})
    return {
        "source": origin,
        "location": location,
        "text": _matched_wording(item),
        **({"navigation": kind} if (kind := navigation_kind(hit)) else {}),
        "source_ref": reference,
        "context_ref": reference + "/context",
        "related": {
            key: len(context[key]) for key in (
                "related_units", "adjacent_blocks", "deferred_context_ids", "deferred_neighbor_ids"
            ) if context.get(key)
        },
    }


def literature_search_view(result):
    """Show why each passage was found; keep the complete contextual read addressable."""
    terms = set(re.findall(r"\w+", (result.get("input") or {}).get("query", "").casefold()))
    sources = []
    source_indexes = {}
    items = []
    release = (result.get("resource_versions") or {}).get("literature")
    for index, item in enumerate(result["data"]["items"]):
        hit = item["context"]["hit"]
        passage = _matched_wording(item)
        sentences = (
            sentence
            for a, b in reading_lines(passage)
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z“‘(])|(?<=[。！？])", passage[a:b])
        )
        excerpt = max(
            sentences,
            key=lambda line: sum(t in line.casefold() for t in terms),
            default="",
        )
        original_source = item.get("source") or {}
        source = {
            key: original_source[key]
            for key in ("work_id", "document_id", "file_sha256", "representation_sha256", "release", "title", "authors", "year", "venue", "doi", "doi_conflict")
            if original_source.get(key)
        }
        if release:
            source.setdefault("release", release)
        chapter = original_source.get("chapter")
        if isinstance(chapter, dict):
            source["chapter"] = {k: chapter[k] for k in ("id", "title", "authors", "url") if chapter.get(k)}
        priority = (original_source.get("classification") or {}).get("priority")
        if priority:
            source["priority"] = priority
        source_key = json.dumps(source, ensure_ascii=False, sort_keys=True)
        source_index = source_indexes.setdefault(source_key, len(sources))
        if source_index == len(sources):
            sources.append(source)
        items.append({
            "source_index": source_index,
            **({"matched": {k: v for k, v in item["ranking"].items()
                            if k in {"match","label","exact","variable_id","scope"}}}
               if item.get("ranking", {}).get("match") not in (None, "passage") else {}),
            **({"expand": {
                "tool": result["tool"], "arguments": {
                    **(result.get("input") or {}), "group_by": "passage",
                    **{k: v for k, v in item["group"].items() if k != "by"},
                },
            }} if item.get("group") else {}),
            **({"passage_id": hit["id"]} if hit.get("id") else {}),
            "pages": hit.get("pages") or item["hit"].get("pages"),
            "section": hit.get("section_path") or item["hit"].get("section_path"),
            **{
                key: hit[key]
                for key in ("page", "anchor", "precision", "location_precision")
                if hit.get(key) is not None
            },
            "excerpt": excerpt.strip(),
            **({"navigation": kind} if (kind := navigation_kind(hit)) else {}),
            **related_measurements(original_source, include_chapter=False),
            "context_ref": result["result_ref"] + f"#/data/items/{index}/context",
            "source_ref": result["result_ref"] + f"#/data/items/{index}",
        })
    retrieval = dict(result["data"].get("retrieval") or {})
    if (
        not items and "lexical" in retrieval.get("channels", [])
        and re.search(r"[㐀-鿿]{5,}", (result.get("input") or {}).get("query", ""))
    ):
        retrieval["hint"] = (
            "Separate Chinese concepts with spaces. For a question, try hybrid if available."
        )
    return {
        "view": "passage_matches",
        **({"retrieval": retrieval} if retrieval else {}),
        "locate_text": {"tool": "evidence.find_passages", "result_ref": result["result_ref"]},
        "sources": sources,
        "items": items,
        "reading_note": (
            "Each source_index selects a zero-based entry in sources. Excerpts locate candidates. hit_ref, when present, retains this query-specific hit. "
            "Use locate_text for literal matching inside these hits with exact text references. "
            "Navigation hits locate a work, chapter or heading. Only an opened passage supplies source wording. "
            "Read source_ref with evidence.result for the matched text, bibliographic source and location. "
            "Use the same source_ref with workspace.literature.add to retain the work. "
            "Use context_ref for the original search context. Follow quote_mode when quoting exact wording."
        ),
    }


def _main_title(title):
    """A subtitle boundary offers a second search, never a work identity."""
    parts = re.split(r"[:：]|\s+[–—]\s+", title, maxsplit=1)
    if len(parts) == 2:
        head, tail = (part.strip() for part in parts)
        if head and tail and not tail.startswith("/") and not head.isdecimal():
            return head
    return ""


def _title_match(title, term, main):
    if not term or not isinstance(title, str):
        return {}
    value = " ".join(title.casefold().split())
    if value == term:
        return {"title_match": "exact"}
    if (main and value == main) or _main_title(value) == term:
        return {"title_match": "main_title_candidate"}
    if term in value:
        return {"title_match": "substring"}
    return {}


def _direct_matches(items, term):
    """Keep every matching edition, including unresolved or unavailable originals."""
    identifier = doi(term)
    title = " ".join(term.casefold().split())
    for index, item in enumerate(items):
        metadata = item.get("metadata") or {}
        if identifier:
            matches = identifier == doi(metadata.get("doi") or metadata.get("bibliographic_url"))
        else:
            titles = [metadata.get("title")]
            titles.extend(
                row["chapter"].get("title") for row in item.get("matched_chapters") or ()
            )
            matches = any(
                isinstance(value, str) and " ".join(value.casefold().split()) == title
                for value in titles
            )
        if matches:
            yield index, item


def literature_catalogue_view(result, *, all_items=False):
    """Separate holdings orientation, bibliography discovery and selected work metadata."""
    items = result["data"]["items"]
    query = result.get("input") or {}
    narrowed = bool(query.get("query", "").strip()) or any(
        query.get(key) is not None for key in ("categories", "priority", "work_ids")
    )
    note = (
        "Filter by query, categories or priority. Use work_ids for full metadata, abstracts "
        "and curation notes where available. Cite metadata_read for identification only. "
        "Inspect metadata_read or classification_read via evidence.result (result_ref). "
        "For original wording use a readable work's read, or scope a keyword search by work_ids. "
        "An overview locates headings only. A units receipt covers its saved range."
    )
    if not narrowed:
        categories, priorities = {}, {}
        availability = {
            key: 0
            for key in ("file_available", "readable", "keyword_searchable", "semantic_searchable")
        }
        for item in items:
            classification = item.get("classification") or {}
            for category in classification.get("categories") or ["unclassified"]:
                categories[category] = categories.get(category, 0) + 1
            priority = classification.get("priority") or "unclassified"
            priorities[priority] = priorities.get(priority, 0) + 1
            for key in availability:
                availability[key] += bool(item.get(key))

        holdings = result["data"].get("holdings")
        if holdings:
            categories = holdings["categories"]
            priorities = holdings["priorities"]
            availability = holdings["availability_counts"]

        def filtered_read(**filters):
            return {"tool": "literature.catalogue", "arguments": filters}

        return {
            "view": "holdings_overview",
            "work_count": holdings["work_count"] if holdings else len(items),
            "categories": [
                {
                    "category": category,
                    "work_count": count,
                    **(
                        {"read": filtered_read(categories=[category])}
                        if category != "unclassified"
                        else {}
                    ),
                }
                for category, count in sorted(categories.items())
            ],
            "priorities": [
                {
                    "priority": priority,
                    "work_count": count,
                    **(
                        {"read": filtered_read(priority=priority)}
                        if priority != "unclassified"
                        else {}
                    ),
                }
                for priority, count in sorted(priorities.items())
            ],
            "availability_counts": availability,
            "reading_note": note,
        }
    selected = query.get("work_ids") is not None
    bibliography_fields = {
        "title", "authors", "year", "venue", "doi", "bibliographic_url",
        "edition", "isbn", "volume", "issue", "publisher", "pages",
    }
    term = query.get("query", "").strip()
    title = "" if selected or doi(term) else " ".join(term.casefold().split())
    main = _main_title(term) if title else ""
    folded_main = " ".join(main.casefold().split())
    subset = {}
    visible = enumerate(items)
    if term and not selected and not all_items and len(items) > 12:
        # Keep the saved indexes. A row can move into the preview without
        # changing the document or metadata its original address resolves to.
        direct = list(_direct_matches(items, term))
        visible = direct or list(enumerate(items[:12]))
        if len(visible) < len(items):
            subset = {
                "items_shown": "exact_title_or_doi" if direct else "first_matches",
                "remaining_work_count": len(items) - len(visible),
                "all_items_read": evidence_read(result["result_ref"] + "#/data/items"),
            }
    rows = []
    for index, item in visible:
        base = result["result_ref"] + f"#/data/items/{index}"
        metadata = item.get("metadata") or {}
        document = item.get("document_id") if item.get("readable") else None
        release = (result.get("resource_versions") or {}).get("literature")
        page_source = {}
        if (
            release and item.get("document_id") and item.get("file_available")
            and item.get("source_format") == "pdf" and item.get("file_sha256")
        ):
            page_source = {
                "page_source": {"kind": "library", "id": item["document_id"], "release": release}
            }
        rows.append(
            {
                **{
                    key: value
                    for key, value in item.items()
                    if key not in {"matched_chapters", "file_sha256"}
                    and (key != "canonical_work_id" or value not in (None, item["work_id"]))
                },
                **page_source,
                "metadata": (
                    dict(metadata)
                    if selected
                    else {
                        key: value for key, value in metadata.items() if key in bibliography_fields
                    }
                ),
                **_title_match(metadata.get("title"), title, folded_main),
                "classification": {
                    key: value
                    for key, value in (item.get("classification") or {}).items()
                    if key in {"categories", "priority"} or (selected and key == "reason")
                },
                **({"matched_chapters": [{
                    "title": row["chapter"]["title"], "authors": row["chapter"].get("authors"),
                    **_title_match(row["chapter"]["title"], title, folded_main),
                    "chapter_id": row["chapter_id"],
                    **({"variable_id": row["variable_id"]} if "variable_id" in row else {}),
                    **({"read": {"tool": "literature.contents", "arguments": {
                        "document_id": document, "chapter_id": row["chapter_id"], "view": "overview",
                    }}} if document else {}),
                } for row in item["matched_chapters"]]} if item.get("matched_chapters") else {}),
                "metadata_read": base + "/metadata",
                "classification_read": base + "/classification",
                **({"read": {
                    "tool": "literature.contents",
                    "arguments": {"document_id": document, "view": "units"},
                }} if document else {}),
            }
        )
    view = {
        "view": "selected_work_metadata" if selected else "bibliography_matches",
        "work_count": len(items),
        **subset,
        "items": rows,
        "reading_note": note,
    }
    if (candidates := result["data"].get("study_matches")) is not None:
        view["study_match_count"] = len(candidates)
        view["study_matches"] = [citation_preview(row) for row in candidates[:12]]
        if len(candidates) > 12:
            view["study_matches_read"] = evidence_read(
                result["result_ref"] + "#/data/study_matches"
            )
        view["reading_note"] = (
            "Library entries and study candidates are separate. same_file_as matches exact file "
            "bytes, not independent observations. page_source locates a PDF for authorized "
            "evidence.page reads by physical page. No live search. "
            "Check author, edition and relevant passage via read. A search hit or matching "
            "title alone does not establish the original wording."
        )
        if unavailable := result["data"].get("library_status"):
            view.pop("work_count")
            view["library_status"] = unavailable
    if main and not view.get("library_status") and not any(
        row.get("title_match") == "exact" for row in rows
    ):
        view["main_title_candidates"] = {
            "tool": "literature.catalogue",
            "arguments": {**query, "query": main},
        }
        view["reading_note"] += (
            " No exact work title in these library matches. Check main-title candidates "
            "against the author, year and edition before identifying the work."
        )
    return view


def citation_preview(source):
    """Bound an author list in the overview. The referenced reading retains every name."""
    authors = source.get("authors")
    if isinstance(authors, list) and len(authors) > 8:
        return {**source, "authors": authors[:8], "authors_total": len(authors)}
    return source


def literature_reading(value, reference):
    """Source identity and location only; judgments live in shared research records."""
    from grammosaic.research.passages import uploaded_visual_gap

    source = value.get("source")
    if not isinstance(source, dict):
        return {}
    content = value.get("content") or {}
    location = content.get("hit", content) if isinstance(content, dict) and content else value
    reading = value.get("reading") or {"scope": "located_source_text"}
    if source.get("kind") == "web":
        from grammosaic.research.evidence_readings import web_reading_metadata

        reading = web_reading_metadata(value)
    elif "units" in value and not value.get("reading"):
        page = library_page(value)
        source, reading = page["source"], page["reading"]
    return {
        "source": citation_preview({
            key: source[key]
            for key in (
                "kind", "work_id", "document_id", "title", "authors", "year", "venue",
                "doi", "doi_conflict", "url", "chapter", "edition", "volume", "issue",
                "isbn", "publisher", "pages",
            )
            if source.get(key) not in (None, [], "")
        }),
        "reading": {
            **{key: reading[key] for key in ("scope", "work_coverage", "text_origins") if key in reading},
            **({"visual_gap": True} if uploaded_visual_gap(value) else {}),
            "location": reading.get("location")
            or {
                key: location[key]
                for key in (
                    "id",
                    "chapter",
                    "section",
                    "page",
                    "pages",
                    "anchor",
                    "unit_id",
                    "start",
                    "end",
                    "precision",
                    "limitations",
                )
                if location.get(key) not in (None, [], "")
            },
        },
        "read": evidence_read(reference),
    }


def document_directory(result):
    """Map long saved text to scoped readers; do not copy any text into the index."""
    units = source_units(result)
    if not units or sum(len(u.text) for u in units) <= 3000:
        return None
    root = result["result_ref"]
    headings, tables = document_outline(result, units)
    coordinates = {}
    if result["tool"] == "web.fetch" and result["data"]["value"].get("format") == "pdf":
        coordinates = {
            "line_count": sum(1 for unit in units for _ in reading_lines(unit.text)),
            "coordinates": "PDF pages are physical. Reading lines count across all blocks. "
            "For OCR-split letters or numbers, try text with ignore_spacing=true.",
        }
    if len(headings) + len(tables) > 20:
        return {
            **coordinates,
            "locate_text": {"tool": "evidence.find_passages", "result_ref": root},
            "heading_count": len(headings), "table_count": len(tables),
            "outline": {"tool": "evidence.find_passages",
                        "arguments": {"result_ref": root, "outline": True}},
            "reading_note": "Use the outline for navigation, or read directly by phrase, "
                            "section, table, page or line. Set include_text for the original.",
        }
    return {
        **coordinates,
        "locate_text": {"tool": "evidence.find_passages", "result_ref": root},
        "reading_note": "Read by text, section, table, PDF page or reading lines. Use include_text "
                        "to see the original in the same call. The full reference includes all saved text.",
        **({"headings": headings} if headings else {}),
        **({"tables": tables} if tables else {}),
    }


def source_directory_view(entries):
    """Share attribution only within the same original, scope and retained work."""
    groups = {}
    for entry in entries:
        row = {
            k: v for k, v in entry.items() if k not in {"read", "status", "answers", "result_ref"}
        }
        reading = dict(row["reading"])
        location = dict(reading.pop("location", {}))
        row["reading"] = reading
        for alias, original in (("line_start", "start_line"), ("line_end", "end_line")):
            if alias in location and location[alias] == location.get(original):
                location.pop(alias)
        path = location.get("section_path")
        if (
            isinstance(path, list)
            and all(isinstance(part, str) for part in path)
            and location.get("section") == " / ".join(path)
        ):
            location.pop("section")
        # The section is shared only when identical within this exact source.
        for field in ("section_path", "section"):
            if field in location:
                reading[field] = location.pop(field)
        ref = entry["result_ref"]
        key = (ref.partition("#")[0], json.dumps(row, sort_keys=True, ensure_ascii=False))
        _, readings = groups.setdefault(key, (row, []))
        readings.append({"result_ref": ref, **({"location": location} if location else {})})
    return [
        {**row, **(readings[0] if len(readings) == 1 else {"readings": readings})}
        for row, readings in groups.values()
    ]
