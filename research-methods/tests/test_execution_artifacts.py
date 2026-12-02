"""A selective reader authenticates its original files without hashing an unused fit."""

import pytest

from research_methods import execution


def test_selective_read_preserves_identity_and_checks_file_membership(tmp_path):
    directory = execution.new_directory(tmp_path / "result")
    scores = directory / "scores.csv"
    fit = directory / "fit.rds"
    scores.write_text("score\n1\n")
    fit.write_bytes(b"fit")
    manifest = execution.seal(directory, "v1")
    args = directory, "v1", manifest["id"]

    fit.write_bytes(b"changed")
    assert execution.verify_consumed_files(*args, {scores.name}) == manifest
    with pytest.raises(ValueError, match="bytes changed"):
        execution.verify(*args)
    with pytest.raises(ValueError, match="identity changed"):
        execution.verify_consumed_files(directory, "v1", "different", {scores.name})
    with pytest.raises(ValueError, match="missing required files"):
        execution.verify_consumed_files(*args, {"unknown"})

    scores.write_text("score\n2\n")
    with pytest.raises(ValueError, match="bytes changed"):
        execution.verify_consumed_files(*args, {scores.name})
    scores.write_text("score\n1\n")
    fit.unlink()
    with pytest.raises(ValueError, match="file missing"):
        execution.verify_consumed_files(*args, {scores.name})
