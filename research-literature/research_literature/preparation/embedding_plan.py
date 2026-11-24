"""Read-only source audit and atomic preparation. No model forward pass or index writes."""

import json
import os
import sqlite3
import tempfile
from pathlib import Path

from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.search.profile import PROFILE
from research_literature.search.qwen_profile import snapshot_path


def prepare(library, chunks, cache, output):
    from transformers import AutoTokenizer

    if output.exists():
        raise FileExistsError(output)
    manifest_path = chunks / "manifest.json"
    manifest_hash = sha256(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    if not manifest.get("documents"):
        raise ValueError("Empty chunk release")
    if manifest["status"] != "complete_not_selected" or manifest["policy"] != "prose-only-v4":
        raise ValueError("Require the completed prose-only release")
    with sqlite3.connect(
        (library / "catalog.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    ) as db:
        eligibility = {
            r["document_id"]: r
            for (payload,) in db.execute("SELECT payload FROM document_parsing_plans")
            if (r := json.loads(payload))
        }
    selected = {
        key
        for key, r in eligibility.items()
        if r["selection_status"] == "active"
        and r["eligibility"] == "eligible"
        and r["search_allowed"]
    }
    if selected != {r["document_id"] for r in manifest["documents"]}:
        raise ValueError("Current eligible document set differs from chunk release")
    models = {}
    for role in ["embedding", "reranker"]:
        snap = snapshot_path(cache, PROFILE[role])
        files = sorted(p for p in snap.iterdir() if p.is_file())
        if not any(p.suffix == ".safetensors" for p in files):
            raise ValueError("Missing local model weights")
        models[role] = {
            "snapshot": str(snap.resolve()),
            "files": [
                {"name": p.name, "bytes": p.stat().st_size, "sha256": sha256(p)} for p in files
            ],
        }
    tokenizer = AutoTokenizer.from_pretrained(
        models["embedding"]["snapshot"], local_files_only=True
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    # Incomplete staging is never a runnable plan; final directory appears only on successful audit.
    staging = Path(tempfile.mkdtemp(prefix=output.name + ".preparing-", dir=output.parent))
    counts = []
    documents = []
    oversized = []
    total = context = 0
    db_path = staging / "rows.sqlite"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "CREATE TABLE rows (ordinal INTEGER PRIMARY KEY, chunk_id TEXT UNIQUE NOT NULL, "
            "document_id TEXT NOT NULL, text_sha256 TEXT NOT NULL, tokens INTEGER NOT NULL)"
        )
        for num, rec in enumerate(manifest["documents"]):
            path = (chunks / rec["relative_path"]).resolve()
            if not path.is_relative_to(chunks.resolve()) or sha256(path) != rec["sqlite_sha256"]:
                raise ValueError("Chunk shard escaped release or changed")
            if eligibility[rec["document_id"]]["file_sha256"] != rec["file_sha256"]:
                raise ValueError("Catalogue PDF identity differs")
            start = total
            local_context = 0
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as source:
                for (payload,) in source.execute("SELECT payload FROM chunks ORDER BY id"):
                    block = json.loads(payload)
                    text = check_block(block, rec["document_id"])
                    if text is None:
                        context += 1
                        local_context += 1
                        continue
                    n = len(tokenizer.encode(text, add_special_tokens=True, truncation=False))
                    if n > PROFILE["max_tokens"]:
                        oversized.append({"chunk_id": block["id"], "tokens": n})
                    db.execute(
                        "INSERT INTO rows VALUES (?,?,?,?,?)",
                        (total, block["id"], rec["document_id"], text_hash(text), n),
                    )
                    total += 1
                    counts.append(n)
            if (
                total - start != rec["counts"]["prose_blocks"]
                or local_context != rec["counts"]["context_blocks"]
            ):
                raise ValueError("Manifest counts differ from actual rows")
            documents.append(
                {
                    k: rec[k]
                    for k in [
                        "document_id",
                        "relative_path",
                        "sqlite_sha256",
                        "file_sha256",
                        "parse_sha256",
                    ]
                }
                | {"row_start": start, "row_count": total - start}
            )
            if (num + 1) % 100 == 0:
                print(f"Audited {num + 1} documents / {total} prose blocks", flush=True)
        db.commit()
    if sha256(manifest_path) != manifest_hash:
        raise ValueError("Manifest changed during preparation")
    counts.sort()
    plan = {
        "schema_version": 1,
        "status": "blocked_overlength" if oversized else "prepared_not_started",
        "profile": PROFILE,
        "models": models,
        "chunk_root": str(chunks.resolve()),
        "chunk_manifest_sha256": manifest_hash,
        "rows_sha256": sha256(db_path),
        "documents": documents,
        "oversized": oversized,
        "statistics": {
            "documents": len(documents),
            "prose_blocks": total,
            "context_excluded": context,
            "tokens": sum(counts),
            "token_max": max(counts, default=0),
            "token_quantiles": {
                str(q): counts[min(int(q * (len(counts) - 1)), len(counts) - 1)]
                for q in [0.5, 0.9, 0.95, 0.99]
            }
            if counts
            else {},
            "vector_bytes_float32": total * PROFILE["embedding"]["dimension"] * 4,
        },
        "execution": {
            "gpu_workers": 2,
            "cpu_threads_per_worker": 8,
            "batch_size": 8,
            "gpu_indices": "recheck_idle_devices_at_launch",
            "output_layout": "library/embeddings/releases/DATE/documents/PDF_SHA256",
            "publication": "no automatic search pointer or index activation",
        },
    }
    raw = json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    (staging / "plan.json").write_text(raw)
    (staging / "plan.sha256").write_text(text_hash(raw) + "\n")
    os.rename(staging, output)
    return plan
