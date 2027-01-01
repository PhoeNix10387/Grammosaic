"""Read statistical objects from their original output, with item-scoped limitations."""

import csv
import hashlib
import io
import json
import math
import re
from collections import Counter

from pydantic import Field, PrivateAttr, ValidationError
from research_methods.results import Calculation, Diagnostic, MethodReference, Part, Result

from grammosaic.errors import ConflictError, GrammosaicError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.artifact_csv import csv_records

SUFFIX = ".science.json"


class ScienceSummary(Model):
    title: str
    count: int
    kinds: dict[str, int]
    restricted: int
    unassigned: int
    unreadable: int
    figures: list[str] = Field(default_factory=list)


class ResultSource(Model):
    run_id: str
    artifact_name: str
    sha256: str
    row_indices: list[int] | None = None
    pointer: str | None = None
    role: str
    label: str | None = None

    def mount(self):
        return self.model_dump(exclude_none=True, exclude={"role", "label", "sha256"}) | {
            "kind": "artifact"
        }

    def read(self):
        part = self.mount()
        part.pop("kind")
        part["name"] = part.pop("artifact_name")
        return {"tool": "code.artifact", "arguments": part}


class ReadingIssue(Model):
    _position: int = PrivateAttr()
    affects: str
    severity: str
    message: str
    source: ResultSource | None = None


class ScientificItem(Model):
    _calculation: dict | None = PrivateAttr(default=None)
    calculation_count: int | None = Field(default=None, exclude_if=lambda v: v is None)
    position: int
    key: str
    label: str
    kind: str
    unit: str | None = None
    target: str | None = None
    contrast: str | None = None
    focal: str | None = None
    reference: str | None = None
    weighting: str | None = None
    scope: str | None = None
    method: str | None = None
    interval_method: str | None = None
    point_status: str | None = None
    interval_status: str | None = None
    fields: dict[str, str]
    labels: dict[str, str] | None = None
    values: dict[str, str | float | int | bool | None]
    source: ResultSource
    relations: list[ResultSource]
    diagnostics: list[ReadingIssue]
    references: list[MethodReference]

    @property
    def restricted(self):
        return (
            self.point_status not in (None, "reported")
            or self.interval_status not in (None, "reported", "not_requested")
            or any(d.severity != "note" for d in self.diagnostics)
        )


class ScientificReading(Model):
    run_id: str
    name: str
    title: str
    items: list[ScientificItem]
    unassigned: list[ReadingIssue]
    unreadable: list[str]

    def summary(self):
        return ScienceSummary(
            title=self.title,
            count=len(self.items),
            kinds=dict(Counter(i.kind for i in self.items)),
            restricted=sum(item.restricted for item in self.items),
            unassigned=len(self.unassigned),
            unreadable=len(self.unreadable),
            figures=sorted(
                {
                    r.artifact_name
                    for item in self.items
                    for r in item.relations
                    if r.role == "figure" and r.run_id == self.run_id
                }
            ),
        )


def at_pointer(value, pointer):
    if pointer == "":
        return value
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise InvalidInputError("无效的 JSON 位置。")
    try:
        for raw in pointer[1:].split("/"):
            key = raw.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
                value = value[int(key)]
            elif isinstance(value, dict):
                value = value[key]
            else:
                raise KeyError(key)
    except (IndexError, KeyError, ValueError) as exc:
        raise NotFoundError("所指位置不在这份 JSON 原件中。") from exc
    return value


def select_bytes(data, name, *, row_indices=None, pointer=None):
    """Produce a selected input while preserving its location in the original file."""
    try:
        part = Part(file=name, rows=row_indices, pointer=pointer)
        if part.pointer is not None:
            return (
                json.dumps(
                    at_pointer(json.loads(data), pointer), allow_nan=False, ensure_ascii=False
                ).encode(),
                None,
            )
        if part.rows is None:
            return data, None
        stream = io.StringIO(data.decode("utf-8-sig"), newline="")
        reader = csv_records(stream)
        header = next(reader, None)
        selected = set(part.rows)
        rows = {index: row for index, row in enumerate(reader) if index in selected}
        if header is None or set(rows) != selected:
            raise InvalidInputError("所指记录不属于这份数表。")
        result = io.StringIO(newline="")
        writer = csv.writer(result)
        writer.writerow(header)
        writer.writerows(rows[i] for i in part.rows)
        return result.getvalue().encode(), len(rows)
    except (ValueError, RecursionError, csv.Error) as exc:
        raise InvalidInputError("未能按所给位置读取计算原件。") from exc


