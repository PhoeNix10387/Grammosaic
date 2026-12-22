"""Combine locations and topical retrieval before opening individual readings."""

from __future__ import annotations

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


def _by_relevance(kb, query, limit, works, chapter_id, vector, prefer_p1):
    index = kb.index
    fields = (
        field_matches(index.db, query, work_ids=works, chapter_id=chapter_id, limit=limit)
        if index.manifest.get("fields")
        else []
    )
    direct = any(x["exact"] and x["field"] not in {"example", "year", "section"} for x in fields)
    author = any(
        x["field"] in {"author", "chapter_author"}
        or (
            x["field"] == "citation"
            and any(k.isdigit() and len(k) == 4 for k in normalized(query).split())
        )
        for x in fields
    )
    args = dict(work_ids=works)
    if chapter_id is not None:
        args["chapter_id"] = chapter_id
    # No vector inference to resolve a known title, author, DOI or other explicit locator.
    if callable(vector) and not direct and not author:
        vector = vector()
    if direct or author or vector is None:
        prose = [
            {"ordinal": n, "bm25_rank": i, "bm25_score": score, "rrf_score": 1 / (60 + i)}
            for i, (n, score) in enumerate(index.lexical(query, limit, **args), 1)
        ]
    else:
        prose = index.hybrid(query, vector, limit, **args)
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
    chapter_ids = {}
    if prose and index.manifest.get("fields"):
        import json

        chapter_ids = dict(
            index.db.execute(
                "SELECT ordinal,chapter_id FROM passage_chapters WHERE ordinal IN "
                "(SELECT value FROM json_each(?))",
                (json.dumps([p["ordinal"] for p in prose]),),
            )
        )
    for row in prose:
        n = row["ordinal"]
        meta = row if "work_id" in row else index.get(n)
        ranking = {k: v for k, v in row.items() if k.endswith(("_rank", "_score"))}
        candidates.append(
            (
                61 * row["rrf_score"],
                {
                    "ordinal": n,
                    "work_id": meta["work_id"],
                    "document_id": meta["document_id"],
                    "chapter_id": chapter_ids.get(n),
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
            key = wid, row.get("unit_id", row.get("ordinal"))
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


def retrieve(kb, query, limit, works, *, vector, chapter_id, group_by, prefer_p1):
    if group_by not in {"passage", "work", "chapter"}:
        raise ValueError("Unknown literature grouping")
    if not query.strip():
        return []
    links = kb.concordance.address(query)
    if links is not None:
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
        ranked = _by_relevance(kb, query, window, works, chapter_id, vector, prefer_p1)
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
        if (
            unit.get("chapter", {}).get("id") != record["chapter_id"]
            and record["chapter_id"] is not None
        ):
            raise ValueError("Heading belongs to another chapter")
        item = {
            "hit": {
                "unit_id": uid,
                "document_id": did,
                "work_id": record["work_id"],
                "text": unit["text"],
                "section_path": unit.get("section_path", []),
            },
            "source": reading["source"],
            "context": reading["content"],
        }
    return {
        **item,
        "ranking": record["ranking"],
        **({"group": record["group"]} if "group" in record else {}),
    }
