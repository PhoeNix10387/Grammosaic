"""Explicit requests for software, distinct from a job's prerequisite outputs."""

import re
from typing import Literal

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import Field, model_validator

from grammosaic.platform.contracts import Model


class SoftwarePin(Model):
    """Explicit distribution name and exact version. Never a URL, source tree or install option."""

    language: Literal["python", "r"]
    name: str = Field(min_length=1, max_length=160)
    version: str = Field(min_length=1, max_length=64)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_pin(self):
        if self.language == "r":
            if not re.fullmatch(r"[a-zA-Z](?:[a-zA-Z0-9.]*[a-zA-Z0-9])?", self.name):
                raise ValueError("Use an R package name.")
            if not re.fullmatch(r"[0-9]+(?:[.-][0-9]+)+", self.version):
                raise ValueError("Use an exact R package version.")
        else:
            if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", self.name):
                raise ValueError("Use a Python distribution name.")
            try:
                self.version = str(Version(self.version))
            except InvalidVersion as error:
                raise ValueError("Use an exact Python distribution version.") from error
            self.name = canonicalize_name(self.name)
        return self


class PackageSource(SoftwarePin):
    source: Literal["PyPI", "CRAN", "installed"]
    url: str | None = None


class SoftwareDifference(Model):
    language: str
    name: str
    constraint: str
    path: str
    kind: str
    actual: str | None


class SoftwareFailure(Model):
    stage: Literal["resolve", "fetch", "build", "verify"]
    message: str


class ProjectSoftwareRecord(Model):
    runtimes: dict[str, str]
    packages: list[PackageSource]
    package_count: int
    differences: list[SoftwareDifference]
    difference_count: int
    issue_count: int
    alternative: str | None = None
    failure: SoftwareFailure | None = None

    def brief(self):
        value = self.model_dump(exclude_none=True, exclude={"packages", "differences"})
        value["packages"] = [p.model_dump(exclude_none=True) for p in self.packages[:5]]
        value["differences"] = [d.model_dump() for d in self.differences[:5]]
        return value


