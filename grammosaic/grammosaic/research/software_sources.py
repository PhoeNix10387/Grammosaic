"""Acquire public distributions, never requirements files, URLs or credentials from a project."""

import gzip
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from packaging.specifiers import SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import InvalidWheelFilename, parse_wheel_filename
from packaging.version import Version

from grammosaic.research.project_software import PackageSource

_PYPI = "https://pypi.org"
_CRAN = "https://cran.r-project.org/src/contrib"
_LIMIT = 256 * 1024**2


class PreparationError(Exception):
    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage


def _get(url, *, limit=64 * 1024**2, active):
    """Fixed hosts, no cookies, environment authentication or HTTP redirects."""
    active()
    proxy = os.environ.get("GRAMMOSAIC_CODEX_PROXY_URL", "").strip() or None
    try:
        with httpx.Client(
            trust_env=False, proxy=proxy, follow_redirects=False, timeout=20,
        ) as client, client.stream("GET", url) as response:
            if response.status_code != 200:
                raise PreparationError("fetch", f"公开软件库返回 HTTP {response.status_code}。")
            data = io.BytesIO()
            start = last = time.monotonic()
            for block in response.iter_bytes(chunk_size=65536):
                if data.tell() + len(block) > limit:
                    raise PreparationError("fetch", "公开软件文件超过单次获取上限。")
                if time.monotonic() - last > 2:
                    active()
                    last = time.monotonic()
                    if last - start > 120:
                        raise PreparationError("fetch", "取得公开软件文件超时。")
                data.write(block)
            return data.getvalue()
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise PreparationError("fetch", "无法从公开软件库取得文件，请检查网络和代理。") from exc


# A script's import can be a private module. Check the *public* names locally
# before sending any name to a registry, then use only the registry's filenames.
_directories = {}
_locks = {lang: threading.Lock() for lang in ("python", "r")}


def _directory(language, active):
    """Share public names, never a caller's credentials, cancellation or failed lookup."""
    lock = _locks[language]
    while not lock.acquire(timeout=1):
        active()
    try:
        active()
        saved = _directories.get(language)
        if not saved or time.monotonic() - saved[0] > 3600:
            names = _fetch_directory(language, active)
            _directories[language] = (time.monotonic(), names)
        return _directories[language][1]
    finally:
        lock.release()


def _fetch_directory(language, active):
    if language == "python":
        return _get(_PYPI + "/simple/", limit=128 * 1024**2, active=active)
    raw = _get(_CRAN + "/PACKAGES.gz", active=active)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as archive:
        index = archive.read(32 * 1024**2)
    return dict(re.findall(rb"^Package: (\S+)\nVersion: (\S+)", index, re.M))


def _wheel(pin, active):
    if f'href="/simple/{pin.name}/"'.encode() not in _directory("python", active):
        raise PreparationError("resolve", "PyPI 公共目录没有这个发行包。")
    metadata = json.loads(_get(f"{_PYPI}/pypi/{pin.name}/json", active=active))
    tags = {tag: rank for rank, tag in enumerate(sys_tags())}
    matches = []
    for files in metadata["releases"].values():
        for file in files:
            if file.get("yanked") or file.get("packagetype") != "bdist_wheel":
                continue
            filename = file["filename"]
            try:
                name, version, _, platforms = parse_wheel_filename(filename)
            except InvalidWheelFilename:
                continue
            if name != pin.name or version != Version(pin.version) or not platforms & tags.keys():
                continue
            python = file.get("requires_python")
            if python and not SpecifierSet(python).contains(
                ".".join(map(str, sys.version_info[:3]))
            ):
                continue
            url = file["url"]
            digest = file["digests"]["sha256"]
            if (
                not re.fullmatch(
                    r"https://files\.pythonhosted\.org/packages/[\da-f/]+/[A-Za-z0-9_.+-]+\.whl",
                    url,
                ) or url.rsplit("/", 1)[1] != filename
                or not re.fullmatch("[0-9a-f]{64}", digest)
            ):
                continue
            if pin.sha256 and digest != pin.sha256:
                continue
            matches.append((min(tags[t] for t in platforms if t in tags), url, digest))
    if not matches:
        raise PreparationError(
            "resolve", "PyPI 未找到匹配此版本、摘要和解释器的可用 wheel。未改用其他版本。"
        )
    _, url, digest = min(matches)
    return url, digest


def _cran(pin, active):
    current = _directory("r", active).get(pin.name.encode())
    if current == pin.version.encode():
        return f"{_CRAN}/{pin.name}_{current.decode()}.tar.gz", None
    archive = _CRAN + "/Archive/"
    if not current and f'href="{pin.name}/"'.encode() not in _get(archive, active=active):
        raise PreparationError("resolve", "CRAN 当前和历史目录均未列出该包。")
    base = archive + pin.name + "/"
    filename = f"{pin.name}_{pin.version}.tar.gz"
    if f'href="{filename}"'.encode() not in _get(base, active=active):
        raise PreparationError("resolve", "CRAN 没有列出该版本。未改用其他版本。")
    return base + filename, None


def acquire(pin, destination: Path, active):
    try:
        active()
        url, expected = _wheel(pin, active) if pin.language == "python" else _cran(pin, active)
        data = _get(url, active=active, limit=_LIMIT)
        sha256 = hashlib.sha256(data).hexdigest()
        if (expected and sha256 != expected) or (pin.sha256 and sha256 != pin.sha256):
            raise PreparationError("verify", "取得的文件与指定摘要不一致。")
    except PreparationError as exc:
        raise PreparationError(exc.stage, f"{pin.name} {pin.version}，{exc}") from exc
    except (ValueError, TypeError, KeyError, AttributeError, OSError, EOFError) as exc:
        raise PreparationError("fetch", f"{pin.name} 的公开发行记录无法核对。") from exc
    (destination / Path(urlsplit(url).path).name).write_bytes(data)
    return PackageSource(
        language=pin.language, name=pin.name, version=pin.version, sha256=sha256,
        source="PyPI" if pin.language == "python" else "CRAN", url=url,
    )
