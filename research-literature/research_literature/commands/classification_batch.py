"""Offline classification preparation and review validation; never invokes a classifier."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from research_literature.catalog.curation import CATEGORIES, VERSION

FIELDS = {
    "title",
    "authors",
    "editors",
    "year",
    "published_date",
    "venue",
    "publisher",
    "volume",
    "issue",
    "pages",
    "article_number",
    "doi",
    "isbn",
    "issn",
    "resource_type",
    "bibliographic_url",
    "source_abstract",
    "author_keywords",
}


def load(path):
    return json.loads(Path(path).read_text())


def save_new(path, data):
    with Path(path).open("x") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def readonly(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def prepare(catalog, output, standard, context, batch_size=24):
    """Copy only factual input tables under a consistent read transaction."""
    output = Path(output)
    stage = output.with_name(output.name + ".preparing")
    if output.exists() or stage.exists():
        raise ValueError("Output/staging exists; inspect it instead of overwriting a frozen bundle")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    standard_text = Path(standard).read_text()
    if f"版本：{VERSION}" not in standard_text:
        raise ValueError("Unexpected standard version")
    stage.mkdir(parents=True)
    (stage / "NOT_READY.txt").write_text("Preparation incomplete; do not dispatch coders.\n")
    (stage / "batches").mkdir()
    for name, source in [("standard.md", standard), ("context.md", context)]:
        (stage / name).write_bytes(Path(source).read_bytes())
    with readonly(catalog) as source, sqlite3.connect(stage / "evidence.sqlite") as target:
        source.execute("BEGIN")
        target.executescript("""
            CREATE TABLE works(work_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE documents(document_id TEXT PRIMARY KEY, work_id TEXT NOT NULL,
                sha256 TEXT NOT NULL, source_path TEXT, status TEXT);
            CREATE TABLE passages(id TEXT PRIMARY KEY, work_id TEXT NOT NULL,
                document_id TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX passages_work ON passages(work_id);
            CREATE INDEX documents_work ON documents(work_id);
        """)
        works = []
        abstracts = 0
        for wid, raw in source.execute("SELECT work_id,payload FROM works ORDER BY work_id"):
            original = json.loads(raw)
            payload = {k: v for k, v in original.items() if k in FIELDS}
            works.append(wid)
            abstract = payload.get("source_abstract") or {}
            abstracts += bool(abstract.get("text", "").strip())
            target.execute("INSERT INTO works VALUES (?,?)", (wid, json.dumps(payload)))
        target.executemany(
            "INSERT INTO documents VALUES (?,?,?,?,?)",
            source.execute("SELECT document_id,work_id,sha256,source_path,status FROM documents"),
        )
        target.executemany(
            "INSERT INTO passages VALUES (?,?,?,?)",
            source.execute("SELECT id,work_id,document_id,payload FROM source_passages"),
        )
        target.commit()
        counts = {
            t: target.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in ["works", "documents", "passages"]
        }
        counts["works_with_source_abstract"] = abstracts
        counts["works_with_passages"] = target.execute(
            "SELECT count(DISTINCT work_id) FROM passages"
        ).fetchone()[0]
        counts["works_without_local_file"] = target.execute(
            "SELECT count(*) FROM works WHERE work_id NOT IN (SELECT work_id FROM documents)"
        ).fetchone()[0]
        counts["document_states"] = dict(
            target.execute("SELECT status,count(*) FROM documents GROUP BY status")
        )
        unresolved_inputs = []
        for wid, raw in target.execute(
            "SELECT work_id,payload FROM works WHERE work_id NOT IN (SELECT work_id FROM passages)"
        ):
            d = json.loads(raw)
            if not (d.get("source_abstract") or {}).get("text", "").strip():
                unresolved_inputs.append(
                    {
                        "work_id": wid,
                        "title": d.get("title"),
                        "official_url": d.get("bibliographic_url"),
                    }
                )
        counts["works_without_abstract_or_passages"] = len(unresolved_inputs)
    batches = []
    for start in range(0, len(works), batch_size):
        bid = f"B{len(batches) + 1:03}"
        batch = {
            "batch_id": bid,
            "standard_version": VERSION,
            "work_ids": works[start : start + batch_size],
        }
        save_new(stage / "batches" / f"{bid}.json", batch)
        batches.append({"batch_id": bid, "works": len(batch["work_ids"])})
    save_new(stage / "evidence-gaps.json", unresolved_inputs)
    frozen = {
        str(f.relative_to(stage)): sha(f)
        for f in sorted(stage.rglob("*"))
        if f.is_file() and f.name != "NOT_READY.txt"
    }
    bundle_id = hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()
    manifest = {
        "bundle_id": bundle_id,
        "standard_version": VERSION,
        "state": "prepared_not_started",
        "classification_started": False,
        "source_catalog": str(Path(catalog).resolve()),
        "batch_size": batch_size,
        "counts": counts,
        "batches": batches,
        "files": frozen,
        "model": "gpt-6-sol",
        "reasoning_effort": "low",
        "coders_per_work": 2,
        "assignments_applied": False,
    }
    save_new(stage / "manifest.json", manifest)
    verify(stage)
    (stage / "NOT_READY.txt").unlink()
    stage.rename(output)
    return manifest


def verify(bundle):
    bundle = Path(bundle)
    m = load(bundle / "manifest.json")
    if m["standard_version"] != VERSION:
        raise ValueError("Wrong standard")
    expected_id = hashlib.sha256(json.dumps(m["files"], sort_keys=True).encode()).hexdigest()
    if expected_id != m["bundle_id"]:
        raise ValueError("Bundle identity mismatch")
    for name, digest in m["files"].items():
        path = bundle / name
        if not path.resolve().is_relative_to(bundle.resolve()) or sha(path) != digest:
            raise ValueError(f"Frozen input changed: {name}")
    ids = []
    for b in m["batches"]:
        data = load(bundle / "batches" / f"{b['batch_id']}.json")
        if data["batch_id"] != b["batch_id"] or len(data["work_ids"]) != b["works"]:
            raise ValueError("Batch membership/count mismatch")
        ids.extend(data["work_ids"])
    with readonly(bundle / "evidence.sqlite") as db:
        all_ids = {r[0] for r in db.execute("SELECT work_id FROM works")}
    if len(ids) != len(set(ids)) or set(ids) != all_ids:
        raise ValueError("Batches omit or repeat works")
    return m


def validate_records(rows, expected, db):
    if len(rows) != len(expected) or {r["work_id"] for r in rows} != set(expected):
        raise ValueError("Missing, duplicate or unexpected work IDs")
    for row in rows:
        cats = row["categories"]
        if row["standard_version"] != VERSION or len(cats) != len(set(cats)):
            raise ValueError("Version or duplicate categories")
        if not set(cats) <= CATEGORIES or row["priority"] not in {"P1", "P2", "P3", "U"}:
            raise ValueError("Invalid category/priority")
        if not row["reason"].strip() or not isinstance(row["unresolved"], list):
            raise ValueError("Reason/unresolved missing")
        if (not cats or row["priority"] == "U") and not row["unresolved"]:
            raise ValueError("Uncertain decisions require explanation")
        substantive = False
        for basis in row["basis"]:
            kind, locator = basis["kind"], basis["locator"]
            if not basis["note"].strip():
                raise ValueError("Reading depth is required")
            if kind == "source-passage":
                pid = locator.removeprefix("passage:")
                item = db.execute("SELECT work_id FROM passages WHERE id=?", (pid,)).fetchone()
                if not item or item[0] != row["work_id"]:
                    raise ValueError("Passage does not belong to the classified work")
                substantive = True
            elif kind == "source-abstract":
                item = db.execute(
                    "SELECT payload FROM works WHERE work_id=?", (row["work_id"],)
                ).fetchone()
                if (
                    locator != f"abstract:{row['work_id']}"
                    or not (json.loads(item[0]).get("source_abstract") or {})
                    .get("text", "")
                    .strip()
                ):
                    raise ValueError("Abstract is absent or incorrectly identified")
                substantive = True
            elif kind == "local-pdf-text":
                item = db.execute(
                    "SELECT work_id,sha256 FROM documents WHERE document_id=?", (locator,)
                ).fetchone()
                if not item or item[0] != row["work_id"] or item[1] != basis.get("sha256"):
                    raise ValueError("Local PDF identity/hash does not match the classified work")
                pages = basis.get("pages")
                if (
                    not isinstance(pages, list)
                    or not pages
                    or any(type(page) is not int or page < 1 for page in pages)
                    or len(pages) != len(set(pages))
                ):
                    raise ValueError("Local PDF reading requires distinct positive page numbers")
                # File bytes, page bounds and content are checked in the resource audit/review.
                # Pure record validation needs no installed PDF library or source files.
                substantive = True
            elif kind == "official-web-text":
                if not re.match(r"https?://[^/]+", locator) or not basis.get("accessed_at"):
                    raise ValueError("Official text requires URL and access date")
                substantive = True  # Human review still checks identity/content and failed reads.
            elif kind != "bibliography":
                raise ValueError("Unknown evidence kind")
        if row["priority"] != "U" and not substantive:
            raise ValueError("Determinate classification needs actual source content")


def compare(bundle, batch_id, a_path, b_path):
    bundle = Path(bundle)
    manifest = verify(bundle)
    batch = load(bundle / "batches" / f"{batch_id}.json")
    coders = {}
    with readonly(bundle / "evidence.sqlite") as db:
        for label, path in [("a", a_path), ("b", b_path)]:
            data = load(path)
            if any(
                data.get(k) != v
                for k, v in {
                    "bundle_id": manifest["bundle_id"],
                    "batch_id": batch_id,
                    "coder": label,
                    "standard_version": VERSION,
                    "model": "gpt-6-sol",
                    "reasoning_effort": "low",
                }.items()
            ):
                raise ValueError("Wrong input/batch/coder/version")
            clocks = [
                data.get(k)
                for k in ["context_started_at_epoch", "started_at_epoch", "completed_at_epoch"]
            ]
            if not all(
                isinstance(t, (int, float))
                and not isinstance(t, bool)
                and float("-inf") < t < float("inf")
                for t in clocks
            ):
                raise ValueError("Actual finite timestamps required")
            if clocks != sorted(clocks):
                raise ValueError("Timestamps are not chronological")
            validate_records(data["records"], batch["work_ids"], db)
            coders[label] = {r["work_id"]: r for r in data["records"]}
    disagreements, review = [], []
    for wid in batch["work_ids"]:
        a, b = coders["a"][wid], coders["b"][wid]
        if set(a["categories"]) != set(b["categories"]) or a["priority"] != b["priority"]:
            disagreements.append(wid)
        if any(
            r["priority"] in {"P1", "U"} or len(r["categories"]) >= 3 or r["unresolved"]
            for r in [a, b]
        ):
            review.append(wid)
    return {
        "bundle_id": manifest["bundle_id"],
        "batch_id": batch_id,
        "standard_version": VERSION,
        "works": len(batch["work_ids"]),
        "coder_sha256": {"a": sha(a_path), "b": sha(b_path)},
        "disagreements": disagreements,
        "additional_review": review,
        "state": "awaiting_parent_review",
        "applied": False,
    }


def adjudicate(bundle, batch_id, a_path, b_path, decisions):
    comparison = compare(bundle, batch_id, a_path, b_path)
    if any(
        decisions.get(k) != comparison[k]
        for k in ["bundle_id", "batch_id", "standard_version", "coder_sha256"]
    ):
        raise ValueError("Decisions refer to different inputs or coding outputs")
    verdicts = decisions["records"]
    ids = [r["work_id"] for r in verdicts]
    if len(ids) != len(set(ids)) or not set(comparison["disagreements"]) <= set(ids):
        raise ValueError("Every disagreement requires an explicit parent verdict")
    expected = load(Path(bundle) / "batches" / f"{batch_id}.json")["work_ids"]
    if not set(ids) <= set(expected):
        raise ValueError("Unexpected verdict work")
    with readonly(Path(bundle) / "evidence.sqlite") as db:
        validate_records(verdicts, ids, db)
    for r in verdicts:
        if not r.get("decision_reason", "").strip():
            raise ValueError("Parent decision requires a reason")
    merged = {r["work_id"]: r for r in load(a_path)["records"]}
    merged.update({r["work_id"]: r for r in verdicts})
    return {
        **comparison,
        "state": "reviewable_not_applied",
        "records": [merged[wid] for wid in expected],
        "parent_verdict_ids": ids,
        "remaining_additional_review": sorted(set(comparison["additional_review"]) - set(ids)),
        "note": "Unchanged agreements retain A representation; both originals remain authoritative "
        "evidence. This is not a catalog import or final release authorization.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    for arg in ["catalog", "output", "standard", "context"]:
        p.add_argument(arg, type=Path)
    p.add_argument("--batch-size", type=int, default=24)
    p = sub.add_parser("verify")
    p.add_argument("bundle", type=Path)
    for command in ["compare", "adjudicate"]:
        p = sub.add_parser(command)
        p.add_argument("bundle", type=Path)
        p.add_argument("batch_id")
        p.add_argument("a", type=Path)
        p.add_argument("b", type=Path)
        if command == "adjudicate":
            p.add_argument("decisions", type=Path)
        p.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        result = prepare(args.catalog, args.output, args.standard, args.context, args.batch_size)
    elif args.command == "verify":
        result = verify(args.bundle)
    else:
        result = (
            compare(args.bundle, args.batch_id, args.a, args.b)
            if args.command == "compare"
            else (adjudicate(args.bundle, args.batch_id, args.a, args.b, load(args.decisions)))
        )
        save_new(args.output, result)
    print(
        json.dumps(
            {k: result[k] for k in ["state", "counts", "bundle_id"] if k in result}, indent=2
        )
    )


if __name__ == "__main__":
    main()
