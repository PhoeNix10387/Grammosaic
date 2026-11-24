"""Cached proofs save byte reads without approving changed inputs or new checksums."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from grammosaic.data.sources import frozen, verification_cache
from grammosaic.data.sources.frozen import FrozenFiles, digest, identity
from grammosaic.data.sources.verification_cache import FileVerificationCache


@pytest.fixture
def files(tmp_path):
    paths = [tmp_path / f"source-{i}" for i in range(2)]
    for i, path in enumerate(paths):
        path.write_text(f"retained source {i}")
    return {path: digest(path) for path in paths}, tmp_path / "runtime" / "proofs.json"


def test_reopen_reuses_verified_bytes_but_audit_reads_them(files, monkeypatch):
    checksums, path = files
    first = FrozenFiles(checksums, verification_cache=path)
    assert (first.byte_verified_files, first.reused_files) == (2, 0)
    original = frozen.digest
    reads = []

    def track(source):
        reads.append(source)
        return original(source)

    monkeypatch.setattr(frozen, "digest", track)
    again = FrozenFiles(checksums, verification_cache=FileVerificationCache(path))
    assert (again.byte_verified_files, again.reused_files) == (0, 2)
    assert reads == []
    audited = FrozenFiles(checksums, verification_cache=path, audit=True)
    assert (audited.byte_verified_files, audited.reused_files) == (2, 0)
    assert reads == list(checksums)


def test_new_expected_checksum_is_not_blessed_by_old_proof(files):
    checksums, path = files
    FrozenFiles(checksums, verification_cache=path)
    changed_expected = {**checksums, next(iter(checksums)): "0" * 64}
    with pytest.raises(ValueError, match="checksum mismatch"):
        FrozenFiles(changed_expected, verification_cache=path)


@pytest.mark.parametrize("change", ["overwrite", "replace", "delete"])
def test_changed_file_revokes_live_handle_and_cannot_reuse_proof(files, change):
    checksums, path = files
    reader = FrozenFiles(checksums, verification_cache=path)
    source = next(iter(checksums))
    before = source.stat()
    if change == "overwrite":
        source.write_bytes(b"X" * before.st_size)
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    elif change == "replace":
        replacement = source.with_suffix(".replacement")
        replacement.write_bytes(b"X" * before.st_size)
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(source)
    else:
        source.unlink()
    with pytest.raises(ValueError, match="revoked"):
        reader.check()
    with pytest.raises((ValueError, OSError)):
        FrozenFiles(checksums, verification_cache=path)


@pytest.mark.parametrize("damage", ["truncated", "checksum", "boot", "entry"])
def test_unusable_cache_falls_back_to_byte_verification(files, damage):
    checksums, path = files
    FrozenFiles(checksums, verification_cache=path)
    saved = json.loads(path.read_bytes())
    if damage == "truncated":
        path.write_text("{")
    else:
        if damage == "checksum":
            saved["id"] = "0" * 64
        elif damage == "boot":
            saved["boot_id"] = "previous-boot"
        else:
            for value in saved["entries"].values():
                value["signature"] = [False] * 5
        if damage != "checksum":
            saved["id"] = identity({k: v for k, v in saved.items() if k != "id"})
        path.write_text(json.dumps(saved))
    reader = FrozenFiles(checksums, verification_cache=path)
    assert (reader.byte_verified_files, reader.reused_files) == (2, 0)


def test_missing_host_boot_identity_disables_persistent_reuse(files, monkeypatch):
    checksums, path = files
    monkeypatch.setattr(verification_cache, "_boot_id", lambda: None)
    cache = FileVerificationCache(path)
    for _ in range(2):
        reader = FrozenFiles(checksums, verification_cache=cache)
        assert (reader.byte_verified_files, reader.reused_files) == (2, 0)
    assert not path.exists()


def test_cache_write_failure_does_not_block_valid_sources(files):
    checksums, path = files
    path.parent.parent.joinpath("blocked").write_text("file, not directory")
    unusable = path.parent.parent / "blocked" / "proofs.json"
    reader = FrozenFiles(checksums, verification_cache=unusable)
    reader.check()
    assert reader.byte_verified_files == 2
    assert not unusable.exists()


def test_change_during_later_file_verification_is_caught_before_persisting(files, monkeypatch):
    checksums, path = files
    first, second = checksums
    original = frozen.digest

    def changing(source):
        result = original(source)
        if source == second:
            first.write_text("changed while checking later dependencies")
        return result

    monkeypatch.setattr(frozen, "digest", changing)
    with pytest.raises(ValueError, match="revoked"):
        FrozenFiles(checksums, verification_cache=path)
    assert not path.exists()


def test_concurrent_readers_can_share_disposable_cache(files):
    checksums, path = files
    cache = FileVerificationCache(path)
    with ThreadPoolExecutor(max_workers=3) as pool:
        readers = list(
            pool.map(lambda _: FrozenFiles(checksums, verification_cache=cache), range(6))
        )
    for reader in readers:
        reader.check()
    reopened = FrozenFiles(checksums, verification_cache=path)
    assert (reopened.byte_verified_files, reopened.reused_files) == (0, 2)
