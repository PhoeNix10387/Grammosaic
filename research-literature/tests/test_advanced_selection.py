import json

import pytest

from research_literature.preparation.advanced_selection import publish
from research_literature.preparation.parse_assets import ParseAssets


def test_pending_selection_has_no_standard_fallback(tmp_path):
    root = tmp_path / "literature"
    target = root / "parsed/releases/new/manifest.json"
    publish(
        root,
        {"documents": [{"document_id": "pending", "tier": "standard"}]},
        {"batches": []},
        target,
    )
    assets = ParseAssets(root)
    assert assets.manifest["no_standard_fallback"] and not assets.records
    with pytest.raises(ValueError, match="pending"):
        assets.read("pending")
    first = json.loads((root / "parsed/current.json").read_text())["manifest"]
    publish(root, {"documents": [{"document_id": "other"}]}, {"batches": []}, target)
    assert (root / first).exists()  # Published manifest identities remain immutable.


def test_ready_selection_includes_only_new_advanced_and_refined_paths(tmp_path, monkeypatch):
    import hashlib

    root = (tmp_path / "literature").resolve()
    raw = root / "parsed/raw"
    refined = root / "parsed/refined"
    raw.mkdir(parents=True)
    refined.mkdir()
    content = json.dumps({"is_full_document": True, "pages": []})
    (raw / "document.json").write_text(content)
    (refined / "document.json").write_text(content)
    digest = hashlib.sha256(content.encode()).hexdigest()
    (refined / "refinement.json").write_text(
        json.dumps(
            {
                "source": str(raw),
                "source_identity": {"document_id": "ready", "tier": "advanced"},
                "source_files_sha256": {"document.json": digest},
                "output_files_sha256": {"document.json": digest},
            }
        )
    )
    run = tmp_path / "batch"
    run.mkdir()
    (run / "status.json").write_text(
        json.dumps(
            {"finished": [{"document_id": "ready", "state": "complete", "output": str(refined)}]}
        )
    )
    baseline = {
        "documents": [
            {"document_id": "ready", "tier": "standard"},
            {"document_id": "pending", "tier": "standard"},
        ]
    }
    publish(
        root, baseline, {"batches": [{"run": str(run)}]}, root / "parsed/releases/new/manifest.json"
    )
    assets = ParseAssets(root)
    assert assets.get("ready")["tier"] == "advanced"
    assert assets.read("ready") == json.loads(content)
    assert assets.verify("ready", source=False)["verified_files"] == 3
    with pytest.raises(ValueError, match="pending"):
        assets.read("pending")
