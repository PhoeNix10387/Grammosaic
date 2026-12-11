"""Explicit owned downloads of historical bytes; no current scientific reinterpretation."""

import hashlib
import io
import json
from copy import deepcopy
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException, Response

from grammosaic.data.samples.frozen_review import RetainedPreparationReader
from grammosaic.data.sources.frozen import FrozenFiles
from grammosaic.errors import AssetChangedError
from grammosaic.modeling.methods.sample_formation import MEMBERSHIP_FILE


def preparation(service, owner, research_id, identity, content_id, action, **kwargs):
    def snapshot():
        with service.database.session() as session:
            row = service._owned(session, owner, research_id, identity)
            return deepcopy((row.status, row.generation, row.payload, row.binding))

    original = snapshot()
    status, _, payload, binding = original
    if status != "ready" or payload.get("source_preparation_id") != content_id:
        raise HTTPException(409, "保存准备状态或内容身份不一致。")
    try:
        reader = RetainedPreparationReader.open(
            service._path(binding, "ordinary"), expected_preparation_id=content_id
        )
        value = (
            (reader.directory / "wide.csv").read_bytes()
            if action == "export_csv"
            else getattr(reader, action)(**kwargs)
        )
        reader.check()
    except (ValueError, OSError, KeyError, TypeError) as error:
        raise HTTPException(409, "原格式准备校验未通过。") from error
    if snapshot() != original:
        raise HTTPException(409, "保存准备在读取期间发生变化。")
    if action == "export_csv":
        return Response(
            value,
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="retained-wide.csv"',
            },
        )
    return value


def _json_archive(directory, expected_id, *, expected_input_id=None, input_directory=None):
    manifest_path = directory / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("id") != expected_id or not isinstance(manifest.get("files"), dict):
        raise ValueError("Retained model identity differs")
    checksums = {manifest_path: hashlib.sha256(manifest_bytes).hexdigest()}
    for name, checksum in manifest["files"].items():
        path = (directory / name).resolve()
        if not path.is_relative_to(directory.resolve()) or path == directory.resolve():
            raise ValueError("Invalid retained manifest path")
        checksums[path] = checksum
    result_membership = None
    if expected_input_id is not None:
        if "input-manifest.json" not in manifest["files"]:
            raise ValueError("Retained result input manifest is not bound")
        saved_input = json.loads((directory / "input-manifest.json").read_bytes())
        if saved_input.get("id") != expected_input_id:
            raise ValueError("Retained result input identity differs")
        input_files = saved_input.get("files", {})
        if MEMBERSHIP_FILE in input_files:
            if input_directory is None:
                raise ValueError("Retained result membership requires its original input")
            result_membership = (input_directory / MEMBERSHIP_FILE).resolve()
            if not result_membership.is_relative_to(input_directory.resolve()):
                raise ValueError("Invalid retained membership path")
            checksums[result_membership] = input_files[MEMBERSHIP_FILE]
    guard = FrozenFiles(checksums)
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", manifest_bytes)
        for name in manifest["files"]:
            if name.endswith(".json"):
                archive.writestr(name, (directory / name).read_bytes())
            elif name == MEMBERSHIP_FILE:
                archive.write(directory / name, name)
        if result_membership is not None:
            archive.write(result_membership, MEMBERSHIP_FILE)
    guard.check()
    return stream.getvalue()


def model_archive(service, owner, research_id, identity, input_id, result_id=None):
    def binding():
        if result_id is None:
            return service._input_binding(owner, research_id, identity, input_id)
        return service._result_binding(owner, research_id, identity, input_id, result_id)

    original = deepcopy(binding())
    try:
        value = _json_archive(
            service._path(original[1]["directory"]),
            result_id or input_id,
            expected_input_id=input_id if result_id is not None else None,
            input_directory=(
                service._path(original[1]["input_directory"])
                if result_id is not None and "input_directory" in original[1]
                else None
            ),
        )
    except (ValueError, OSError, KeyError, TypeError, AssetChangedError) as error:
        raise HTTPException(409, "原格式模型产物校验未通过。") from error
    if binding() != original:
        raise HTTPException(409, "保存模型产物在读取期间发生变化。")
    return Response(
        value,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="retained-model-json.zip"',
        },
    )
