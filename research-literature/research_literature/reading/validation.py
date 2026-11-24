"""Bounded, process-local reuse of successful immutable-asset checks."""

from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from threading import RLock

from research_literature.reading.identity import sha256

_MAX_VALIDATIONS = 256
_validated: OrderedDict[tuple, None] = OrderedDict()
_lock = RLock()


def file_signature(path: Path) -> tuple:
    """Identify a file revision without retaining its contents."""
    path = Path(path).resolve()
    stat = path.stat()
    return (str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def catalog_signature(path: Path) -> tuple:
    """Include committed WAL changes even while the main database is unchanged.

    SQLite's shared-memory sidecar changes during reads and is deliberately absent.
    """
    path = Path(path).resolve()
    main = file_signature(path)
    try:
        wal = file_signature(Path(str(path) + "-wal"))
    except FileNotFoundError:
        wal = None
    if wal is not None and wal[3] == 0:
        wal = None
    return main, wal


def _validate(path, expected, compute_digest, signature, kind, force=False):
    path = Path(path).resolve()
    # Serialize checks as well as insertion so simultaneous readers do not all hash
    # the same large asset. Only small validation facts survive the critical section.
    with _lock:
        before = signature(path)
        key = (kind, before, expected)
        if force:
            _validated.pop(key, None)
        if force or key not in _validated:
            actual = compute_digest(path)
            after = signature(path)
            if before != after:
                raise ValueError(f"Literature asset changed during validation: {path}")
            if actual != expected:
                raise ValueError(f"Literature asset checksum changed: {path}")
            _validated[key] = None
            while len(_validated) > _MAX_VALIDATIONS:
                _validated.popitem(last=False)
        else:
            if signature(path) != before:
                raise ValueError(f"Literature asset changed during validation: {path}")
            _validated.move_to_end(key)
        return before


def validate_file(
    path: Path, expected_sha256: str, compute_digest: Callable[[Path], str] = sha256
) -> tuple:
    """Verify file bytes once per stable revision and expected checksum."""
    return _validate(path, expected_sha256, compute_digest, file_signature, "file")


def validate_catalog(
    path: Path, expected_sha256: str, compute_digest: Callable[[Path], str], *, force=False
) -> tuple:
    """Verify logical SQLite contents, including WAL, using the supplied full audit.

    The callback keeps this helper independent of catalogue schema/audit code.
    Explicit maintenance audits should call their full digest directly.
    """
    return _validate(path, expected_sha256, compute_digest, catalog_signature, "catalog", force)
