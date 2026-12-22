"""Freeze a read-only, per-file parsing input inventory without ingestion or OCR."""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sqlite3
from pathlib import Path

import pymupdf

from research_literature.catalog.curation import classifications, parsing_plan
from research_literature.catalog.metadata_sources import save_json
from research_literature.commands.manage import audit
from research_literature.releases import catalog_path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_pdf(path):
    """Screen every page's existing text/image geometry; never render or recognize text."""
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            return {"readable": False, "reason": "encrypted"}
        text_pages, image_only, sparse = [], [], []
        total_characters = 0
        for i, page in enumerate(pdf):
            text = page.get_text("text")
            characters = sum(not c.isspace() for c in text)
            total_characters += characters
            if characters >= 20:
                text_pages.append(i + 1)
                continue
            area = max(1, page.rect.get_area())
            image_area = sum(
                (pymupdf.Rect(x["bbox"]) & page.rect).get_area() for x in page.get_image_info()
            )
            (image_only if image_area / area >= 0.85 else sparse).append(i + 1)
        return {
            "readable": True,
            "pages": len(pdf),
            "text_pages": len(text_pages),
            "image_only_pages": image_only,
            "sparse_or_blank_pages": sparse,
            "native_characters": total_characters,
            "outline_entries": len(pdf.get_toc()),
        }


def disposition(row, check, priority, known):
    plan = parsing_plan(
        row
        | {"work_id": row.get("work_id", ""), "sha256": row.get("sha256", ""), "screening": check},
        priority,
        {"known_document_issues": known},
    )
    if plan["selection_status"] == "suppressed":
        return "suppressed", ["nonselected_version"]
    return ("review_hold" if plan["eligibility"] == "hold" else "native_text_candidate"), plan[
        "hold_reasons"
    ]


def freeze(root, classification, policy, output):
    if output.exists():
        raise ValueError("A baseline is immutable: output must not exist")
    stage = output.with_name(output.name + ".preparing")
    stage.mkdir(parents=True)
    selected = json.loads(classification.read_text())
    records = {r["work_id"]: r for r in selected["records"]}
    if len(records) != len(selected["records"]):
        raise ValueError("Duplicate classification work IDs")
    installed = classifications(root)

    def without_batch(record):
        return {k: v for k, v in record.items() if k != "catalogue_batch_id"}

    if installed and {r["work_id"]: without_batch(r) for r in installed} != {
        k: without_batch(v) for k, v in records.items()
    }:
        raise ValueError("Classification input differs from the authoritative catalogue")
    config = json.loads(policy.read_text())
    original_audit = audit(root)
    save_json(stage / "resource-audit.json", original_audit)
    if not original_audit["passed"]:
        raise ValueError("Source audit failed; see unpublished .preparing directory")
    rows, works = [], []
    with sqlite3.connect(catalog_path(root).as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        for r in db.execute("SELECT work_id,payload FROM works ORDER BY work_id"):
            works.append({"work_id": r["work_id"], "metadata": json.loads(r["payload"])})
        if set(records) != {r["work_id"] for r in works}:
            raise ValueError("Classification IDs do not cover the current catalogue exactly")
        titles = {r["work_id"]: r["metadata"].get("title") for r in works}
        documents = db.execute(
            "SELECT d.*,s.parse_status,s.search_allowed,s.hybrid_indexed,"
            "s.reading_status,s.active_representation FROM documents d "
            "JOIN document_state s USING(document_id) ORDER BY d.document_id"
        ).fetchall()
        for index, r in enumerate(documents):
            row = dict(r)
            path = (root / row["source_path"]).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError("Document path escapes literature root")
            if digest(path) != row["sha256"]:
                raise ValueError("Document hash changed: " + row["document_id"])
            try:
                check = inspect_pdf(path)
            except Exception as error:
                check = {"readable": False, "reason": type(error).__name__ + ": " + str(error)}
            label = records[row["work_id"]]
            route, holds = disposition(
                row, check, label["priority"], config["known_document_issues"]
            )
            rows.append(
                {
                    k: row[k]
                    for k in (
                        "document_id",
                        "work_id",
                        "sha256",
                        "source_path",
                        "status",
                        "parse_status",
                        "search_allowed",
                        "hybrid_indexed",
                        "active_representation",
                    )
                }
                | {
                    "title": titles[row["work_id"]],
                    "priority": label["priority"],
                    "categories": label["categories"],
                    "screening": check,
                    "route": route,
                    "holds": holds,
                    "bytes": path.stat().st_size,
                }
            )
            if (index + 1) % 100 == 0:
                print(f"PDF screening {index + 1}/{len(documents)}", flush=True)
        with sqlite3.connect(stage / "catalog.sqlite") as backup:
            db.backup(backup)
            backup.execute("PRAGMA journal_mode=DELETE")
        review_states = dict(
            db.execute("SELECT status,count(*) FROM metadata_review GROUP BY status")
        )
    actual = {p.resolve() for p in (root / "documents").rglob("*") if p.is_file()}
    registered = {(root / r["source_path"]).resolve() for r in rows}
    if actual != registered:
        raise ValueError("Unregistered or missing physical files under documents/")
    summary = {
        "works": len(works),
        "documents": len(rows),
        "bibliographic_only_works": sorted(set(records) - {r["work_id"] for r in rows}),
        "pdf_bytes": sum(r["bytes"] for r in rows),
        "pages": sum(r["screening"].get("pages", 0) for r in rows),
        "files_over_100_pages": sum(r["screening"].get("pages", 0) >= 100 for r in rows),
        "maximum_pages": max(r["screening"].get("pages", 0) for r in rows),
        "routes": dict(collections.Counter(r["route"] for r in rows)),
        "hold_reasons": dict(collections.Counter(h for r in rows for h in r["holds"])),
        "parse_states": dict(collections.Counter(r["parse_status"] for r in rows)),
        "priorities": dict(collections.Counter(r["priority"] for r in records.values())),
        "categories": dict(
            collections.Counter(c for r in records.values() for c in r["categories"])
        ),
        "metadata_review_states": review_states,
        "missing": {
            k: sum(not w["metadata"].get(k) for w in works) for k in ("authors", "year", "doi")
        },
        "classification_applied_to_catalogue": bool(installed),
        "source_catalogue_modified": False,
        "screening_is_not_extraction_quality_validation": True,
    }
    save_json(stage / "works.json", works)
    save_json(stage / "documents.json", rows)
    save_json(stage / "classification.json", selected)
    save_json(stage / "parser-policy.json", config)
    save_json(stage / "summary.json", summary)
    save_json(
        stage / "manifest.json",
        {
            "format": 1,
            "classification_source_sha256": digest(classification),
            "checker_sha256": digest(Path(__file__)),
            "files": [
                {"path": p.name, "sha256": digest(p)}
                for p in sorted(stage.iterdir())
                if p.is_file()
            ],
        },
    )
    stage.rename(output)
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("classification", type=Path)
    p.add_argument("policy", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    freeze(a.root, a.classification, a.policy, a.output)
