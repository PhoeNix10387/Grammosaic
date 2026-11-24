"""Count native MinerU postprocessing candidates without constructing an API client."""

import collections
import hashlib
import json
from importlib.metadata import version
from pathlib import Path


def main():
    import argparse

    from research_literature.commands.paths import default_library

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_library())
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from mineru.backend.postprocess.table_merge.llm_cell_merge import (
        _find_continued_table_pairs,
        _prepare_cell_merge_candidate,
    )
    from mineru.backend.postprocess.title_leveling import _collect_paragraph_title_groups
    from mineru.parser import ParseResult

    if version("mineru") != "4.0.7":
        raise ValueError("Recheck counting logic for a different MinerU version")
    root = args.root
    pointer = json.loads((root / "parsed/current.json").read_text())
    manifest_path = root / pointer["manifest"]
    manifest = json.loads(manifest_path.read_text())
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for i, doc in enumerate(manifest["documents"]):
        path = root / doc["versions"]["raw"] / "document.json"
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != doc["files"][str(path.relative_to(root))]["sha256"]:
            raise ValueError("Changed raw asset")
        parsed = ParseResult.from_json(raw.decode()).middle_json
        if not parsed.is_full_document:
            raise ValueError("Partial document")
        groups = _collect_paragraph_title_groups(parsed.pages)
        tables = [
            c
            for a, b in _find_continued_table_pairs(parsed.pages)
            if (c := _prepare_cell_merge_candidate(a, b)) is not None
        ]
        row = {
            "document_id": doc["document_id"],
            "tier": doc["tier"],
            "pages": doc["pages"],
            "title_calls": len(groups),
            "table_calls": len(tables),
            "titles": sum(map(len, groups)),
            "max_titles_in_call": max(map(len, groups), default=0),
            "calls": len(groups) + len(tables),
        }
        if "refined" in doc["versions"]:
            report = json.loads((root / doc["versions"]["refined"] / "refinement.json").read_text())
            row["saved_request_records"] = dict(
                collections.Counter(r["operation"] for r in report["requests"])
            )
        rows.append(row)
        if (i + 1) % 200 == 0:
            print("Counted", i + 1, flush=True)
    summary = {}
    for tier in ["standard", "advanced"]:
        selected = [r for r in rows if r["tier"] == tier]
        summary[tier] = {
            "documents": len(selected),
            **{
                k: sum(r[k] for r in selected)
                for k in ["title_calls", "table_calls", "calls", "titles"]
            },
            "documents_with_calls": sum(r["calls"] > 0 for r in selected),
            "documents_without_calls": sum(r["calls"] == 0 for r in selected),
            "max_calls_per_document": max((r["calls"] for r in selected), default=0),
            "max_titles_in_call": max((r["max_titles_in_call"] for r in selected), default=0),
        }
    result = {
        "mineru": version("mineru"),
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "summary": summary,
        "documents": rows,
        "pending_documents": len(manifest.get("pending_document_ids", [])),
        "scope": (
            "Native candidate requests on raw assets, excluding retries; "
            "no API client or inference."
        ),
    }
    (out / "counts.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