def version_satisfies(language, actual, constraint):
    """R versions use numeric dot/hyphen components. Python follows PEP 440."""
    if not actual:
        return False
    if not constraint:
        return True
    if language == "python":
        from packaging.specifiers import SpecifierSet

        try:
            return SpecifierSet(constraint).contains(actual, prereleases=True)
        except ValueError:
            return False
    match = re.fullmatch(r"(==|>=|<=|<|>)([0-9.-]+)", constraint)
    if not match:
        return False
    try:
        a, b = (list(map(int, re.split("[.-]", s))) for s in (actual, match[2]))
    except ValueError:
        return False
    a, b = a + [0] * len(b), b + [0] * len(a)
    return {"==": a == b, "<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[match[1]]


def exact_release(pin, actual):
    # A PEP 440 constraint may accept a local build. A requested public release
    # must match the local label as well.
    if not actual:
        return False
    if pin.language == "r":
        return actual == pin.version
    try:
        return Version(actual) == Version(pin.version)
    except InvalidVersion:
        return False


def scan(service, research_id, members):
    from grammosaic.research import projects, software_declarations

    sources, issues = {}, []
    for path, member in members.items():
        if member["kind"] != "file" or not software_declarations.is_source(path):
            continue
        text = None
        if member["size"] <= projects.EDIT_LIMIT:
            text = projects.textual_member(projects._bytes(service, research_id, member), path)
        if text is None:
            issues.append({"path": path, "line": None, "message": "文件过大或不是可读的文本。"})
        else:
            sources[path] = text
    findings = software_declarations.inspect_sources(sources)
    findings["issues"].extend(issues)
    return findings


def _key(language, name):
    return canonicalize_name(name) if language == "python" else name


def installed(inventories):
    return {
        language: {_key(language, k): v for k, v in details["packages"].items()}
        for language, details in inventories.items()
    }


def observed(findings, inventories):
    """The distribution with a similar name is a lead, never proof of an import."""
    packages = installed(inventories)
    for entry in findings["requirements"]:
        language, name = entry["language"], entry["name"]
        actual = (
            inventories.get(language, {}).get("version") if entry["kind"] == "runtime"
            else packages.get(language, {}).get(_key(language, name))
        )
        yield {
            **entry, "actual": actual,
            "matches": version_satisfies(language, actual, entry["constraint"]),
        }


def inspect(service, research_id, members, args):
    from grammosaic.research import code_environment

    inventories = code_environment.project_inventories()
    findings = scan(service, research_id, members)
    entries = sorted(observed(findings, inventories), key=lambda entry: entry["matches"])
    entries += [{"kind": "issue", **x} for x in findings["issues"]]
    if args.query:
        query = args.query.casefold()
        entries = [e for e in entries if query in e.get("name", "").casefold()]
        for language, inventory in inventories.items():
            entries.extend(
                {"kind": "installed", "language": language, "name": name, "actual": version}
                for name, version in sorted(inventory["packages"].items())
                if query in name.casefold()
            )
    end = args.offset + args.limit
    return {
        **args.model_dump(), "total": len(entries),
        "runtimes": {k: v["version"] for k, v in inventories.items()},
        "issue_count": len(findings["issues"]),
        "public_software": service.config.public_software,
        "results": entries[args.offset:end],
        "next_offset": end if end < len(entries) else None,
        "note": "Static evidence only. A module name may differ from its distribution name. "
        "No packages installed or fetched. For a needed public release supply exact "
        "project.software pins in code.execute only within the request's permissions.",
    }


def _reuse(source, prior, destination):
    """An exact repeat uses the attested distribution, even if it has left the mirror."""
    import hashlib
    import os
    from pathlib import Path

    from grammosaic.research.software_sources import PreparationError

    filename = Path(source.url).name
    path = prior / "distributions" / filename
    if not path.is_symlink() and path.is_file():
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == source.sha256:
                os.link(path, destination / filename)
                return
    raise PreparationError("verify", f"{source.name} 的原始发行文件缺失或已更改，未替换。")


def _prepare_sources(root, pins, inventories, sources, prior, external):
    from grammosaic.research.software_sources import PreparationError, acquire

    packages = installed(inventories)
    destination = root / "distributions"
    if pins:
        destination.mkdir()
    for pin in pins:
        if pin.language not in packages:
            raise PreparationError("resolve", f"没有可用的 {pin.language} 解释器。")
        if original := prior.get((pin.language, pin.name)):
            if original.source != "installed":
                _reuse(original, root.parent / prior["run_id"], destination)
                sources.append(original)
                continue
            if not exact_release(pin, packages[pin.language].get(pin.name)):
                raise PreparationError(
                    "resolve", f"{pin.name} 的原安装版本不再可用，请另行提交并说明变化。"
                )
        current = packages[pin.language].get(pin.name)
        if not pin.sha256 and exact_release(pin, current):
            sources.append(PackageSource(
                language=pin.language, name=pin.name, version=current, source="installed"
            ))
            continue
        external()
        sources.append(acquire(pin, destination, external))


def prepare(service, owner, run, root, active):
    """Check the selected tree locally. The broker only ever receives validated public pins."""
    from grammosaic.errors import InvalidAuthorizationError
    from grammosaic.research import code_environment, project_execution, software_build
    from grammosaic.research.software_sources import PreparationError

    def external():
        if not service.config.public_software:
            raise PreparationError("fetch", "本服务停用公开软件获取，仅使用已安装的软件。")
        try:
            active(external=True)
        except InvalidAuthorizationError as exc:
            raise PreparationError("fetch", "本次委托不允许外部请求，未获取软件。") from exc

    members, _ = project_execution._selected(service, owner, run)
    findings = scan(service, run.research_id, members)
    inventories = {
        k: {**v, "packages": v["packages"].copy()}
        for k, v in code_environment.project_inventories().items()
    }
    failure, sources = None, []
    prior = {}
    if run.repeat_run_id and run.project.software:
        previous = code_environment.repeat_basis(service, owner, run.research_id, run.repeat_run_id)
        prior["run_id"] = run.repeat_run_id
        for item in previous.get("software", {}).get("record", {}).get("packages", ()):
            source = PackageSource.model_validate(item)
            prior[source.language, source.name] = source
    try:
        _prepare_sources(root, run.project.software, inventories, sources, prior, external)
        fetched = [p for p in sources if p.source != "installed"]
        if fetched:
            software_build.build(root, fetched, installed(inventories), active)
            if any(item.language == "python" for item in fetched):
                software_build.check_python_entry(run.project.argv)
            for item in fetched:
                packages = inventories[item.language]["packages"]
                for name in list(packages):
                    if _key(item.language, name) == item.name:
                        del packages[name]
                packages[item.name] = item.version
    except PreparationError as exc:
        failure = SoftwareFailure(stage=exc.stage, message=str(exc))
    differences = [
        SoftwareDifference(**{k: row[k] for k in SoftwareDifference.model_fields})
        for row in observed(findings, inventories) if not row["matches"]
    ]
    record = ProjectSoftwareRecord(
        runtimes={k: v["version"] for k, v in inventories.items()},
        packages=sources, package_count=len(sources),
        differences=differences, difference_count=len(differences),
        issue_count=len(findings["issues"]), alternative=run.project.alternative, failure=failure,
    )
    return inventories, record, findings
