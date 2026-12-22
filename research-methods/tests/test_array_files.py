import json

import numpy as np
import pytest

from research_methods.array_files import load_arrays, save_arrays


def test_partition_keeps_chain_order_draws_members_and_original_precision(tmp_path):
    rng = np.random.default_rng(812)
    values = {
        "coefficients": rng.normal(size=(4, 71, 7)).astype(">f8"),
        "distance": rng.uniform(size=(40, 46)).T,
        "keys": np.array(["甲", "乙", "á", "ǃXóõ"]),
        "scalar": np.array(42),
        "empty": np.empty((2, 0, 4)),
        "diverging": rng.uniform(size=(4, 71)) < 0.01,
        "labels": np.array(["T", "V"], dtype="S5"),
    }
    index = save_arrays(tmp_path / "results", values, max_bytes=4096)
    assert index.name == "results.arrays.json"
    parts = sorted(tmp_path.glob("*.npz"))
    assert len(parts) >= 4
    assert all(0 < file.stat().st_size <= 4096 for file in tmp_path.iterdir())
    with np.load(parts[0], allow_pickle=False) as first:
        assert 0 < first["0"].size < values["coefficients"].size
    restored = load_arrays(index)
    assert list(restored) == list(values)
    for key, original in values.items():
        np.testing.assert_array_equal(restored[key], original, strict=True)


def test_process_file_limit_applies_even_when_a_larger_target_was_requested(tmp_path, monkeypatch):
    resource = pytest.importorskip("resource")
    monkeypatch.setattr(resource, "getrlimit", lambda _: (8192, 8192))
    values = np.arange(10000)
    index = save_arrays(tmp_path / "sample", {"x": values}, max_bytes=1048576)
    assert max(p.stat().st_size for p in tmp_path.iterdir()) <= 8192
    np.testing.assert_array_equal(load_arrays(index)["x"], values)


def test_loader_rejects_incomplete_or_reordered_parts(tmp_path):
    index = save_arrays(tmp_path / "a", {"x": np.arange(1000)}, max_bytes=4096)
    part = tmp_path / "a.0001.npz"
    meta = json.loads(index.read_text())
    index.write_text(json.dumps({**meta, "parts": meta["parts"][::-1]}))
    with pytest.raises(ValueError, match="order"):
        load_arrays(index)
    index.write_text(json.dumps({**meta, "parts": meta["parts"][:-1]}))
    with pytest.raises(ValueError, match="inconsistent"):
        load_arrays(index)
    index.write_text(json.dumps(meta))
    raw = part.read_bytes()
    part.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError, match="differs"):
        load_arrays(index)
    part.unlink()
    with pytest.raises(FileNotFoundError):
        load_arrays(index)


def test_no_overwrite_and_failed_save_cleans_its_own_parts(tmp_path):
    existing = tmp_path / "f.0002.npz"
    existing.write_bytes(b"unrelated")
    with pytest.raises(FileExistsError):
        save_arrays(tmp_path / "f", {"x": np.arange(1000)}, max_bytes=4096)
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_bytes() == b"unrelated"
    with pytest.raises(ValueError, match="ordinary"):
        save_arrays(tmp_path / "g", {"n": np.arange(1000), "o": [None]}, max_bytes=4096)
    assert list(tmp_path.iterdir()) == [existing]