class _Sources:
    """One reader per request. Parse a file at most once, regardless of item count."""

    def __init__(self, service, owner, study, run):
        self.scope = service, owner, study
        self.run = run
        self.digests = {}
        self.tables = {}
        self.objects = {}

    def original(self, run_id, name):
        from grammosaic.research import code

        if run_id == self.run.id:
            # During collection the run has not yet been published in the database.
            directory = code._root(self.scope[0], self.scope[2], run_id) / "work" / "outputs"
            artifact = next((a for a in self.run.artifacts if a.name == name), None)
            if not artifact:
                raise NotFoundError("本次计算没有保存所指文件。")
            data = code._safe_file(directory, name).read_bytes()
            if hashlib.sha256(data).hexdigest() != artifact.sha256:
                raise ConflictError("原文件已发生变化。")
        else:
            data, artifact = code.calculation_input(*self.scope, run_id, name)
        self.digests[run_id, name] = artifact.sha256
        return data

    def document(self, run_id, name):
        key = run_id, name
        if key not in self.objects:
            self.objects[key] = json.loads(self.original(*key))
        return self.objects[key]

    def resolve(self, part, role, label=None, *, fields=None):
        from grammosaic.research.code import open_table_records

        run_id = part.run_id or self.run.id
        key = run_id, part.file
        source = None
        if part.rows:
            if key not in self.tables:
                with open_table_records(part.file, data=self.original(*key)) as (columns, records):
                    self.tables[key] = (columns, [row for _, row in records])
            columns, records = self.tables[key]
            if max(part.rows) >= len(records):
                raise InvalidInputError("所指记录不属于该数表。")
            if fields:
                if len(part.rows) != 1 or len(columns) != len(set(columns)):
                    raise InvalidInputError("逐项数值需要一行原记录和唯一列名。")
                source = dict(zip(columns, records[part.rows[0]], strict=True))
        elif part.pointer is not None:
            source = at_pointer(self.document(*key), part.pointer)
        elif fields and part.file.lower().endswith(".json"):
            source = self.document(*key)
        elif key not in self.digests:
            self.original(*key)
        location = ResultSource(
            run_id=run_id,
            artifact_name=part.file,
            sha256=self.digests[key],
            role=role,
            label=label,
            row_indices=part.rows,
            pointer=part.pointer,
        )
        if not fields:
            return location, {}
        values = {}
        for meaning, field in fields.items():
            if not isinstance(source, dict) or field not in source:
                raise InvalidInputError(f"找不到唯一的原始字段 {field}。")
            value = source[field]
            if isinstance(value, (list, dict)):
                raise InvalidInputError("请直接引用复合对象，字段对应单个值。")
            values[meaning] = value
        return location, values

    def diagnostic(self, diagnostic):
        location = None
        if diagnostic.source:
            location, _ = self.resolve(diagnostic.source, "diagnostic")
        return ReadingIssue(**diagnostic.model_dump(exclude={"source"}), source=location)

    def item(self, raw, position):
        item = Result.model_validate(raw)
        original, values = self.resolve(item.source, "original", fields=item.fields)
        related = [self.resolve(r.source, r.role, r.note)[0] for r in item.relations]
        issues = [self.diagnostic(d) for d in item.diagnostics]
        point = item.point_status
        interval = item.interval_status
        if point == "reported" and "point" not in item.fields:
            point = "unknown"
            issues.append(
                ReadingIssue(
                    affects="point", severity="error", message="没有声明原表中的估计字段。"
                )
            )
        if interval == "reported" and not {"lower", "upper"} <= item.fields.keys():
            interval = "unavailable"
            issues.append(
                ReadingIssue(
                    affects="interval", severity="error", message="没有完整声明区间的两个端点。"
                )
            )
        if "point" in item.fields:
            if not _finite(values["point"]):
                if point == "reported":
                    issues.append(
                        ReadingIssue(
                            affects="point", severity="error", message="原表没有可读取的有限估计。"
                        )
                    )
                if point in (None, "reported"):
                    point = "unknown"
            elif point is None:
                point = "reported"
        if {"lower", "upper"} & item.fields.keys():
            lo, hi = (values.get(field) for field in ("lower", "upper"))
            if not (_finite(lo) and _finite(hi) and float(lo) <= float(hi)):
                if interval == "reported":
                    issues.append(
                        ReadingIssue(
                            affects="interval", severity="error", message="原表缺少有效的区间端点。"
                        )
                    )
                if interval in (None, "reported"):
                    interval = "unavailable"
            elif interval is None:
                interval = "reported"
        if point not in (None, "reported"):
            for key in ("point", "se", "p"):
                values.pop(key, None)
            if interval == "reported":
                interval = "unsupported"
        if interval not in (None, "reported"):
            for key in ("lower", "upper", "se", "p"):
                values.pop(key, None)
        result = ScientificItem(
            position=position,
            **item.model_dump(
                exclude={
                    "source",
                    "relations",
                    "diagnostics",
                    "point_status",
                    "interval_status",
                }
            ),
            source=original,
            values=values,
            relations=related,
            diagnostics=issues,
            point_status=point,
            interval_status=interval,
        )
        evidence = [r for r in related if r.role == "calculation"]
        if evidence:
            try:
                if len(evidence) != 1 or not evidence[0].artifact_name.lower().endswith(".json"):
                    raise ValueError
                part = evidence[0]
                raw = self.document(part.run_id, part.artifact_name)
                result._calculation = _calculation(at_pointer(raw, part.pointer or ""), part)
                result.calculation_count = result._calculation["member_count"]
            except _ERRORS:
                result.diagnostics.append(
                    ReadingIssue(
                        affects="calculation",
                        severity="warning",
                        message="无法唯一识别脚本提供的计算依据，请查阅原件。",
                    )
                )
        return result


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _calculation(raw, part):
    """Hash keyed records independently of their output order. Only bytes are verified."""
    data = Calculation.model_validate(raw)
    members = sorted(data.members, key=lambda m: _canonical(m.unit_key))

    def digest(records):
        signature = hashlib.sha256()
        for record in records:
            signature.update(_canonical(record).encode() + b"\n")
        return signature.hexdigest()

    return dict(
        origin="script",
        source=part.read(),
        sha256=part.sha256,
        statistic=data.statistic,
        interval=data.interval,
        randomness=data.randomness,
        member_count=len(members),
        members_sha256=digest(m.unit_key for m in members),
        weights_sha256=digest((m.unit_key, m.weight) for m in members),
        contributions_sha256=digest(m.model_dump() for m in members),
    )


