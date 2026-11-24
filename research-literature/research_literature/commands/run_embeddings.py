"""Encode a frozen literature plan into resumable, source-bound document shards."""

import argparse
import hashlib
import json
import os
import sqlite3
from pathlib import Path

import numpy as np

from research_literature.reading.identity import check_block, sha256, text_hash
from research_literature.search.profile import PROFILE


def read_plan(directory):
    raw = (directory / "plan.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != (directory / "plan.sha256").read_text().strip():
        raise ValueError("Frozen plan checksum changed")
    plan = json.loads(raw)
    if plan["status"] != "prepared_not_started" or plan["profile"] != PROFILE:
        raise ValueError("Plan is blocked or uses a different retrieval profile")
    if sha256(directory / "rows.sqlite") != plan["rows_sha256"]:
        raise ValueError("Frozen row mapping changed")
    chunks = Path(plan["chunk_root"])
    if sha256(chunks / "manifest.json") != plan["chunk_manifest_sha256"]:
        raise ValueError("Frozen chunk manifest changed")
    for role, model in plan["models"].items():
        snapshot = Path(model["snapshot"])
        for item in model["files"]:
            file = snapshot / item["name"]
            if (
                not file.is_file()
                or file.stat().st_size != item["bytes"]
                or sha256(file) != item["sha256"]
            ):
                raise ValueError(f"Pinned {role} model file changed: {item['name']}")
    return plan


def expected_rows(plan_dir, rec):
    with sqlite3.connect(
        (plan_dir / "rows.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    ) as db:
        return list(
            db.execute(
                "SELECT ordinal,chunk_id,text_sha256,tokens FROM rows "
                "WHERE ordinal>=? AND ordinal<? ORDER BY ordinal",
                (rec["row_start"], rec["row_start"] + rec["row_count"]),
            )
        )


def output_paths(out, rec):
    folder = out / "documents" / rec["file_sha256"]
    return folder, folder / "vectors.npy", folder / "rows.jsonl", folder / "record.json"


def verify_shard(out, rec, rows, plan_hash):
    folder, vectors_path, rows_path, record_path = output_paths(out, rec)
    if not record_path.is_file():
        return False
    record = json.loads(record_path.read_text())
    if (
        record.get("plan_sha256") != plan_hash
        or record.get("document_id") != rec["document_id"]
        or record.get("source_sha256") != rec["sqlite_sha256"]
        or record.get("rows") != len(rows)
    ):
        raise ValueError(f"Completed shard identity differs: {folder}")
    if (
        sha256(vectors_path) != record["vectors_sha256"]
        or sha256(rows_path) != record["rows_sha256"]
    ):
        raise ValueError(f"Completed shard checksum differs: {folder}")
    saved = [json.loads(line) for line in rows_path.read_text().splitlines()]
    if saved != [{"ordinal": a, "chunk_id": b, "text_sha256": c} for a, b, c, _ in rows]:
        raise ValueError(f"Completed shard row mapping differs: {folder}")
    vectors = np.load(vectors_path, mmap_mode="r", allow_pickle=False)
    if (
        vectors.shape != (len(rows), PROFILE["embedding"]["dimension"])
        or vectors.dtype != np.float32
    ):
        raise ValueError(f"Completed shard vector shape/dtype differs: {folder}")
    if not np.isfinite(vectors).all() or (
        len(rows) and not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=2e-4)
    ):
        raise ValueError(f"Completed shard has non-finite or non-unit vectors: {folder}")
    return True


def source_texts(plan, rec, rows):
    chunks = Path(plan["chunk_root"])
    path = chunks / rec["relative_path"]
    if sha256(path) != rec["sqlite_sha256"]:
        raise ValueError(f"Source shard changed: {rec['document_id']}")
    texts = []
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for (payload,) in db.execute("SELECT payload FROM chunks ORDER BY id"):
            block = json.loads(payload)
            value = check_block(block, rec["document_id"])
            if value is not None:
                texts.append((block["id"], value))
    if len(texts) != len(rows) or any(
        ident != row[1] or text_hash(value) != row[2]
        for (ident, value), row in zip(texts, rows, strict=True)
    ):
        raise ValueError(f"Frozen row text changed: {rec['document_id']}")
    return [value for _, value in texts]


def batch_size(tokens):
    longest = max(tokens)
    return 8 if longest <= 800 else (4 if longest <= 1600 else (2 if longest <= 3200 else 1))


def encode_document(model, tokenizer, texts, rows):
    import torch

    vectors = np.empty((len(texts), PROFILE["embedding"]["dimension"]), dtype=np.float32)
    pos = 0
    while pos < len(texts):
        count = batch_size([row[3] for row in rows[pos : pos + 8]])
        end = min(len(texts), pos + count)
        batch = tokenizer(texts[pos:end], padding=True, return_tensors="pt", truncation=False).to(
            "cuda"
        )
        if batch.input_ids.shape[1] > PROFILE["max_tokens"]:
            raise ValueError("Input exceeds the pinned model limit")
        with torch.inference_mode():
            hidden = model(**batch).last_hidden_state[:, -1, :].float()
            normalized = torch.nn.functional.normalize(hidden, dim=1)
        vectors[pos:end] = normalized.cpu().numpy()
        pos = end
    if not np.isfinite(vectors).all() or (
        len(texts) and not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=2e-4)
    ):
        raise ValueError("Invalid embedding vectors")
    return vectors


def worker(plan_dir, out, lane):
    import torch
    from transformers import AutoModel, AutoTokenizer

    plan = read_plan(plan_dir)
    assignments = json.loads((out / "assignments.json").read_text())
    plan_hash = hashlib.sha256((plan_dir / "plan.json").read_bytes()).hexdigest()
    if assignments["plan_sha256"] != plan_hash:
        raise ValueError("Lane assignments belong to another plan")
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Worker requires exactly one visible CUDA device")
    torch.set_num_threads(min(8, len(os.sched_getaffinity(0))))
    snapshot = plan["models"]["embedding"]["snapshot"]
    tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True, padding_side="left")
    model = (
        AutoModel.from_pretrained(
            snapshot, local_files_only=True, dtype=torch.bfloat16, attn_implementation="sdpa"
        )
        .to("cuda")
        .eval()
    )
    print(
        json.dumps({"lane": lane, "event": "model_loaded", "gpu": torch.cuda.get_device_name(0)}),
        flush=True,
    )
    by_id = {r["document_id"]: r for r in plan["documents"]}
    completed = 0
    for identity in assignments["lanes"][str(lane)]:
        if (out / "STOP").exists():
            print(
                json.dumps({"lane": lane, "event": "stopped", "completed": completed}), flush=True
            )
            return
        rec = by_id[identity]
        rows = expected_rows(plan_dir, rec)
        if len(rows) != rec["row_count"]:
            raise ValueError("Frozen rows have a gap")
        if verify_shard(out, rec, rows, plan_hash):
            completed += 1
            continue
        texts = source_texts(plan, rec, rows)
        if any(
            len(tokenizer.encode(text, add_special_tokens=True, truncation=False)) != row[3]
            for text, row in zip(texts, rows, strict=True)
        ):
            raise ValueError(f"Tokenizer count changed: {identity}")
        vectors = encode_document(model, tokenizer, texts, rows)
        folder, vectors_path, rows_path, record_path = output_paths(out, rec)
        folder.mkdir(parents=True, exist_ok=True)
        temp_vectors = folder / "vectors.npy.tmp"
        with temp_vectors.open("wb") as stream:
            np.save(stream, vectors)
        temp_rows = folder / "rows.jsonl.tmp"
        temp_rows.write_text(
            "".join(
                json.dumps({"ordinal": a, "chunk_id": b, "text_sha256": c}) + "\n"
                for a, b, c, _ in rows
            )
        )
        temp_vectors.replace(vectors_path)
        temp_rows.replace(rows_path)
        record = {
            "document_id": identity,
            "file_sha256": rec["file_sha256"],
            "source_sha256": rec["sqlite_sha256"],
            "plan_sha256": plan_hash,
            "model": PROFILE["embedding"],
            "rows": len(rows),
            "vectors_sha256": sha256(vectors_path),
            "rows_sha256": sha256(rows_path),
        }
        temp_record = folder / "record.json.tmp"
        temp_record.write_text(json.dumps(record, indent=2) + "\n")
        temp_record.replace(record_path)
        completed += 1
        print(
            json.dumps(
                {
                    "lane": lane,
                    "event": "document_complete",
                    "completed": completed,
                    "document_id": identity,
                    "rows": len(rows),
                }
            ),
            flush=True,
        )


