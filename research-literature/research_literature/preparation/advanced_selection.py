"""Publish available advanced+reviewed assets without falling back to retired parses."""

import copy
import hashlib
import json
from pathlib import Path


def publish(root, baseline, state, target):
    records = {r["document_id"]: r for r in baseline["documents"]}
    ready = []
    for batch in state["batches"]:
        status = Path(batch["run"]) / "status.json"
        if not status.exists():
            continue
        for outcome in json.loads(status.read_text()).get("finished", []):
            if outcome["state"] != "complete":
                continue
            refined = Path(outcome["output"]).resolve()
            report = json.loads((refined / "refinement.json").read_text())
            identity = outcome["document_id"]
            info = report["source_identity"]
            if info["tier"] != "advanced" or info["document_id"] != identity:
                raise ValueError("Cannot select non-advanced source")
            raw = Path(report["source"])
            doc = copy.deepcopy(records[identity])
            doc.update(
                tier="advanced",
                preferred="refined",
                postprocessing=report.get("prompt_version", "heading-review-1"),
                versions={
                    "raw": str(raw.relative_to(root)),
                    "refined": str(refined.relative_to(root)),
                },
                files={},
            )
            for directory in [raw, refined]:
                for file in directory.rglob("*"):
                    if file.is_file():
                        key = str(file.relative_to(root))
                        known = (
                            report["source_files_sha256"]
                            if directory == raw
                            else report["output_files_sha256"]
                        )
                        digest = known.get(str(file.relative_to(directory)))
                        doc["files"][key] = {
                            "bytes": file.stat().st_size,
                            "sha256": digest or hashlib.sha256(file.read_bytes()).hexdigest(),
                        }
            doc["asset_id"] = hashlib.sha256(
                json.dumps(doc["files"], sort_keys=True).encode()
            ).hexdigest()
            ready.append(doc)
    if len({r["document_id"] for r in ready}) != len(ready):
        raise ValueError("Duplicate selected document")
    pending = sorted(set(records) - {r["document_id"] for r in ready})
    manifest = {
        "schema_version": 1,
        "status": "building" if pending else "complete",
        "policy": "advanced+heading-review-1",
        "expected_documents": len(records),
        "documents": ready,
        "pending_document_ids": pending,
        "no_standard_fallback": True,
        "heading_annotations": (
            "Native types preserved; read heading-review.json for rejected candidates."
        ),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(manifest, indent=2).encode()
    target = target.with_name("manifest-" + hashlib.sha256(data).hexdigest()[:16] + ".json")
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
    pointer = root / "parsed/current.json"
    tmp = pointer.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {"manifest": str(target.relative_to(root)), "sha256": hashlib.sha256(data).hexdigest()},
            indent=2,
        )
    )
    tmp.replace(pointer)
    return len(ready), len(pending)