def _finite(value):
    try:
        return not isinstance(value, bool) and math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _message(error):
    if isinstance(error, ValidationError):
        first = error.errors(include_input=False)[0]
        return f"{'.'.join(map(str, first['loc']))} {first['msg']}"
    if isinstance(error, GrammosaicError):
        return str(error) or error.user_message
    return "不能读取所指的原始内容。"


_ERRORS = (ValueError, TypeError, OSError, RecursionError, GrammosaicError)


def _read(sources, name, keys=None):
    if not name.endswith(SUFFIX):
        raise InvalidInputError("请选择保存的 .science.json 结果说明。")
    try:
        document = sources.document(sources.run.id, name)
        if (
            not isinstance(document, dict)
            or not isinstance(title := document.get("title"), str)
            or not title.strip()
            or not isinstance(records := document.get("items"), list)
            or not records
            or not isinstance(document.get("unassigned", []), list)
        ):
            raise ValueError
    except (ValueError, RecursionError) as exc:
        raise InvalidInputError("结果说明需要标题及逐项原件位置。原文件仍可单独读取。") from exc
    counts = Counter(
        r["key"].strip() for r in records if isinstance(r, dict) and isinstance(r.get("key"), str)
    )
    if keys and (missing := set(keys) - counts.keys()):
        raise NotFoundError("没有找到对应结果 " + "、".join(sorted(missing)))
    reading = ScientificReading(
        run_id=sources.run.id,
        name=name,
        title=title,
        items=[],
        unassigned=[],
        unreadable=[],
    )
    for i, raw in enumerate(records):
        key = raw.get("key") if isinstance(raw, dict) else None
        key = key.strip() if isinstance(key, str) else None
        if keys and key not in keys:
            continue
        try:
            if isinstance(key, str) and counts[key] != 1:
                raise InvalidInputError("本结果集有重名项目，无法唯一定位。")
            reading.items.append(sources.item(raw, i))
        except _ERRORS as exc:
            reading.unreadable.append(f"第 {i + 1} 项（{key or '未命名'}）{_message(exc)}")
    for i, raw in enumerate(document.get("unassigned", [])):
        try:
            issue = sources.diagnostic(Diagnostic.model_validate(raw))
            # Earlier unreadable diagnostics leave gaps in the original array.
            issue._position = i
            reading.unassigned.append(issue)
        except _ERRORS as exc:
            reading.unreadable.append("未定位到单项的诊断  " + _message(exc))
    return reading


