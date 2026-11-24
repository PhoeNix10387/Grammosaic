"""Only prose is retrievable; other native units remain addressable reading context."""

import math
import re
from bisect import bisect_right

from research_literature.preparation.chunking import COUNTER, EXAMPLE
from research_literature.reading.text import budget, digest

POLICY = "prose-only-v4"
VARIANT = "prose-only"
OVERLAP = 80


def balanced_cores(unit):
    """Balance primary content first, preferring nearby sentence boundaries within capacity."""
    text = unit["text"]
    maximum = 700 - OVERLAP
    token_ends, costs = [], [0]
    for token in re.finditer(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]", text):
        token_ends.append(token.end())
        costs.append(costs[-1] + budget(token.group()))
    sentences = [m.end() for m in re.finditer(r'[.!?。！？][”’"\']?\s+|[。！？]', text)]
    words = [m.end() for m in re.finditer(r"\s+", text)]
    start, remaining = 0, costs[-1]
    parts = math.ceil(remaining / maximum)
    while parts > 1:
        target = remaining / parts
        lower, upper = (
            max(1, remaining - (parts - 1) * maximum),
            min(maximum, remaining - parts + 1),
        )
        base = costs[bisect_right(token_ends, start)]

        def choose(
            positions,
            near=False,
            *,
            start=start,
            base=base,
            lower=lower,
            upper=upper,
            target=target,
        ):
            candidates = []
            for end in positions:
                if not start < end < len(text):
                    continue
                count = costs[bisect_right(token_ends, end)] - base
                if lower <= count <= upper and (not near or abs(count - target) <= target * 0.15):
                    candidates.append((abs(count - target), end))
            return min(candidates)[1] if candidates else None

        end = choose(sentences, near=True) or choose(words) or choose(token_ends)
        if end is None:
            # An exceptionally long unbroken token has no internal word boundary.
            lo, hi = start + 1, len(text) - 1
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if budget(text[start:mid]) <= target:
                    lo = mid
                else:
                    hi = mid - 1
            end = lo
        yield {"unit_id": unit["id"], "start": start, "end": end}
        start = end
        remaining = budget(text[start:])
        parts -= 1
    yield {"unit_id": unit["id"], "start": start, "end": len(text)}


def paragraph_spans(unit):
    """Only forced paragraph splits repeat a bounded source suffix; primary coverage is disjoint."""
    if budget(unit["text"]) <= 700:
        yield {"unit_id": unit["id"], "start": 0, "end": len(unit["text"])}
        return
    previous = None
    for core in balanced_cores(unit):
        span = dict(core)
        if previous:
            start, end = previous["start"], core["start"]
            text = unit["text"][start:end]
            # Prefer the last complete sentence; otherwise a bounded suffix at a word boundary.
            boundaries = [0] + [m.end() for m in re.finditer(r'[.!?。！？][”’"\']?\s+', text)]
            candidates = [p for p in boundaries if text[p:].strip() and budget(text[p:]) <= OVERLAP]
            if not candidates:
                boundaries = [0] + [m.end() for m in re.finditer(r"\s+|(?<=[。！？])", text)]
                candidates = [
                    p for p in boundaries if text[p:].strip() and budget(text[p:]) <= OVERLAP
                ]
                if not candidates:
                    # Unbroken multilingual text: retain exact character offsets as fallback.
                    candidates = [
                        p
                        for p in range(max(0, len(text) - OVERLAP), len(text))
                        if budget(text[p:]) <= OVERLAP
                    ]
                prefix = min(candidates) if candidates else None
            else:
                prefix = max(candidates)
            if prefix is not None:
                span["start"] = start + prefix
                span["overlap_end"] = core["start"]
        yield span
        previous = core


def is_prose(unit):
    return (
        unit["role"] == "body"
        and unit["kind"] == "text"
        and bool(unit["text"].strip())
        and not EXAMPLE.match(unit["text"])
    )


def prose_blocks(units):
    by_id = {u["id"]: u for u in units}
    positions = {u["id"]: i for i, u in enumerate(units)}
    groups, pending = [], []

    def size(spans):
        return sum(budget(by_id[s["unit_id"]]["text"][s["start"] : s["end"]]) for s in spans)

    def flush():
        nonlocal pending
        if pending:
            groups.append((True, pending))
            pending = []

    for unit in units:
        if unit["role"] == "marginal" or not unit["text"].strip():
            continue
        if pending and by_id[pending[0]["unit_id"]]["section"] != unit["section"]:
            flush()
        if not is_prose(unit):
            groups.append((False, [{"unit_id": unit["id"], "start": 0, "end": len(unit["text"])}]))
            continue
        for span in paragraph_spans(unit):
            if "overlap_end" in span:
                flush()
            if pending and size(pending + [span]) > 700:
                flush()
            pending.append(span)
    flush()
    groups.sort(key=lambda entry: (positions[entry[1][0]["unit_id"]], entry[1][0]["start"]))

    # Absorb small prose tails without mixing object text into the retrieval representation.
    merged, last_body = [], None
    for searchable, spans in groups:
        if searchable:
            previous = merged[last_body][1] if last_body is not None else None
            if (
                previous
                and by_id[previous[0]["unit_id"]]["section"]
                == by_id[spans[0]["unit_id"]]["section"]
                and size(spans) < 150
                and "overlap_end" not in spans[0]
                and size(previous + spans) <= 900
            ):
                previous.extend(spans)
                continue
            last_body = len(merged)
        merged.append((searchable, spans))

    blocks = []
    for searchable, spans in merged:
        members = [by_id[s["unit_id"]] for s in spans]
        text = "\n\n".join(
            u["text"][s["start"] : s["end"]] for u, s in zip(members, spans, strict=True)
        )
        context = []
        if searchable:
            start, end = positions[members[0]["id"]], positions[members[-1]["id"]]
            for index in range(max(0, start - 1), min(len(units), end + 2)):
                other = units[index]
                if (
                    not is_prose(other)
                    and other["role"] != "marginal"
                    and other["text"].strip()
                    and other["section"] == members[0]["section"]
                ):
                    context.append({"unit_id": other["id"], "relation": "nearby_context_only"})
        blocks.append(
            {
                "id": "chunk:" + digest([POLICY, COUNTER, spans]),
                "document_id": members[0]["document_id"],
                "variant": VARIANT,
                "policy": POLICY,
                "spans": spans,
                "role": "body" if searchable else "context",
                "searchable": searchable,
                "search_text": text if searchable else "",
                "semantic_text": text if searchable else "",
                "rerank_text": text if searchable else "",
                "source_text": text,
                "budget_units": budget(text),
                "oversized": budget(text) > 900,
                "section": members[0]["section"],
                "section_path": members[0]["section_path"],
                "section_evidence": members[0]["section_evidence"],
                "pages": sorted({u["page"] for u in members}),
                "kinds": sorted({u["kind"] for u in members}),
                "quote_mode": (
                    "Resolve source spans; omitted objects and joins are not continuous prose"
                ),
                "parent_id": None,
                "related": context,
            }
        )
    for i, block in enumerate(blocks):
        block["previous_id"] = blocks[i - 1]["id"] if i else None
        block["next_id"] = blocks[i + 1]["id"] if i + 1 < len(blocks) else None
    return blocks
