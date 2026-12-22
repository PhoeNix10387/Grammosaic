"""Lossless NumPy arrays in bounded, independently verifiable NPZ files."""

import hashlib
import io
import json
import math
import zipfile
from collections.abc import Mapping
from pathlib import Path

import numpy as np

_FORMAT = "research-methods-array-parts-v1"


def _part_size(requested):
    limit = 16 * 1024**2 if requested is None else requested
    if type(limit) is not int:
        raise ValueError("max_bytes must be an integer")
    try:
        import resource
    except ImportError:  # No POSIX process limit on this platform.
        pass
    else:
        soft, _ = resource.getrlimit(resource.RLIMIT_FSIZE)
        if soft != resource.RLIM_INFINITY:
            limit = min(limit, soft)
    if limit < 4096:
        raise ValueError("At least 4096 bytes per part are required")
    return limit


def save_arrays(prefix, arrays, *, max_bytes=None) -> Path:
    """Save named arrays without thinning, casting, or assuming a common leading axis.

    A part is a standard NPZ archive. Fields larger than the file budget may span
    parts in C order. Publish the JSON index last, so a failed write has no index.
    """
    limit = _part_size(max_bytes)
    base = Path(prefix)
    fields, parts, created = [], [], []
    pending = {}
    if not isinstance(arrays, Mapping) or not arrays or any(
        not isinstance(k, str) or not k for k in arrays
    ):
        raise ValueError("Provide a nonempty mapping of names to arrays")

    def write(path, data):
        if len(data) > limit:
            raise ValueError(f"{path.name} exceeds the file budget")
        with path.open("xb") as output:
            created.append(path)
            output.write(data)

    def flush():
        buffer = io.BytesIO()
        np.savez(buffer, allow_pickle=False, **pending)
        data = buffer.getvalue()
        path = base.with_name(f"{base.name}.{len(parts) + 1:04d}.npz")
        write(path, data)
        parts.append(dict(file=path.name, size=len(data), sha256=hashlib.sha256(data).hexdigest()))
        pending.clear()

    try:
        remaining = limit
        for i, (name, value) in enumerate(arrays.items()):
            array = np.asarray(value)
            if array.dtype.kind not in "biufcSUmM" or not array.itemsize:
                raise ValueError("Use ordinary numeric, boolean, datetime or string arrays")
            fields.append(dict(name=name, shape=array.shape, dtype=array.dtype.str))
            flat = array.ravel(order="C")
            offset = 0
            # Flat arrays and numeric field keys have small, fixed-format NPY/ZIP headers.
            overhead = 512
            if array.itemsize + overhead > limit:
                raise ValueError("A single element exceeds the part budget")
            while offset < array.size or not array.size:
                if remaining < overhead + array.itemsize:
                    flush()
                    remaining = limit
                end = min(array.size, offset + (remaining - overhead) // array.itemsize)
                chunk = flat[offset:end]
                pending[str(i)] = chunk
                remaining -= overhead + chunk.nbytes
                offset = end
                if offset == array.size:
                    break
        if pending:
            flush()
        index = base.with_name(f"{base.name}.arrays.json")
        metadata = dict(format=_FORMAT, arrays=fields, parts=parts)
        write(index, json.dumps(metadata, ensure_ascii=False).encode())
        return index
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def array_manifest(index, content) -> dict:
    """Describe an index without opening any named parts or accepting arbitrary paths."""
    meta = json.loads(content)
    filename = Path(index).name
    if (
        not filename.endswith(".arrays.json")
        or not isinstance(meta, dict)
        or meta.get("format") != _FORMAT
        or any(not isinstance(meta.get(k), list) or not meta[k] for k in ("arrays", "parts"))
    ):
        raise ValueError("Expected an array parts index")
    stem = filename.removesuffix(".arrays.json")
    for number, part in enumerate(meta["parts"], 1):
        if not isinstance(part, dict) or part.get("file") != f"{stem}.{number:04d}.npz":
            raise ValueError("Array part names must follow index order and share its prefix")
        if type(part.get("size")) is not int or not isinstance(part.get("sha256"), str):
            raise ValueError("Missing array part size or digest")
    names = set()
    for field in meta["arrays"]:
        if (
            not isinstance(field, dict)
            or not isinstance(field.get("name"), str)
            or not field["name"]
            or field["name"] in names
            or not isinstance(field.get("shape"), list)
            or any(type(n) is not int or n < 0 for n in field["shape"])
            or not isinstance(field.get("dtype"), str)
        ):
            raise ValueError("Invalid array description")
        names.add(field["name"])
    return meta


def load_arrays(index) -> dict[str, np.ndarray]:
    """Read a complete indexed set from one directory. Never unpickle object arrays."""
    index = Path(index)
    meta = array_manifest(index, index.read_bytes())
    chunks = {str(i): [] for i in range(len(meta["arrays"]))}
    for part in meta["parts"]:
        filename = part["file"]
        path = index.with_name(filename)
        if path.is_symlink():
            raise ValueError("Expected an ordinary local array part")
        data = path.read_bytes()
        if len(data) != part["size"] or hashlib.sha256(data).hexdigest() != part["sha256"]:
            raise ValueError(f"Array part differs from the saved index: {filename}")
        try:
            with np.load(io.BytesIO(data), allow_pickle=False) as archive:
                for key in archive.files:
                    if key not in chunks:
                        raise ValueError("Unexpected field in array part")
                    chunks[key].append(archive[key])
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Invalid array part: {filename}") from exc
    result = {}
    for field, pieces in zip(meta["arrays"], chunks.values(), strict=True):
        name, shape = field["name"], field["shape"]
        if (
            not pieces
            or any(p.ndim != 1 or p.dtype.str != field["dtype"] for p in pieces)
            or sum(p.size for p in pieces) != math.prod(shape)
        ):
            raise ValueError("Missing or inconsistent array parts")
        flat = pieces[0] if len(pieces) == 1 else np.concatenate(pieces, dtype=pieces[0].dtype)
        result[name] = flat.reshape(shape)
    return result
