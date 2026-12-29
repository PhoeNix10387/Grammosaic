"""Combine locations and topical retrieval before opening individual readings."""

from __future__ import annotations

from research_literature.reading.chunks import unit_source
from research_literature.search.structure import field_matches, normalized


def _addresses(kb, links, works, chapter_id):
    for link in links:
        did = link["document_id"]
        work = kb.documents.get(did)
        if not work or (works is not None and work["work_id"] not in works):
            continue
        if chapter_id is not None and link["chapter_id"] != str(chapter_id):
            continue
        if "variable_id" in link:
            locations = sorted(
                link["locations"],
                key=lambda x: (
                    x["unit_id"] != link["unit_id"],
                    x["scope"] == "chapter",
                    x["scope"] == "group",
                    x["offset"],
                ),
            )
            primary = {"unit_id": link["unit_id"], "scope": link["scope"], "title": link["name"]}
            kind = "measurement"
        else:
            locations = []
            primary = {
                "unit_id": link["unit_id"],
                "scope": "chapter",
                "title": link["chapter"]["title"],
            }
            kind = "chapter"
        for loc in [primary, *locations]:
            yield {
                "document_id": did,
                "work_id": work["work_id"],
                "unit_id": loc["unit_id"],
                "chapter_id": link["chapter_id"],
                "ranking": {
                    "match": kind,
                    "scope": loc["scope"],
                    "label": loc["title"],
                    "variable_id": link.get("variable_id"),
                    "exact": True,
                },
            }


def _by_relevance(kb, query, limit, works, chapter_id, vector, prefer_p1, trace, force_semantic):
    index = kb.index
    fields = (
        field_matches(index.db, query, work_ids=works, chapter_id=chapter_id, limit=limit)
        if index.manifest.get("fields")
        else []
    )
    direct = any(
        x["exact"] and x["field"] not in {"example", "year", "section", "caption"} for x in fields
    )
    explicit_year = any(k.isdigit() and len(k) == 4 for k in normalized(query).split())
    citation = explicit_year and any(x["field"] == "citation" for x in fields)
    author = citation or any(x["field"] in {"author", "chapter_author"} for x in fields)
    args = dict(work_ids=works)
    if chapter_id is not None:
        args["chapter_id"] = chapter_id
    # Partial author names and captions can also be open concepts ("green", "case").
    locator = (direct or citation) and not force_semantic
    if not trace["channels"]:
        if index.manifest.get("fields"):
            trace["channels"].append("fields")
        trace["channels"].append("lexical")
        if locator and vector is not None:
            trace["semantic_skipped"] = "bibliographic_match"
    if callable(vector) and not locator:
        vector = vector()
    if locator or vector is None:
        prose = [
            {"ordinal": n, "bm25_rank": i, "bm25_score": score, "rrf_score": 1 / (60 + i)}
            for i, (n, score) in enumerate(index.lexical(query, limit, **args), 1)
        ]
    else:
        prose = index.hybrid(query, vector, limit, **args, scores_only=True)
        if "semantic" not in trace["channels"]:
            trace["channels"].append("semantic")
    priority = kb.preferred_works if prefer_p1 else set()
    candidates = []
    for i, field in enumerate(fields, 1):
        label = field["label"]
        by_author = author and field["field"] in {"author", "chapter_author", "citation"}
        if field["exact"]:
            score = 4.0
        elif by_author:
            score = 3.0
        else:
            # A partial heading is one independent signal. A hit on both text
            # channels normally outranks it. No priority tier owns a result slot.
            phrase = normalized(query)
            weight = 1.04 if " " in phrase and phrase in normalized(label) else 0.88
            score = weight * 61 / (60 + i)
        candidates.append(
            (
                score,
                {
                    **{k: field[k] for k in ("document_id", "unit_id", "chapter_id", "work_id")},
                    "ranking": {
                        "match": field["field"],
                        "label": label,
                        "exact": field["exact"],
                        "field_rank": i,
                    },
                },
            )
        )
    sources = index.passage_sources([p["ordinal"] for p in prose])
    for row in prose:
        n = row["ordinal"]
        work, document, chapter = sources[n]
        ranking = {k: v for k, v in row.items() if k.endswith(("_rank", "_score"))}
        candidates.append(
            (
                61 * row["rrf_score"],
                {
                    "ordinal": n,
                    "work_id": work,
                    "document_id": document,
                    "chapter_id": chapter,
                    "ranking": {**ranking, "match": "passage"},
                },
            )
        )
    return [
        r
        for _, r in sorted(
            candidates, key=lambda t: -(t[0] * (1.005 if t[1]["work_id"] in priority else 1))
        )
    ]


