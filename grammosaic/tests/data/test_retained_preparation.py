"""Historical preparations retain their own bytes and scientific identity."""

import json

import pytest

from grammosaic.data.samples.frozen_review import RetainedPreparationReader
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.frozen import FrozenAssetChangedError, digest, identity


def artifact(tmp_path, version):
    rows = [{"language_id": "old-language", "y": "old-code"}]
    payload = {"version": version, "columns": ["language_id", "y"], "rows": rows}
    if version == "analysis-wide-preparation-v1":
        payload = {
            "version": version,
            "columns": [{"name": name, "datatype": "string"} for name in rows[0]],
            "catalog_context_id": "old-context",
        }
        preparation_id = key(version, payload, rows)
    else:
        preparation_id = identity(payload)
    payload["id"] = preparation_id
    (tmp_path / "preparation.json").write_text(json.dumps(payload))
    (tmp_path / "wide.csv").write_text("language_id,y\nold-language,old-code\n")
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "version": version,
                "id": preparation_id,
                "files": {
                    name: digest(tmp_path / name) for name in ("preparation.json", "wide.csv")
                },
            }
        )
    )
    return preparation_id


@pytest.mark.parametrize(
    "version", ["analysis-wide-preparation-v1", "union-variable-preparation-v5"]
)
def test_retained_read_does_not_invent_current_adoptions(tmp_path, version):
    preparation_id = artifact(tmp_path, version)
    original = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    reader = RetainedPreparationReader.open(tmp_path, expected_preparation_id=preparation_id)
    assert reader.page()["rows"] == [{"language_id": "old-language", "y": "old-code"}]
    assert reader.schema()["adoption_snapshots_available"] is False
    assert reader.read_location("/id") == preparation_id
    assert "old-code" in reader.export_csv()
    assert not hasattr(reader, "binding")
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == original
    (tmp_path / "wide.csv").write_text("changed")
    with pytest.raises(FrozenAssetChangedError):
        reader.page()


def test_retained_reader_rejects_content_identity_even_with_updated_manifest(tmp_path):
    preparation_id = artifact(tmp_path, "analysis-wide-preparation-v1")
    header = tmp_path / "preparation.json"
    payload = json.loads(header.read_text())
    payload["catalog_context_id"] = "replacement-context"
    header.write_text(json.dumps(payload))
    manifest = tmp_path / "manifest.json"
    saved = json.loads(manifest.read_text())
    saved["files"][header.name] = digest(header)
    manifest.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="content identity differs"):
        RetainedPreparationReader.open(tmp_path, expected_preparation_id=preparation_id)
