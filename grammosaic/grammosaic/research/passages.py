"""Locate saved wording without replacing its source or changing its spelling."""

import re
from bisect import bisect_right
from dataclasses import dataclass

# A range is a final selection on one immutable text field. Offsets are Python
# Unicode character offsets, half-open. Never use normalized text as the source.
SLICE = re.compile(r"/@([0-9]{1,18}):([0-9]{1,18})\Z")
HEADING = re.compile(
    r"^(?:#{1,6}\s+|(?:chapter|chapitre|capítulo|section|part)\s+\w+|"
    r"第[一二三四五六七八九十百0-9]+[章节]|\d+(?:\.\d+)+\.?\s+\D)",
    re.I,
)


def verification_title(title):
    return isinstance(title, str) and title.strip().casefold() == "client challenge"


def verification_only(page):
    """An HTML reader may get the site's verification notice with no DOM markers left."""
    if not isinstance(page, dict) or not verification_title(page.get("title")):
        return False
    if page.get("format") != "html" or page.get("reading_scope") == "abstract_only":
        return False
    blocks = page.get("passages") or []
    if len(blocks) != 1 or not isinstance(blocks[0], str):
        return False
    if any(place.get("part") == "abstract" for place in page.get("locations") or []):
        return False
    text = " ".join(blocks[0].casefold().split())
    return (
        text.startswith("a required part of this site ")
        and "browser extension" in text
        and text.endswith("try using a different browser.")
    )


def split_span(path):
    match = SLICE.search(path)
    if match:
        return path[: match.start()], (int(match[1]), int(match[2]))
    return path, None


def selected_text(text, span):
    if not span:
        return text
    start, end = span
    if not isinstance(text, str) or not 0 <= start < end <= len(text):
        raise ValueError("Invalid source character range")
    return text[start:end]


@dataclass(frozen=True)
class Unit:
    path: str
    text: str
    location: dict


SEARCHES = frozenset({"literature.keyword", "literature.hybrid"})


def uploaded_visual_gap(value):
    """A reread of one uploaded page carries its warning separately from the coordinates."""
    return (
        (value.get("reading") or {}).get("visual_gap") is True
        and (value.get("source") or {}).get("kind") == "upload"
    )


def search_unit(hit, path):
    field = "source_text" if hit.get("source_text") else "text"
    return Unit(
        path + "/" + field,
        hit.get(field) or "",
        {
            k: hit[k]
            for k in ("section_path", "page", "pages", "anchor", "quote_mode", "precision")
            if hit.get(k) is not None
        },
    )


def _context_units(context, path, within):
    # The primary passage supplies the default line space. Open neighboring
    # blocks only when the caller explicitly selects their part of the receipt.
    for field in ("adjacent_blocks", "related_units", "chunks"):
        group = path + "/" + field
        if within == group or within.startswith(group + "/"):
            return [
                search_unit(unit, f"{group}/{index}")
                for index, unit in enumerate(context.get(field) or [])
            ]
    return [search_unit(context["hit"], path + "/hit")] if context.get("hit") else []


