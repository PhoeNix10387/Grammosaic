"""Owned retained downloads preserve original bytes without current-model parsing."""

import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from grammosaic.app.relationships.http import install_routes
from grammosaic.app.retained import _json_archive
from grammosaic.data.sources.frozen import digest


def files(tmp_path, *, result=False):
    content = b'{"historical_contract":"unchanged", "old_meaning":true}\n'
    (tmp_path / "result.json" if result else tmp_path / "input.json").write_bytes(content)
    if result:
        (tmp_path / "input-manifest.json").write_text('{"id":"input-original"}')
    manifest = {
        "id": "result-original" if result else "input-original",
        "version": "historical-contract",
        "files": {p.name: digest(p) for p in tmp_path.iterdir()},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return content


def test_owned_http_requires_auth_and_original_content_identity(tmp_path):
    original = files(tmp_path)
    accesses = []

    class Service:
        def _input_binding(self, owner, research_id, identity, input_id):
            if owner != "owner" or research_id != "study" or identity != "job":
                raise HTTPException(404)
            if input_id != "input-original":
                raise HTTPException(409)
            return {}, {"directory": "saved"}, 1

        def _path(self, relative):
            accesses.append(relative)
            return tmp_path

    authenticated = [False]

    def user():
        if not authenticated[0]:
            raise HTTPException(401)
        return SimpleNamespace(id="owner")

    app = FastAPI()
    install_routes(app, Service(), user)
    client = TestClient(app)
    url = "/api/researches/study/relationships/inputs/job/retained/archive.zip"
    assert client.get(url, params={"input_id": "input-original"}).status_code == 401
    authenticated[0] = True
    assert client.get(url, params={"input_id": "wrong"}).status_code == 409
    assert (
        client.get(
            url.replace("study", "other"),
            params={
                "input_id": "input-original",
            },
        ).status_code
        == 404
    )
    assert not accesses
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    response = client.get(url, params={"input_id": "input-original"})
    assert response.status_code == 200
    with ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read("input.json") == original
        assert archive.read("manifest.json") == before["manifest.json"]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    (tmp_path / "input.json").write_text("tampered")
    assert client.get(url, params={"input_id": "input-original"}).status_code == 409


def test_result_retains_original_json_and_requires_saved_input_identity(tmp_path):
    original = files(tmp_path, result=True)
    archive = _json_archive(tmp_path, "result-original", expected_input_id="input-original")
    with ZipFile(io.BytesIO(archive)) as result:
        assert result.read("result.json") == original
    with pytest.raises(ValueError, match="input identity"):
        _json_archive(tmp_path, "result-original", expected_input_id="replacement-input")


def test_manifest_cannot_escape_owned_directory(tmp_path):
    files(tmp_path)
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["files"]["../outside.json"] = "invalid"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="manifest path"):
        _json_archive(tmp_path, "input-original")


def test_preparation_routes_preserve_original_rows_and_csv(tmp_path):
    from contextlib import contextmanager

    from grammosaic.app.preparations.http import install_routes as preparation_routes
    from grammosaic.data.samples.readable_utils import key

    rows = [{"language_id": "original", "y": "0"}]
    header = {
        "version": "analysis-wide-preparation-v1",
        "columns": [{"name": name, "datatype": "string"} for name in rows[0]],
    }
    content_id = key(header["version"], header, rows)
    header["id"] = content_id
    (tmp_path / "preparation.json").write_text(json.dumps(header))
    original_csv = b"language_id,y\r\noriginal,0\r\n"
    (tmp_path / "wide.csv").write_bytes(original_csv)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "id": content_id,
                "version": header["version"],
                "files": {
                    name: digest(tmp_path / name) for name in ("preparation.json", "wide.csv")
                },
            }
        )
    )

    class Service:
        database = None

        @contextmanager
        def session(self):
            yield None

        def _owned(self, session, owner, research_id, identity):
            if (owner, research_id, identity) != ("owner", "study", "job"):
                raise HTTPException(404)
            return SimpleNamespace(
                status="ready",
                generation=1,
                payload={"source_preparation_id": content_id},
                binding={"ordinary": "saved"},
            )

        def _path(self, binding, name):
            return tmp_path

    service = Service()
    service.database = service
    app = FastAPI()
    preparation_routes(app, service, lambda: SimpleNamespace(id="owner"))
    client = TestClient(app)
    root = "/api/researches/study/preparations/job/retained"
    params = {"content_id": content_id}
    assert client.get(root + "/rows", params=params).json()["rows"] == rows
    assert client.get(root + "/schema", params=params).json()["retained_only"] is True
    assert client.get(root + "/wide.csv", params=params).content == original_csv
    assert client.get(root + "/rows", params={"content_id": "wrong"}).status_code == 409
    assert client.get(root.replace("study", "other") + "/rows", params=params).status_code == 404
    (tmp_path / "wide.csv").write_bytes(b"changed")
    assert client.get(root + "/rows", params=params).status_code == 409