def attach_results(service, owner, study, run):
    sources = _Sources(service, owner, study, run)
    for artifact in run.artifacts:
        if artifact.name.endswith(SUFFIX):
            try:
                artifact.science = _read(sources, artifact.name).summary()
            except _ERRORS as exc:
                artifact.view_error = _message(exc)


def read_results(service, owner, study, run_id, name, keys=None):
    from types import SimpleNamespace

    from grammosaic.research.code import CodeArtifact, read_run_fields

    catalog = read_run_fields(service, owner, study, run_id, "artifacts")
    run = SimpleNamespace(
        id=run_id, artifacts=[CodeArtifact.model_validate(a) for a in catalog["artifacts"]]
    )
    return _read(_Sources(service, owner, study, run), name, keys)


def result_source(service, owner, study, run_id, name, address):
    """Dereference an immutable member set in the original manifest, without echoing IDs."""
    if not name.endswith(SUFFIX) or not re.fullmatch(
        r"/(?:items/[0-9]+(?:/(?:relations|diagnostics)/[0-9]+)?|unassigned/[0-9]+)/source",
        address,
    ):
        raise InvalidInputError("请选择结果说明中的一个原件位置。")
    from grammosaic.research.code import calculation_input

    data, _ = calculation_input(service, owner, study, run_id, name)
    try:
        source = Part.model_validate(at_pointer(json.loads(data), address))
    except (ValueError, RecursionError) as exc:
        raise InvalidInputError("无法核对原件位置。") from exc
    return dict(
        run_id=source.run_id or run_id,
        artifact_name=source.file,
        row_indices=source.rows,
        pointer=source.pointer,
    )


def _link(part, alias, reading, address):
    if part.row_indices and len(part.row_indices) > 1:
        arguments = {"run_id": reading.run_id, "source_pointer": address}
        return {
            "role": part.role,
            "label": part.label,
            "records": len(part.row_indices),
            "original": part.artifact_name,
            "read": {"tool": "code.artifact", "arguments": {**arguments, "name": reading.name}},
            "mount": {
                "name": alias,
                "kind": "artifact",
                "artifact_name": reading.name,
                **arguments,
            },
        }
    return {
        "role": part.role,
        "label": part.label,
        "read": part.read(),
        "mount": {"name": alias, **part.mount()},
    }


def _target(reading, item):
    return {
        "kind": "code",
        "id": reading.run_id,
        "artifact_name": reading.name,
        "pointer": f"/items/{item.position}",
    }


