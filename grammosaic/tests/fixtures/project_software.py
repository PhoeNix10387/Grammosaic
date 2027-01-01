"""An isolated source registry and an executable project with Python and R dependencies."""

import hashlib
import io
import json
import tarfile
import zipfile

import pytest

from grammosaic.research import code, software_sources
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import create, op

PYTHON = dict(language="python", name="sample-verify", version="1.0")
R = dict(language="r", name="sampleCheck", version="1.0")
WHEEL = "sample_verify-1.0-py3-none-any.whl"
URL = f"https://files.pythonhosted.org/packages/ab/cd/123/{WHEEL}"


def software_project(client, *extra):
    rid = create(client)["id"]
    archive = packed(
        ("input.txt", b"private measurements"),
        ("analysis/input.py", b"from sample_verify import answer"),
        ("analysis/requirements.txt", b"sample-verify==1.0\n"),
        *extra,
    )
    item = send(client, rid, archive).raise_for_status().json()["project"]
    scope = (client.app.state.research, client.get("/api/auth/me").json()["id"], rid)
    return scope, dict(project_id=item["id"], revision=item["revision"])


def run_project(scope, project, script="echo started", **kwargs):
    return code.execute(*scope, op(
        language="python", title="Check software",
        project={**project, "argv": ["sh", "-ec", script]},
    ), **kwargs)


def sample_wheel(requires=""):
    buf = io.BytesIO()
    info = "sample_verify-1.0.dist-info/"
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("sample_verify/__init__.py", b"answer = 42")
        archive.writestr(info + "WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        archive.writestr(
            info + "METADATA",
            "Metadata-Version: 2.1\nName: sample-verify\nVersion: 1.0\n" + requires,
        )
        archive.writestr(info + "RECORD", "\n".join(k + ",," for k in archive.namelist()))
    return buf.getvalue()


def _r_package():
    files = {
        "DESCRIPTION": (
            "Package: sampleCheck\nVersion: 1.0\nTitle: Check isolation\nDescription: "
            "A local test.\nAuthor: Test\nMaintainer: Test <test@example.org>\nLicense: MIT\n"
        ),
        "NAMESPACE": "export(result)\n",
        "R/test.R": "result <- function() 42\n",
        "configure": (
            "#!/bin/sh\nset -e\ntest ! -e /work\ntest ! -e /root/.codex\n"
            "test -z \"$NEVER_SHARE\"\ntest -z \"$GRAMMOSAIC_CODEX_PROXY_URL\"\n"
            "test -z \"$(grep : /proc/net/dev | grep -v 'lo:')\"\n"
        ),
    }
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name, text in files.items():
            member = tarfile.TarInfo("sampleCheck/" + name)
            member.size = len(text.encode())
            member.mode = 0o755 if name == "configure" else 0o644
            archive.addfile(member, io.BytesIO(text.encode()))
    return buf.getvalue()


@pytest.fixture
def registry(monkeypatch):
    requests = []
    wheel = sample_wheel()
    metadata = {"releases": {"1.0": [{
        "filename": WHEEL, "packagetype": "bdist_wheel", "url": URL,
        "digests": {"sha256": hashlib.sha256(wheel).hexdigest()},
    }]}}
    replies = {
        URL: wheel,
        "https://cran.r-project.org/src/contrib/sampleCheck_1.0.tar.gz": _r_package(),
    }

    def get(url, *, active, **kwargs):
        active()
        requests.append(url)
        if url == "https://pypi.org/pypi/sample-verify/json":
            return json.dumps(metadata).encode()
        return replies[url]

    monkeypatch.setattr(software_sources, "_get", get)
    monkeypatch.setattr(
        software_sources, "_directory", lambda lang, hour:
        b'<a href="/simple/sample-verify/">' if lang == "python"
        else {b"sampleCheck": b"1.0"},
    )
    return requests, replies, metadata["releases"]["1.0"][0]