def _metadata_navigation(record):
    """The existing structure index stores opening units alongside bibliographic fields."""
    match = record["ranking"]["match"]
    if match in {"chapter", "chapter_author"} or (
        match == "citation" and record["chapter_id"] is not None
    ):
        return "chapter"
    if match in {"title", "author", "citation", "venue", "doi", "year"}:
        return "work"
    return None


def _select(candidates, group_by, limit):
    selected = []
    seen = set()
    for row in candidates:
        wid = row["work_id"]
        chapter = row["chapter_id"]
        if group_by == "work":
            key = wid
        elif group_by == "chapter":
            key = wid, chapter
        else:
            # The opening chapter and the whole book can share a physical anchor.
            key = wid, _metadata_navigation(row) == "work", row.get("unit_id", row.get("ordinal"))
        if key in seen:
            continue
        seen.add(key)
        if group_by != "passage":
            row["group"] = {"by": group_by, "work_ids": [wid]}
            if group_by == "chapter" and chapter is not None:
                row["group"]["chapter_id"] = chapter
        selected.append(row)
        if len(selected) >= limit:
            break
    return selected


def retrieve(
    kb,
    query,
    limit,
    works,
    *,
    vector,
    chapter_id,
    group_by,
    prefer_p1,
    trace,
    force_semantic,
    literal=False,
):
    if group_by not in {"passage", "work", "chapter"}:
        raise ValueError("Unknown literature grouping")
    if not query.strip():
        return []
    if literal:
        trace["channels"].append("literal")
        matches = kb.index.literal_matches(
            query,
            work_ids=works,
            chapter_id=chapter_id,
            preferred=kb.preferred_works if prefer_p1 else (),
        )
        return _select(matches, group_by, limit)
    links = kb.concordance.address(query)
    if links is not None:
        trace["channels"].append("address")
        return _select(_addresses(kb, links, works, chapter_id), group_by, limit)
    if chapter_id is not None and not kb.index.manifest.get("fields"):
        return []
    maximum = kb.index.manifest["rows"] + kb.index.manifest.get("fields", 0)
    window = min(maximum, max(32, limit * 2))
    if group_by == "work":
        limit = min(limit, len(works) if works is not None else len(kb.documents))
    if group_by == "chapter" and chapter_id is not None and works is not None:
        limit = min(limit, len(works))
    while True:
        ranked = _by_relevance(
            kb, query, window, works, chapter_id, vector, prefer_p1, trace, force_semantic
        )
        result = _select(ranked, group_by, limit)
        if len(result) >= limit or len(ranked) < window or window >= maximum:
            return result
        window = min(window * 4, maximum)


def materialize(kb, record):
    """Every result points to the original unit or the exact prose block with source spans."""
    if "ordinal" in record:
        item = kb.hit(record["ordinal"])
    else:
        did, uid = record["document_id"], record["unit_id"]
        reading = kb.reading_context(did, uid)
        unit = reading["content"]["hit"]
        navigation = _metadata_navigation(record)
        if navigation:
            unit["navigation"] = navigation
        source = reading["source"]
        item = {
            "hit": {
                "unit_id": uid,
                "document_id": did,
                "work_id": record["work_id"],
                "text": record["ranking"]["label"] if navigation else unit["text"],
                "section_path": unit.get("section_path", []),
                **{
                    key: unit[key]
                    for key in ("navigation", "kind", "role", "anchor", "section", "page")
                    if key in unit
                },
            },
            "source": unit_source(source, unit),
            "context": reading["content"],
        }
        if navigation == "work" and source.get("publication"):
            item["chapter_measurements"] = {
                source["chapter"]["id"]: source["publication"]["measurements"]
            }
        elif unit.get("publication"):
            item["hit"]["publication"] = unit["publication"]
    source = item["source"]
    if source["work_id"] != record["work_id"] or source["document_id"] != record["document_id"]:
        raise ValueError("Search result belongs to another work or document")
    if (
        record["chapter_id"] is not None
        and (source.get("chapter") or {}).get("id") != record["chapter_id"]
    ):
        raise ValueError("Search result belongs to another chapter")
    return {
        **item,
        "ranking": record["ranking"],
        **({"group": record["group"]} if "group" in record else {}),
    }