def assistant_reading(reading, *, detailed):
    items = []
    for item in reading.items:
        arguments = {"run_id": reading.run_id, "name": reading.name, "result_keys": [item.key]}
        row = {
            "key": item.key,
            "label": item.label,
            "kind": item.kind,
            "record_target": _target(reading, item),
            "read": {"tool": "code.artifact", "arguments": arguments},
        }
        if detailed:
            row.update(
                item.model_dump(
                    exclude={"source", "relations", "position", "calculation_count"},
                    exclude_none=True,
                )
            )
            prefix = f"/items/{item.position}"
            row["diagnostics"] = [
                d.model_dump(exclude={"source"})
                | (
                    {
                        "evidence": _link(
                            d.source, f"issue_{i}", reading, f"{prefix}/diagnostics/{i}/source"
                        )
                    }
                    if d.source
                    else {}
                )
                for i, d in enumerate(item.diagnostics)
            ]
            row.update(
                calculation=item._calculation,
                original=_link(item.source, "original", reading, prefix + "/source")
                | {"sha256": item.source.sha256},
                relations=[
                    _link(r, f"related_{i}", reading, f"{prefix}/relations/{i}/source")
                    for i, r in enumerate(item.relations)
                ],
            )
        else:
            row.update(
                point_status=item.point_status,
                interval_status=item.interval_status,
                restrictions=[
                    issue.message for issue in item.diagnostics if issue.severity != "note"
                ],
            )
        items.append(row)
    return {
        "title": reading.title,
        "items": items,
        "unreadable": reading.unreadable,
        "unassigned_run_diagnostics": [
            d.model_dump(exclude={"source"})
            | (
                {
                    "evidence": _link(
                        d.source, f"warning_{i}", reading, f"/unassigned/{d._position}/source"
                    )
                }
                if d.source
                else {}
            )
            for i, d in enumerate(reading.unassigned)
        ],
    }


def _support(part):
    if part is None:
        return None
    return part.role, part.sha256, part.pointer, part.row_indices, part.label


def _diagnostics(item):
    return [(d.affects, d.severity, d.message, _support(d.source)) for d in item.diagnostics]


def _calculation_changed(before, after):
    if before is None or after is None:
        return None
    changed = {
        field: before[field + "_sha256"] != after[field + "_sha256"]
        for field in ("members", "weights", "contributions")
    }
    for field in ("statistic", "interval", "randomness"):
        changed[field] = (
            _canonical(before[field]) != _canonical(after[field])
            if before[field] is not None and after[field] is not None
            else None
        )
    return changed


def difference(previous, current):
    """Report changed declarations and values. A shared key does not prove comparability."""
    a, b = [{item.key: item for item in doc.items} for doc in (previous, current)]
    changes = []
    for key in b.keys() & a.keys():
        before, after = a[key], b[key]
        settings = {
            field: {"before": getattr(before, field), "after": getattr(after, field)}
            for field in (
                "kind",
                "target",
                "contrast",
                "focal",
                "reference",
                "weighting",
                "unit",
                "scope",
                "method",
                "interval_method",
                "point_status",
                "interval_status",
                "labels",
                "fields",
            )
            if getattr(before, field) != getattr(after, field)
        }
        values = {
            role: {"before": before.values.get(role), "after": after.values.get(role)}
            for role in sorted(before.values.keys() | after.values.keys())
            if before.values.get(role) != after.values.get(role)
            or (role in before.values) != (role in after.values)
        }

        def original_read(reading, item):
            return _link(item.source, "original", reading, f"/items/{item.position}/source")["read"]

        changes.append(
            {
                "key": key,
                "before_target": _target(previous, before),
                "after_target": _target(current, after),
                "values_changed": values,
                "definitions_changed": settings,
                "calculation_changed": _calculation_changed(
                    before._calculation, after._calculation
                ),
                "related_evidence_changed": list(map(_support, before.relations))
                != list(map(_support, after.relations)),
                "diagnostics_changed": _diagnostics(before) != _diagnostics(after),
                "citations_changed": before.references != after.references,
                "original": original_read(previous, before),
                "current": original_read(current, after),
            }
        )
    return {
        "shared": sorted(changes, key=lambda v: v["key"]),
        "added": sorted(b.keys() - a.keys()),
        "removed": sorted(a.keys() - b.keys()),
        "unreadable": previous.unreadable + current.unreadable,
        "scope": (
            "Aligned by declared key. Check target, reference, contribution and support "
            "before interpreting a difference. Calculation comparisons concern script evidence "
            "only. Weights include member keys. Null means insufficient evidence."
        ),
    }