def source_units(artifact, *, within=""):
    name = artifact.get("tool")
    v = (artifact.get("data") or {}).get("value") or {}
    if not isinstance(v, dict):
        return None
    if name in SEARCHES:
        units = []
        for i, item in enumerate(artifact["data"]["items"]):
            path = f"/data/items/{i}"
            if within.startswith(path + "/hit/") and item.get("hit"):
                units.append(search_unit(item["hit"], path + "/hit"))
            else:
                units.extend(_context_units(item["context"], path + "/context", within))
        return units
    if name == "literature.quote" and v.get("text"):
        return [search_unit(v, "/data/value")]
    if name == "variables.source":
        units = []
        for i, item in enumerate(artifact["data"].get("items", ())):
            details = item.get("source_details") or {}
            for kind in ("section", "document"):
                body = details.get(kind) or {}
                if not isinstance(body.get("text"), str) or not body["text"].strip():
                    continue
                where = {k: body[k] for k in ("document_id", "section_id") if body.get(k)}
                if body.get("heading_path"):
                    where["section_path"] = body["heading_path"]
                units.append(
                    Unit(f"/data/items/{i}/source_details/{kind}/text", body["text"], where)
                )
        return units or None
    if name == "web.fetch" and isinstance(v.get("passages"), list):
        if v.get("reading_scope") == "title_only" or verification_only(v):
            return None
        places = v.get("locations") or []
        return [
            Unit(f"/data/value/passages/{i}", t, places[i] if places else {})
            for i, t in enumerate(v["passages"])
        ]
    page = v.get("content") if name == "literature.read" else v
    if (
        name in {"literature.contents", "literature.read"}
        and isinstance(page, dict)
        and isinstance(page.get("units"), list)
    ):
        path = "/data/value/content" if name == "literature.read" else "/data/value"
        return [
            Unit(
                f"{path}/units/{i}/text",
                u.get("text") or "",
                {k: u[k] for k in ("page", "section_path", "anchor", "id") if u.get(k) is not None},
            )
            for i, u in enumerate(page["units"])
        ]
    if name == "research.files" and (v.get("file") or {}).get("purpose") == "literature":
        if v.get("view") == "search":
            return [
                Unit(
                    f"/data/value/items/{i}/text",
                    u["text"],
                    {k: u[k] for k in ("page", "passage_id", "visual_gap") if k in u},
                )
                for i, u in enumerate(v["items"])
            ]
        if v.get("text"):
            return [
                Unit(
                    "/data/value/text",
                    v["text"],
                    {
                        k: x
                        for k, x in (v.get("source") or {}).items()
                        if k in ("page_start", "passage_id")
                    } | ({"visual_gap": True} if v.get("visual_gap") else {}),
                )
            ]
    if name in {"literature.web", "literature.read"}:
        content = v.get("content") or {}
        if isinstance(content, dict):
            if isinstance(content.get("hit"), dict):
                return _context_units(content, "/data/value/content", within)
            if v.get("reading", {}).get("scope") in {
                "citation_only",
                "title_only",
                "search_snippet",
            }:
                return None
            if isinstance(content.get("passages"), list):
                places = content.get("locations") or []
                selected = v.get("reading", {}).get("location", {})
                return [
                    Unit(f"/data/value/content/passages/{i}", t, places[i] if places else selected)
                    for i, t in enumerate(content["passages"])
                ]
            for field in ("source_text", "text", "content"):
                if isinstance(content.get(field), str) and content[field]:
                    return [
                        Unit(
                            "/data/value/content/" + field,
                            content[field],
                            v.get("reading", {}).get("location", {}),
                        )
                    ]
    return None


def document_outline(artifact, units):
    """Navigation labels only. Reading the outline does not acquire the section body."""
    root = artifact["result_ref"]
    headings, tables, seen = [], [], set()
    for unit in units:
        where = unit.location
        ref = root + "#" + unit.path
        titles = where.get("section_path") or []
        if where.get("table"):
            tables.append({"label": where["table"], "read": ref})
        for title in titles:
            if title not in seen:
                seen.add(title)
                headings.append(
                    {
                        "title": title,
                        "read": ref,
                        **({"page": where["page"]} if where.get("page") else {}),
                    }
                )
        if not titles:
            for line in re.finditer(r"[^\n]+", unit.text):
                if len(line[0]) <= 180 and HEADING.match(line[0]):
                    title = line[0].strip()
                    if title not in seen:
                        seen.add(title)
                        heading = ref
                        if len(unit.text) > len(line[0]) + 8 or unit.text.strip() != title:
                            heading += f"/@{line.start()}:{line.end()}"
                        headings.append({
                            "title": title, "read": heading,
                            **({"page": where["page"]} if where.get("page") else {}),
                        })
    return headings, tables


def reading_lines(text):
    """Keep line breaks, examples and indentation. Reflow only oversized single lines."""
    for line in re.finditer(r"[^\n]+(?:\n|\Z)|\n", text):
        start, end = line.span()
        # A line with no structural breaks still needs reversible positions.
        while end - start > 1200:
            window = text[start : start + 1200]
            stops = [m.end() for m in re.finditer(r"(?<=[.!?])\s+|[。！？]\s*", window)]
            words = [m.end() for m in re.finditer(r"\s+", window)]
            size = next((n for n in stops if n >= 600), None)
            if not size:
                size = next((n for n in words if n >= 600), len(window))
            yield start, start + size
            start += size
        if start < end:
            yield start, end


