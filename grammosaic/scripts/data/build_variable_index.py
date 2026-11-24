"""Build a new immutable variable release, resuming only checksum-matching shards."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

import numpy as np
from research_literature.search.qwen import QwenEncoder
from research_literature.search.qwen_profile import snapshot_path

from grammosaic.assistant.variables.index import (
    TEXT_POLICY,
    VariableIndex,
    model_text,
    read_cards,
    sha256,
    split_entry,
)
from grammosaic.assistant.variables.retrieval_profile import VARIABLE_PROFILE as PROFILE
from grammosaic.config import ResourceConfig


def build(source, target, cache):
    from transformers import AutoTokenizer

    target.mkdir(parents=True, exist_ok=True)
    if (target / "manifest.json").exists():
        VariableIndex(target)
        print("Completed release verified")
        return
    frozen = target / "lexical.sqlite"
    if not frozen.exists():
        shutil.copyfile(source, frozen)
    if sha256(source) != sha256(frozen):
        raise ValueError("Source index changed; use a new release directory")
    cards = read_cards(frozen)
    if len({c[0] for c in cards}) != len(cards):
        raise ValueError("Duplicate card identity")
    tokenizer = AutoTokenizer.from_pretrained(
        snapshot_path(cache, PROFILE["embedding"]), local_files_only=True
    )
    rows = []
    for i, (_, entry, _) in enumerate(cards):
        rows.extend({"entry_index": i, **span} for span in split_entry(entry, tokenizer))
    plan = {
        "release": target.name,
        "profile": PROFILE,
        "text_policy": TEXT_POLICY,
        "lexical_sha256": sha256(frozen),
        "entries": len(cards),
        "chunks": len(rows),
    }
    rows_path = target / "rows.json"
    if rows_path.exists() and json.loads(rows_path.read_text()) != rows:
        raise ValueError("Frozen chunk mapping changed; use a new release directory")
    rows_path.write_text(json.dumps(rows) + "\n")
    print(json.dumps(plan), flush=True)
    plan_path = target / "plan.json"
    if plan_path.exists() and json.loads(plan_path.read_text()) != plan:
        raise ValueError("Frozen plan changed")
    plan_path.write_text(json.dumps(plan, indent=2) + "\n")
    model = QwenEncoder(cache, profile=PROFILE)
    shards = target / "shards"
    shards.mkdir(exist_ok=True)
    batch_size = PROFILE["batch_size"]
    for start in range(0, len(rows), batch_size):
        if (target / "STOP").exists():
            print("Stopped before next batch", flush=True)
            return
        path = shards / f"{start:06d}.npy"
        digest = path.with_suffix(".sha256")
        if digest.exists():
            if sha256(path) != digest.read_text().strip():
                raise ValueError("Completed shard changed")
            continue
        batch = rows[start : start + batch_size]
        # Bound padding memory without altering any document text.
        texts = [model_text(cards[r["entry_index"]][1], r) for r in batch]
        vector_cache = target / "vector-cache"
        vector_cache.mkdir(exist_ok=True)
        keys = [
            hashlib.sha256(
                json.dumps(
                    {"embedding": PROFILE["embedding"], "text": text},
                    sort_keys=True,
                    ensure_ascii=False,
                ).encode()
            ).hexdigest()
            for text in texts
        ]
        missing = dict(
            (key, text)
            for key, text in zip(keys, texts, strict=True)
            if not (vector_cache / (key + ".npy")).exists()
        )
        if missing:
            encoded = model.documents(list(missing.values()))
            for key, vector in zip(missing, encoded, strict=True):
                np.save(vector_cache / (key + ".npy"), vector, allow_pickle=False)
        vectors = np.stack(
            [np.load(vector_cache / (key + ".npy"), allow_pickle=False) for key in keys]
        )
        with path.with_suffix(".tmp").open("wb") as stream:
            np.save(stream, vectors, allow_pickle=False)
        os.replace(path.with_suffix(".tmp"), path)
        digest.write_text(sha256(path) + "\n")
        if start % 128 == 0:
            print(
                json.dumps({"completed": min(start + 8, len(rows)), "total": len(rows)}),
                flush=True,
            )
    vectors = np.concatenate(
        [np.load(shards / f"{i:06d}.npy", allow_pickle=False) for i in range(0, len(rows), batch_size)]
    )
    np.save(target / "vectors.npy", vectors, allow_pickle=False)
    if sha256(source) != plan["lexical_sha256"]:
        raise ValueError("Source index changed during build")
    manifest = {
        **plan,
        "files": {
            name: sha256(target / name)
            for name in ("lexical.sqlite", "vectors.npy", "plan.json", "rows.json")
        },
    }
    stage = target / "manifest.tmp"
    stage.write_text(json.dumps(manifest, indent=2) + "\n")
    VariableIndex(target, manifest_name="manifest.tmp")
    stage.rename(target / "manifest.json")
    print(json.dumps({"release": target.name, "entries": len(cards), "verified": True}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--source", type=Path, required=True, help="Structured discovery lexical SQLite"
    )
    parser.add_argument("--cache", type=Path, default=ResourceConfig().models_root)
    args = parser.parse_args()
    build(args.source, args.target, args.cache)
