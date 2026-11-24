"""Read-only full-release screening; flags are review candidates, never automatic exclusions."""

import argparse
import collections
import hashlib
import json
import random
import re
import sqlite3
from pathlib import Path

NAV = re.compile(
    r"^(?:(?:general|subject|author|name|language|word|analytical)\s+)?index$"
    r"|^(?:table of )?contents$|^索引$|^目录$",
    re.I,
)
BIB = re.compile(
    r"^(?:\d+[.\s]*)?(?:references(?: cited| and notes)?|bibliography|literature cited"
    r"|works cited|参考文献)$",
    re.I,
)
LOCATOR = re.compile(r"^.{1,95}?(?:,\s*|\s{2,}|\.{2,})\d{1,4}(?:\s*[-–,]\s*\d{1,4})*\s*$")
YEAR_ENTRY = re.compile(r"^.{2,100}?\b(?:18|19|20)\d{2}[a-z]?[).,:\s]")
EXAMPLE = re.compile(r"^\s*\(\d+[a-z]?\)\s|^\s*\d+\.\s*[a-z]\.\s")


def signals(block):
    text = block["search_text"]
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    titles = [str(s).strip().strip(".:") for s in block.get("section_path", [])]
    flags = []
    if any(NAV.fullmatch(s) for s in titles):
        flags.append("navigation_section")
    if any(BIB.fullmatch(s) for s in titles):
        flags.append("bibliography_section")
    locators = sum(bool(LOCATOR.match(s)) for s in lines)
    if locators >= 5 and locators / max(len(lines), 1) >= 0.4:
        flags.append("locator_list")
    if sum(bool(re.search(r"\.{3,}\s*\d+\s*$", s)) for s in lines) >= 3:
        flags.append("contents_leaders")
    if sum(bool(YEAR_ENTRY.match(s)) for s in lines) >= 4:
        flags.append("reference_like_lines")
    cues = [
        r"(?im)^Citation:",
        r"(?im)^Correspond(?:ing|ence)",
        r"(?im)^Received:",
        r"(?im)^Accepted:",
        r"(?im)^Copyright",
        r"(?im)^Competing Interests:",
        r"(?im)^Author contributions",
    ]
    if sum(bool(re.search(p, text)) for p in cues) >= 2:
        flags.append("publication_metadata")
    if "<table" in text.lower() or re.search(r"(?m)^\s*(?:def \w+\(|import \w+|library\()", text):
        flags.append("table_or_code_markup")
    if sum(bool(EXAMPLE.match(s)) for s in lines) >= 2:
        flags.append("embedded_numbered_examples")
    return flags


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--chunks",
        type=Path,
        required=True,
    )
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    if a.output.exists():
        raise FileExistsError(a.output)
    a.output.mkdir(parents=True)
    manifest = json.loads((a.chunks / "manifest.json").read_text())
    counts = collections.Counter()
    docs = collections.defaultdict(set)
    scanned = flagged = 0
    sample = []
    rng = random.Random(0)
    out = sqlite3.connect(a.output / "candidates.sqlite")
    out.execute(
        "CREATE TABLE candidates(chunk_id TEXT PRIMARY KEY,document_id TEXT,"
        "flags TEXT,payload TEXT)"
    )
    for number, rec in enumerate(manifest["documents"]):
        path = a.chunks / rec["relative_path"]
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != rec["sqlite_sha256"]:
                raise ValueError("Changed input shard")
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as source:
            for (payload,) in source.execute(
                "SELECT payload FROM chunks WHERE role='body' ORDER BY id"
            ):
                b = json.loads(payload)
                scanned += 1
                flags = signals(b)
                if flags:
                    flagged += 1
                    out.execute(
                        "INSERT INTO candidates VALUES (?,?,?,?)",
                        (b["id"], b["document_id"], json.dumps(flags), payload),
                    )
                    for flag in flags:
                        counts[flag] += 1
                        docs[flag].add(b["document_id"])
                else:
                    # Seeded reservoir of unflagged blocks for a limited false-negative check.
                    n = scanned - flagged
                    if len(sample) < 24:
                        sample.append(b)
                    else:
                        j = rng.randrange(n)
                        if j < 24:
                            sample[j] = b
        if (number + 1) % 200 == 0:
            print("Scanned", number + 1, "documents", flush=True)
    out.commit()
    out.close()
    result = {
        "status": "screened_requires_review",
        "scanned_body_blocks": scanned,
        "flagged_blocks": flagged,
        "signal_counts": dict(counts),
        "signal_document_counts": {k: len(v) for k, v in docs.items()},
        "manifest_sha256": hashlib.sha256((a.chunks / "manifest.json").read_bytes()).hexdigest(),
        "limitations": (
            "Heuristics flag candidates only; no full semantic classification "
            "or automatic source changes."
        ),
    }
    (a.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    (a.output / "unflagged-sample.json").write_text(
        json.dumps(sample, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