def prepare_run(plan_dir, out):
    if out.exists():
        raise FileExistsError(out)
    plan = read_plan(plan_dir)
    with sqlite3.connect(
        (plan_dir / "rows.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    ) as db:
        weights = {
            r[0]: r[1]
            for r in db.execute("SELECT document_id,sum(tokens) FROM rows GROUP BY document_id")
        }
    lanes = {"0": [], "1": []}
    totals = [0, 0]
    for rec in sorted(plan["documents"], key=lambda r: -weights.get(r["document_id"], 0)):
        lane = 0 if totals[0] <= totals[1] else 1
        lanes[str(lane)].append(rec["document_id"])
        totals[lane] += weights.get(rec["document_id"], 0)
    out.mkdir(parents=True)
    (out / "documents").mkdir()
    payload = {
        "plan_sha256": sha256(plan_dir / "plan.json"),
        "lanes": lanes,
        "tokens_per_lane": totals,
        "gpu_indices": [0, 3],
        "status": "prepared",
    }
    (out / "assignments.json").write_text(json.dumps(payload, indent=2) + "\n")
    print(
        json.dumps(
            {
                "documents_per_lane": [len(lanes["0"]), len(lanes["1"])],
                "tokens_per_lane": totals,
                "output": str(out),
            },
            indent=2,
        )
    )


def verify_all(plan_dir, out):
    plan = read_plan(plan_dir)
    plan_hash = sha256(plan_dir / "plan.json")
    verified = []
    for rec in plan["documents"]:
        if sha256(Path(plan["chunk_root"]) / rec["relative_path"]) != rec["sqlite_sha256"]:
            raise ValueError(f"Frozen source shard changed: {rec['document_id']}")
        rows = expected_rows(plan_dir, rec)
        if not verify_shard(out, rec, rows, plan_hash):
            raise ValueError(f"Incomplete document: {rec['document_id']}")
        verified.append(
            {
                "document_id": rec["document_id"],
                "file_sha256": rec["file_sha256"],
                "row_start": rec["row_start"],
                "row_count": rec["row_count"],
                "record_sha256": sha256(output_paths(out, rec)[3]),
            }
        )
    if sum(r["row_count"] for r in verified) != plan["statistics"]["prose_blocks"]:
        raise ValueError("Incomplete corpus coverage")
    manifest = {
        "status": "complete_not_selected",
        "profile": PROFILE["id"],
        "plan_sha256": plan_hash,
        "documents": verified,
    }
    temp = out / "manifest.json.tmp"
    temp.write_text(json.dumps(manifest, indent=2) + "\n")
    temp.replace(out / "manifest.json")
    print(
        json.dumps(
            {
                "status": manifest["status"],
                "documents": len(verified),
                "vectors": sum(r["row_count"] for r in verified),
            }
        )
    )


def verify_sample(plan_dir, out):
    """Independently re-encode a small, fixed sample after all shards are complete."""
    import torch
    from transformers import AutoModel, AutoTokenizer

    if not (out / "manifest.json").is_file():
        raise ValueError("Complete manifest required before sample re-encoding")
    plan = read_plan(plan_dir)
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Sample check requires exactly one visible CUDA device")
    torch.set_num_threads(min(8, len(os.sched_getaffinity(0))))
    snapshot = plan["models"]["embedding"]["snapshot"]
    tokenizer = AutoTokenizer.from_pretrained(snapshot, local_files_only=True, padding_side="left")
    model = (
        AutoModel.from_pretrained(
            snapshot, local_files_only=True, dtype=torch.bfloat16, attn_implementation="sdpa"
        )
        .to("cuda")
        .eval()
    )
    chunks = json.loads((Path(plan["chunk_root"]) / "manifest.json").read_text())
    preferred = {r["document_id"]: r["preferred"] for r in chunks["documents"]}
    eligible = [r for r in plan["documents"] if r["row_count"]]
    chosen = [
        next(r for r in eligible if preferred[r["document_id"]] == "refined"),
        next(r for r in eligible if preferred[r["document_id"]] == "raw"),
        eligible[len(eligible) // 2],
    ]
    results = []
    for rec in chosen:
        rows = expected_rows(plan_dir, rec)
        position = len(rows) // 2
        text = source_texts(plan, rec, rows)[position]
        current = encode_document(model, tokenizer, [text], [rows[position]])[0]
        stored = np.load(output_paths(out, rec)[1], mmap_mode="r", allow_pickle=False)[position]
        cosine = float(np.dot(current, stored))
        if cosine < 0.999:
            raise ValueError(f"Independent re-encoding differs: {rec['document_id']} {cosine}")
        results.append(
            {
                "document_id": rec["document_id"],
                "preferred": preferred[rec["document_id"]],
                "ordinal": rows[position][0],
                "cosine": cosine,
            }
        )
    report = {"profile": PROFILE["id"], "samples": results}
    temporary = out / "sample-verification.json.tmp"
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(out / "sample-verification.json")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "worker", "verify", "sample"):
        child = sub.add_parser(command)
        child.add_argument("plan", type=Path)
        child.add_argument("output", type=Path)
        if command == "worker":
            child.add_argument("--lane", type=int, choices=(0, 1), required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare_run(args.plan, args.output)
    elif args.command == "worker":
        worker(args.plan, args.output, args.lane)
    elif args.command == "sample":
        verify_sample(args.plan, args.output)
    else:
        verify_all(args.plan, args.output)