def _find(text, term, *, ignore_spacing=False):
    """Match across line wrapping. Map folded positions back to literal characters."""
    folded = text.casefold()
    if ignore_spacing:
        phrase = "".join(term.casefold().split())
        folded = "".join(folded.split())
        if not phrase or phrase not in folded:
            return
        pattern = re.escape(phrase)
    else:
        pattern = r"\s+".join(map(re.escape, term.casefold().split()))
    if len(folded) == len(text) and not ignore_spacing:
        for hit in re.finditer(pattern, folded):
            yield hit.start(), hit.end() - 1
        return
    positions = [
        i for i, ch in enumerate(text)
        if not (ignore_spacing and ch.isspace())
        for _ in ch.casefold()
    ]
    for hit in re.finditer(pattern, folded):
        yield positions[hit.start()], positions[hit.end() - 1]


def locate(artifact, args, within=""):
    """One coordinate space per saved reading, including discontiguous PDF blocks."""
    base, span = split_span(within)
    units = source_units(artifact, within=base)
    if units is None:
        raise ValueError(
            "Use saved variables.source text, a web.fetch page, literature.contents units, PDF "
            "passages or a saved original reading. evidence.result opens other receipts."
        )
    root = artifact["result_ref"]
    if span and not any(unit.path == base for unit in units):
        raise ValueError("A text range must be within one saved text field.")
    if base:
        units = [u for u in units if u.path == base or u.path.startswith(base + "/")]
        if not units:
            raise ValueError("Select a saved source text field to locate its wording.")
    if args.outline:
        if span:
            raise ValueError("Open the original document for its outline.")
        headings, tables = document_outline(artifact, units)
        entries = [*headings, *tables]
        stop = args.offset + args.limit
        return {
            "outline": entries[args.offset : stop],
            "heading_count": len(headings),
            "table_count": len(tables),
            "offset": args.offset,
            "next_offset": stop if stop < len(entries) else None,
        }
    rows, matches, section = [], [], ""
    isolated = artifact["tool"] in SEARCHES | {"variables.source"} or (
        artifact["tool"] == "research.files" and artifact["data"]["value"].get("view") == "search"
    )
    bounds = {}
    term = " ".join((args.text or "").split())
    for u in units:
        first = len(rows)
        if isolated or "page" in u.location or "section_path" in u.location:
            section = ""
        if u.location.get("section_path"):
            section = " / ".join(u.location["section_path"])
        if u.location.get("section"):
            section = u.location["section"]
        starts = []
        text = selected_text(u.text, span)
        shift = span[0] if span else 0
        for a, b in reading_lines(text):
            line = text[a:b].strip()
            if not u.location.get("section_path") and len(line) <= 180 and HEADING.match(line):
                section = line
            starts.append(a)
            rows.append((u, a + shift, b + shift, section))
        bounds[u.path] = (first, len(rows) - 1)
        if not starts:
            continue
        if term:
            for left, right in _find(text, term, ignore_spacing=args.ignore_spacing):
                matches.append(
                    (
                        first + bisect_right(starts, left) - 1,
                        first + bisect_right(starts, right) - 1,
                    )
                )
        else:
            matches.extend((i, i) for i in range(first, len(rows)))

    def contains(i):
        u, _, _, heading = rows[i]
        page = u.location.get("page", u.location.get("page_start"))
        return (
            (not args.page or args.page == page)
            and (not args.table or args.table.casefold() == u.location.get("table", "").casefold())
            and (not args.section or args.section.strip().casefold() in heading.casefold())
            and (not args.start_line or args.start_line <= i + 1)
            and (not args.end_line or i + 1 <= args.end_line)
        )

    hits = list(dict.fromkeys((a, b) for a, b in matches if contains(a) and contains(b)))
    stop = args.offset + args.limit
    selected = hits[args.offset : stop]
    hit_rows = {i for a, b in selected for i in range(a, b + 1)} if term else set()
    # Merge intersecting context windows, never cross the original text field.
    windows = []
    for a, b in selected:
        low, high = bounds[rows[a][0].path] if isolated else (0, len(rows) - 1)
        left, right = max(low, a - args.before), min(high, b + args.after)
        if windows and left <= windows[-1][1] + (0 if term else 1):
            windows[-1] = windows[-1][0], max(windows[-1][1], right)
        else:
            windows.append((left, right))
    locations, originals, refs = [], {}, []
    for left, right in windows:
        while left <= right:
            unit, a, _, heading = rows[left]
            last = left
            while last < right and rows[last + 1][0] is unit and rows[last + 1][3] == heading:
                last += 1
            b = rows[last][2]
            ref = root + "#" + unit.path
            if (a, b) != (0, len(unit.text)):
                ref += f"/@{a}:{b}"
            refs.append(ref)
            locations.append(
                {
                    **unit.location,
                    **({"section": heading} if heading else {}),
                    "start_line": left + 1,
                    "end_line": last + 1,
                }
            )
            if term and (args.before or args.after):
                locations[-1]["hit_lines"] = [i + 1 for i in range(left, last + 1) if i in hit_rows]
            if args.include_text:
                originals[ref] = unit.text[a:b]
            left = last + 1
    # A missing table produces no matching block. Report affected pages in
    # this search, including a lookup restricted to a single saved paragraph.
    gaps = set()
    reread_gap = artifact["tool"] == "literature.read" and uploaded_visual_gap(
        artifact["data"]["value"]
    )
    if artifact["tool"] in {"web.fetch", "research.files"} or reread_gap:
        for unit in units:
            location = unit.location
            page = location.get("page", location.get("page_start"))
            if page and (reread_gap or location.get("visual_gap")) and args.page in (None, page):
                gaps.add(page)
    return {
        "matched_passages": refs,
        **({"visual_gap_pages": sorted(gaps)} if gaps else {}),
        "locations": locations,
        **({"original_text": originals} if args.include_text else {}),
        "searched_units": len(units),
        "line_count": len(rows),
        "matching_ranges": len(hits),
        **(
            {
                "matching": "Ignored all spacing within a block. Check word boundaries "
                "in the original."
            }
            if args.ignore_spacing else {}
        ),
        "offset": args.offset,
        "next_offset": stop if stop < len(hits) else None,
        "scope": (
            "Only these search hits. Context stops at each separate hit."
            if isolated
            else "This saved reading only. Matching is case-insensitive within each text block."
        ),
        "reading_note": "Use source references for citations or script inputs. "
        "Line numbers are local to this reading. Use start_line and end_line to expand; "
        "follow next_offset for further hits. No match does not establish absence from the work.",
    }


