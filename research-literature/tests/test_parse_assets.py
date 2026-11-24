import json

import pytest

from research_literature.commands.finalize_parsing import publish
from research_literature.preparation.parse_assets import ParseAssets, sha256


def selection(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    pdf = root / "source.pdf"
    pdf.write_bytes(b"source")
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "input.json").write_text(
        json.dumps(
            {
                "document_id": "doc",
                "work_id": "work",
                "sha256": sha256(pdf),
                "pdf": str(pdf),
                "tier": "standard",
                "pages": 1,
            }
        )
    )
    (raw / "document.json").write_text('{"pages":[{"page_idx":0}]}')
    (raw / "model_output.json").write_text("debug")
    picked = tmp_path / "selection.json"
    picked.write_text(
        json.dumps(
            {
                "documents": [
                    {"document_id": "doc", "raw": str(raw), "postprocessing": "not_requested"}
                ]
            }
        )
    )
    return root, raw, picked


def test_published_asset_survives_original_path_removal_and_detects_tampering(tmp_path):
    root, raw, picked = selection(tmp_path)
    publish(root, picked, "mineru-test")
    assert (root / "parsed/releases/mineru-test/manifest.json").exists()
    raw.rename(tmp_path / "archived")
    assets = ParseAssets(root)
    assert assets.read("doc")["pages"][0]["page_idx"] == 0
    assert assets.verify("doc")["source_checked"]
    assert not list((root / "parsed").rglob("model_output.json"))
    content = root / assets.get("doc")["versions"]["raw"] / "document.json"
    content.write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        assets.read("doc")


def test_incomplete_pages_are_not_published(tmp_path):
    root, raw, picked = selection(tmp_path)
    (raw / "document.json").write_text('{"pages":[]}')
    with pytest.raises(ValueError, match="page coverage"):
        publish(root, picked, "mineru-test")
    assert not (root / "parsed/current.json").exists()


def test_unsafe_release_rejected(tmp_path):
    root, raw, picked = selection(tmp_path)
    with pytest.raises(ValueError):
        publish(root, picked, "../escape")
