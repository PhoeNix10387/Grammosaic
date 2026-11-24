"""Check page coverage and coarse native-text retention for an isolated MinerU run."""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
from pathlib import Path

import pymupdf

from research_literature.preparation.structure import block_text, normalized


def audit(pdf_path, run):
    provenance = json.loads((run / "input.json").read_text())
    with pdf_path.open("rb") as source:
        assert hashlib.file_digest(source, "sha256").hexdigest() == provenance["sha256"]
    parsed = json.loads((run / "document.json").read_text())
    pages = parsed["pages"]
    indices = [p["page_idx"] for p in pages]
    with pymupdf.open(pdf_path) as pdf:
        expected = set(range(len(pdf)))
        if provenance.get("page_range"):
            expected = set()
            for span in provenance["page_range"].split(","):
                ends = [int(x) for x in span.split("-")]
                expected.update(range(ends[0] - 1, ends[-1]))
        per_page = []
        titles = collections.Counter()
        for page in pages:
            idx = page["page_idx"]
            blocks = page.get("blocks", [])
            native = pdf[idx].get_text()
            spans = [b[4] for b in pdf[idx].get_text("blocks") if b[6] == 0]
            longest = max(spans, key=len, default="")
            words = longest.split()
            probe = " ".join(words[:16]) if len(words) >= 16 else ""
            output_text = " ".join(block_text(b.get("content")) for b in blocks)
            titles.update(str(b.get("level")) for b in blocks if b["type"] == "paragraph_title")
            per_page.append(
                {
                    "page": idx + 1,
                    "native_characters": len(native.strip()),
                    "blocks": len(blocks),
                    "duplicate_block_indices": len(blocks) - len({b["index"] for b in blocks}),
                    "native_probe_sha256": hashlib.sha256(probe.encode()).hexdigest()
                    if probe
                    else None,
                    "native_probe_retained": normalized(probe) in normalized(output_text)
                    if probe
                    else None,
                }
            )
        missing = sorted(expected - set(indices))
        extra = sorted(set(indices) - expected)
        result = {
            "source_pages": len(pdf),
            "requested_pages": len(expected),
            "output_pages": len(pages),
            "missing_indices": missing,
            "unexpected_indices": extra,
            "duplicate_pages": len(indices) - len(set(indices)),
            "ordered": indices == sorted(indices),
            "native_nonempty_pages_without_blocks": [
                p["page"] for p in per_page if p["native_characters"] > 100 and not p["blocks"]
            ],
            "paragraph_title_levels": dict(titles),
            "per_page": per_page,
            "scope": (
                "Coverage and normalized native-text probes, not content or hierarchy accuracy. "
                "Corrupt native PDF mappings are not a valid transcription reference."
            ),
        }
        result["page_coverage_passed"] = not missing and not extra and not result["duplicate_pages"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(args.pdf, args.run)
    with args.output.open("x") as target:
        json.dump(result, target, ensure_ascii=False, indent=2)
        target.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k != "per_page"}, indent=2))
    if not result["page_coverage_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