def returned_passages(receipt, pointer):
    """Recover exactly the wording returned in one lookup, in reading order.

    The model sees a list of passages. The saved page keeps parallel locations
    and source keys. An outline or locations without wording are not a reading.
    """
    if receipt.get("tool") != "evidence.find_passages" or receipt.get("status") != "ok":
        return []
    page = (receipt.get("data") or {}).get("value") or {}
    texts = page.get("original_text")
    refs = page.get("matched_passages")
    places = page.get("locations")
    if not isinstance(texts, dict) or not refs or not places or len(refs) != len(places):
        return []
    if pointer not in {"", "/data", "/data/value", "/data/value/original_text"}:
        hit = re.fullmatch(r"/data/value/passages/(0|[1-9][0-9]{0,17})(?:/text)?", pointer)
        if not hit or (index := int(hit[1])) >= len(refs):
            return []
        refs, places = [refs[index]], [places[index]]
    rows = []
    for ref, where in zip(refs, places, strict=True):
        text = texts.get(ref)
        if not isinstance(text, str) or not text or "#/data/" not in ref:
            return []
        rows.append((ref, where, text))
    return rows


def span_location(artifact, path, span):
    line = 1
    for unit in source_units(artifact, within=path) or ():
        if unit.path == path:
            selected_text(unit.text, span)
            rows = list(reading_lines(unit.text))
            starts = [a for a, _ in rows]
            offset = 0
            if artifact["tool"] == "literature.read" and "passage_index" in unit.location:
                # A single reopened slice has reader-relative offsets, while
                # its saved position refers to the original web passage.
                offset = unit.location.get("character_start", 0)
                line = unit.location.get("line_start", line)
            return {
                **{k: v for k, v in unit.location.items() if k != "visual_gap"},
                "character_start": offset + span[0],
                "character_end": offset + span[1],
                "line_start": line - 1 + bisect_right(starts, span[0]),
                "line_end": line - 1 + bisect_right(starts, span[1] - 1),
            }
        line += sum(1 for _ in reading_lines(unit.text))
    return None
