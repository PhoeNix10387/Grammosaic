"""Export candidate section hierarchy without modifying raw parses or the catalogue."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pymupdf

from research_literature.preparation.structure import build_structure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("parsed", type=Path)
    parser.add_argument("run_input", type=Path, help="Profiler input.json binding PDF to this run")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Choose a new structure output; previous derived versions are preserved")
    digest = hashlib.file_digest(args.pdf.open("rb"), "sha256").hexdigest()
    provenance = json.loads(args.run_input.read_text())
    if provenance["sha256"] != digest or args.run_input.parent != args.parsed.parent:
        raise SystemExit("PDF/run-output binding mismatch")
    parsed = json.loads(args.parsed.read_text())
    with pymupdf.open(args.pdf) as pdf:
        if [p["page_idx"] for p in parsed["pages"]] != list(range(len(pdf))):
            raise SystemExit("Complete ordered physical-page coverage is required")
        result = build_structure(
            parsed,
            pdf.get_toc(),
            document_sha256=digest,
            representation_sha256=hashlib.file_digest(args.parsed.open("rb"), "sha256").hexdigest(),
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with Path(build_structure.__code__.co_filename).open("rb") as implementation:
        result["implementation_sha256"] = hashlib.file_digest(implementation, "sha256").hexdigest()
    with args.output.open("x") as target:
        json.dump(result, target, ensure_ascii=False, indent=2)
        target.write("\n")
    print(
        json.dumps(
            {
                "nodes": len(result["nodes"]),
                "unresolved_headings": len(result["unresolved_headings"]),
            }
        )
    )


if __name__ == "__main__":
    main()
