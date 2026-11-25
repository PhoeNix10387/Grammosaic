"""Model-facing projections of literature searches, locations and saved passages."""

from grammosaic.assistant.workflows.analysis_evidence import evidence_read


def literature_units_view(result):
    page = result["data"]["value"]
    units = page["units"]
    shared = {}
    for key in ("work_id", "document_id", "file_sha256", "representation_sha256"):
        if units and key in units[0] and all(key in row and row[key] == units[0][key] for row in units):
            shared[key] = units[0][key]
    projected = []
    for unit in units:
        deferred = {"bbox", "block_index", "block_ordinal"}
        if unit.get("text"):
            deferred.update(("raw", "segments"))
        projected.append({k: v for k, v in unit.items() if k not in shared and k not in deferred})
    return {
        **result,
        "data": {**result["data"], "value": {
            **page, "units": projected, "shared_unit_metadata": shared,
            "full_units_ref": result["result_ref"] + "#/data/value/units",
        }},
        "reading_note": "All requested units retain their saved text and order. Shared "
        "metadata applies to every unit. Append /INDEX to full_units_ref for its "
        "complete extraction record, including raw content and segments.",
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


def literature_search_view(result):
    """Show why each passage was found; keep the complete contextual read addressable."""
    import re

    terms = set(re.findall(r"\w+", (result.get("input") or {}).get("query", "").casefold()))
    items = []
    for index, item in enumerate(result["data"]["items"]):
        hit = item["context"]["hit"]
        passage = hit.get("source_text") or hit.get("text") or ""
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z“‘(])|(?<=[。！？])", passage)
        excerpt = max(
            sentences,
            key=lambda line: len(terms.intersection(re.findall(r"\w+", line.casefold()))),
        )
        source = item.get("source") or {}
        items.append({
            "source": {
                key: source[key]
                for key in ("work_id", "document_id", "title", "authors", "year", "doi", "classification")
                if source.get(key)
            },
            "pages": hit.get("pages") or item["hit"].get("pages"),
            "section": hit.get("section_path") or item["hit"].get("section_path"),
            "excerpt": excerpt.strip(),
            "context_evidence_ref": result["result_ref"] + f"#/data/items/{index}/context",
            "retain": {
                "tool": "workspace.literature.add",
                "arguments": {"source_ref": result["result_ref"] + f"#/data/items/{index}"},
            },
        })
    return {
        "items": items,
        "reading_note": "Discovery excerpts are drawn from the source passage. Open the exact context_evidence_ref to verify a claim, its attribution and its scope before citing.",
    }


def literature_catalogue_view(result):
    """Separate holdings orientation, bibliography discovery and selected work metadata."""
    items = result["data"]["items"]
    query = result.get("input") or {}
    narrowed = bool(query.get("query", "").strip()) or any(
        query.get(key) is not None for key in ("categories", "priority", "work_ids")
    )
    note = (
        "Catalogue entries describe holdings, not source-text support. Filter with query, "
        "categories or priority to discover complete bibliography matches; supply work_ids "
        "for full selected metadata, including available abstracts. Exact item metadata and "
        "curation records remain readable through evidence.result."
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

        def filtered_read(**filters):
            return {"tool": "literature.catalogue", "arguments": filters}

        return {
            "view": "holdings_overview",
            "work_count": len(items),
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
    bibliography_fields = {"title", "authors", "year", "doi", "venue", "bibliographic_url"}
    rows = []
    for index, item in enumerate(items):
        base = result["result_ref"] + f"#/data/items/{index}"
        metadata = item.get("metadata") or {}
        rows.append(
            {
                **item,
                "metadata": (
                    dict(metadata)
                    if selected
                    else {
                        key: value for key, value in metadata.items() if key in bibliography_fields
                    }
                ),
                "classification": {
                    key: value
                    for key, value in (item.get("classification") or {}).items()
                    if key in {"categories", "priority", "reason"}
                },
                "metadata_read": evidence_read(base + "/metadata"),
                "classification_read": evidence_read(base + "/classification"),
            }
        )
    return {
        "view": "selected_work_metadata" if selected else "bibliography_matches",
        "work_count": len(rows),
        "items": rows,
        "reading_note": note,
    }


def literature_reading(value, reference):
    """Source identity and location only; judgments live in shared research records."""
    source = value.get("source")
    if not isinstance(source, dict):
        return {}
    content = value.get("content") or {}
    location = content.get("hit", content)
    reading = value.get("reading") or {"scope": "located_source_text"}
    if "units" in value:
        units = value["units"]
        reading = {
            "scope": "selected_source_units",
            "location": {
                "offset": value.get("offset", 0),
                "count": len(units),
                "pages": list(dict.fromkeys(u["page"] for u in units if u.get("page") is not None)),
                "sections": [
                    list(path)
                    for path in dict.fromkeys(
                        tuple(u["section_path"]) for u in units if u.get("section_path")
                    )
                ],
            },
        }
    return {
        "source": {
            key: source[key]
            for key in ("kind", "work_id", "document_id", "title", "authors", "year", "doi", "url")
            if source.get(key) not in (None, [], "")
        },
        "reading": {
            **{key: reading[key] for key in ("scope", "full_text_available") if key in reading},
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
                    "precision",
                    "limitations",
                )
                if location.get(key) not in (None, [], "")
            },
        },
        "read": evidence_read(reference),
    }
