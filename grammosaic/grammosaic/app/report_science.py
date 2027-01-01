"""Freeze an edition from precise original readings, indexed by their actual uses."""

import re
from collections import defaultdict
from html import escape

from grammosaic.research.code_results import SUFFIX, read_results
from grammosaic.research.key_comparisons import comparison_tables, select_key_comparison
from grammosaic.research.knowledge.report import freeze
from grammosaic.research.objects import RecordTarget
from grammosaic.research.report_content import (
    ReportCalculation,
    ReportContentError,
    ReportedItem,
    ReportScience,
    ReportWarning,
)
from grammosaic.research.source_locations import web_source


def _calculation(ctx, identity, cited):
    from grammosaic.research.code import read_run_fields
    from grammosaic.research.code_environment import describe

    input_fields = ("name", "sha256", "format", "kind", "rows")
    run = read_run_fields(
        *ctx, identity, "title", "language", array_fields={
            "resolved_files": {key: key for key in input_fields},
            "artifacts": {"name": "name", "sha256": "sha256"},
        },
    )
    execution = describe(*ctx, identity)
    invocation = execution["invocation"]
    inputs = [
        {k: f[k] for k in input_fields if f.get(k) is not None}
        for f in run["resolved_files"]
    ]
    inputs.extend(
        {"name": name, "kind": "value", "sha256": digest}
        for name, digest in invocation["values"].items()
    )
    # Command arguments may contain inline code or data. Keep their digest
    # here and leave the full argv and file manifest in the private run.
    project = invocation.get("project")
    project_info = {}
    if project:
        project_info = {
            "project_id": project["project_id"],
            "revision": project["revision"],
            "cwd": project["cwd"],
            "file_count": sum(v is not None for v in invocation["project_members"].values()),
        }
    return ReportCalculation(
        run_id=identity,
        title=run["title"],
        language=run["language"],
        script_sha256=invocation["entry_sha256"],
        scripts=invocation["helpers"],
        environment={
            "entry": invocation["entry"],
            **({"project": project_info} if project else {}),
            "version": execution["runtime"]["version"],
            "runtime_sha256": execution["environment"]["runtime_sha256"],
            "invocation_sha256": execution["environment"]["invocation_sha256"],
        },
        inputs=inputs,
        artifacts={a["name"]: a["sha256"] for a in run["artifacts"] if a["name"] in cited},
    )


def _locations(draft, materials):
    """No text matching. A reference to the whole run never selects all its estimates."""

    evidence = {e.reference: e for e in materials.evidence}
    records = {r.id: r for r in materials.records}
    uses = defaultdict(lambda: defaultdict(list))
    runs = defaultdict(set)
    editions = defaultdict(list)
    for path, part in draft.located_parts():
        refs = [
            *part.result_refs,
            *getattr(part, "evidence_refs", ()),
            *getattr(part, "source_refs", ()),
        ]
        targets = []
        for ref in dict.fromkeys(refs):
            selected = evidence[ref].workbench_objects if ref in evidence else []
            if ref in part.result_refs and not any(_item(t) for t in selected):
                raise ReportContentError(
                    f"{path}: result_refs requires a named code.artifact reading. Select the "
                    "result_keys you used or cite the specific results/items entry."
                )
            targets.extend(selected)
        for use in part.judgment_uses:
            if record := records.get(use.record_id):
                targets.extend(record.evidence_objects)
        for target in targets:
            if target.kind == "knowledge":
                editions[target.id].append(path)
            if target.kind == "input":
                # The exact mount stays on the passage's workbench object. An
                # output with the same filename does not become a cited result.
                runs.setdefault(target.id, set())
            if target.kind != "code":
                continue
            runs[target.id].add(target.artifact_name)
            if match := _item(target):
                locations = uses[target.id, target.artifact_name][int(match[1])]
                if path not in locations:
                    locations.append(path)
        if getattr(part, "kind", None) == "artifact":
            runs[part.run_id].add(part.name)
        for ref in part.comparison_refs:
            comparison = select_key_comparison(ref, records[ref.record_id])
            for identity, name in comparison_tables([comparison]):
                runs[identity].add(name)

    # A selected figure may point to points computed in another execution.
    for figure in materials.code_artifacts:
        if figure.get("chart_source_sha256"):
            source = figure["view_manifest"]["chart"]["source"]
            runs[source["run_id"]].add(source["artifact_name"])
    return uses, runs, editions


def _result_sources(item, runs):
    for source in [
        item.source,
        *item.relations,
        *(d.source for d in item.diagnostics if d.source),
    ]:
        runs[source.run_id].add(source.artifact_name)


def collect(service, owner, study, draft, materials):
    ctx = service, owner, study
    uses, runs, editions = _locations(draft, materials)

    results = []
    cautions = defaultdict(list)
    for (run, name), positions in uses.items():
        reading = read_results(*ctx, run, name)
        by_position = {i.position: i for i in reading.items}
        for position, paths in positions.items():
            if position not in by_position:
                raise ReportContentError(
                    f"{paths[0]}: the selected quantity cannot be read from {name}. "
                    "Inspect code.artifact and its unreadable items."
                )
            item = by_position[position]
            results.append(ReportedItem(manifest=name, run_id=run, item=item, uses=paths))
            _result_sources(item, runs)
        cautions[run].extend(
            ReportWarning(manifest=name, **issue.model_dump()) for issue in reading.unassigned
        )

    calculations = []
    for run, names in runs.items():
        entry = _calculation(ctx, run, names)
        entry.unassigned = cautions[run]
        calculations.append(entry)
    return ReportScience(
        results=results, calculations=calculations, editions=freeze(*ctx, editions)
    )


def project(draft, materials, original, suggestion, selected):
    """Reindex two sealed readings. Never rerun the program or refresh an old source."""
    uses, runs, editions = _locations(draft, materials)
    quantities, books, calculations = {}, {}, defaultdict(list)
    for snapshot, proposed in ((original, False), (suggestion, True)):
        if not snapshot:
            continue
        for result in snapshot.results:
            if any((path in selected) == proposed for path in result.uses):
                key = result.run_id, result.manifest, result.item.position
                quantities.setdefault(key, result.item)
        for book in snapshot.editions:
            for path in book.passages:
                if (path in selected) == proposed:
                    books[book.id, path] = book
        for entry in snapshot.calculations:
            calculations[entry.run_id].append(entry)

    results = []
    for (run, name), positions in uses.items():
        for position, paths in positions.items():
            item = quantities[run, name, position]
            results.append(ReportedItem(manifest=name, run_id=run, item=item, uses=paths))
            _result_sources(item, runs)
    frozen = []
    for run, names in runs.items():
        entries = calculations[run]
        artifacts = {k: v for entry in entries for k, v in entry.artifacts.items() if k in names}
        # Unassigned warnings concern a results manifest. A different manifest
        # from the same execution must not inherit those warnings.
        manifests = {name for identity, name in uses if identity == run}
        cautions = {
            issue.model_dump_json(): issue for entry in entries
            for issue in entry.unassigned if issue.manifest in manifests
        }
        frozen.append(entries[0].model_copy(update={
            "artifacts": artifacts, "unassigned": list(cautions.values()),
        }))
    readings = {}
    for identity, paths in editions.items():
        for path in dict.fromkeys(paths):
            book = books[identity, path]
            # A table can be unchanged while its checks and uses have changed.
            key = book.model_dump_json(exclude={"passages"})
            if key not in readings:
                readings[key] = book.model_copy(update={"passages": []})
            readings[key].passages.append(path)
    return ReportScience(results=results, calculations=frozen, editions=list(readings.values()))


def _item(target):
    if target.kind == "code" and (target.artifact_name or "").endswith(SUFFIX):
        return re.fullmatch(r"/items/(0|[1-9][0-9]*)", target.pointer or "")


_FIELDS = {
    "point": "估计值",
    "lower": "区间下限",
    "upper": "区间上限",
    "se": "标准误",
    "unit_count": "计入数量",
    "numerator": "分子",
    "denominator": "分母",
    "count": "数量",
    "weight": "权重",
    "rate": "比例",
    "p_value": "p 值",
}
_EFFECTS = {
    "interval": "区间",
    "point": "点估计",
    "prediction": "预测",
    "calculation": "计算",
    "membership": "样本",
    "unknown": "影响范围待核对",
}
_UNAVAILABLE = {
    "no_finite_estimate": "没有有限估计值",
    "not_converged": "估计未收敛",
    "not_estimable": "无法估计",
    "unknown": "状态未确定",
    "unsupported": "所用方法不提供区间",
    "unavailable": "区间无法取得",
}


def _issues(item):
    # A diagnostic-only failure already explains why no estimate was delivered.
    failure_only = item.kind == "diagnostic" and not item.values and any(
        d.affects == "calculation" and d.severity == "error" for d in item.diagnostics
    )
    if not failure_only:
        for label, state in (("点估计", item.point_status), ("区间", item.interval_status)):
            if state in _UNAVAILABLE:
                yield "qualification", f"{label}　{_UNAVAILABLE[state]}"
    for issue in item.diagnostics:
        style = "result-scope" if issue.severity == "note" else "qualification"
        yield style, _EFFECTS[issue.affects] + "　" + issue.message


def _location(part):
    return RecordTarget(
        kind="code",
        id=part.run_id,
        artifact_name=part.artifact_name,
        row_indices=part.row_indices,
        pointer=part.pointer or None,
    )


def _readings(item):
    """Preserve recorded strings and floating point round trips, including signed zeros."""
    for field, value in item.values.items():
        if value is not None and value != "":
            yield (item.labels or {}).get(field, _FIELDS.get(field, field)), value


def reading_text(item, *, include_values=True):
    values = "，".join(f"{key} {v}" for key, v in _readings(item)) if include_values else ""
    return "。".join(
        dict.fromkeys(
            s.rstrip("。")
            for s in (
                item.label,
                item.target,
                item.contrast,
                f"考察{item.focal}" if item.focal else None,
                f"参照为{item.reference}" if item.reference else None,
                f"权重规则为{item.weighting}" if item.weighting else None,
                values,
                item.unit,
                item.scope if include_values else None,
                item.method,
                item.interval_method,
            )
            if s
        )
    )


def _method_sources(references):
    if not references:
        return ""
    citations = []
    for source in references:
        url = source.url
        anchor = escape(source.citation)
        if web_source(url, None):
            anchor = f'<a href="{escape(url, quote=True)}">{anchor}</a>'
        citations.append(f"<li>{anchor} <span>{escape(source.supports)}</span></li>")
    return '<p class="method-heading">方法依据</p><ol>' + "".join(citations) + "</ol>"


def at_use(science, path, link):
    """Keep qualifications at the claim, with all exact readings available together."""
    if not science:
        return ""
    selected = [result for result in science.results if path in result.uses]
    if not selected:
        return ""
    first = selected[0].item
    same_scope = all(r.item.scope == first.scope for r in selected)
    same_sources = all(r.item.references == first.references for r in selected)
    context, parts = [], []
    if same_scope and first.scope:
        context.append(f'<p class="result-scope">{escape(first.scope)}</p>')
    # A single fit can supply many estimates. State a common qualification
    # once at the claim and keep each estimate linked to its own evidence.
    shared = set(_issues(first))
    for result in selected[1:]:
        shared.intersection_update(_issues(result.item))
    for style, message in dict.fromkeys(_issues(first)):
        if (style, message) in shared:
            context.append(f'<p class="{style}">{escape(message)}</p>')
    for result in selected:
        item = result.item
        target = RecordTarget(
            kind="code",
            id=result.run_id,
            artifact_name=result.manifest,
            pointer=f"/items/{item.position}",
        )
        label = escape(item.label or item.target) + "　" if len(selected) > 1 else ""
        if not same_scope and item.scope:
            context.append(f'<p class="result-scope">{label}{escape(item.scope)}</p>')
        for style, message in _issues(item):
            if (style, message) not in shared:
                context.append(f'<p class="{style}">{label}{escape(message)}</p>')
        parts.append('<div class="reading-entry">')
        parts.append(f"<p>{escape(reading_text(item, include_values=False))}</p>")
        values = [
            f"<li>{escape(key)} {escape(str(value))}</li>" for key, value in _readings(item)
        ]
        if values:
            parts.append('<ul class="reading-values">' + "".join(values) + "</ul>")
        parts.append(link(target, "查看估计与诊断") + link(_location(item.source), "查看计算原件"))
        if not same_sources:
            parts.append(_method_sources(item.references))
        parts.append("</div>")
    if same_sources:
        parts.append(_method_sources(first.references))
    title = "核对计算" if len(selected) == 1 else f"核对 {len(selected)} 项计算"
    if any(r.item.references for r in selected):
        title += "与方法依据"
    return (
        '<aside class="result-reading">' + "".join(context)
        + f'<details class="reading-check"><summary>{title}</summary>'
        + "".join(parts) + "</details></aside>"
    )


def calculation_list(science, link):
    if not science or not science.calculations:
        return ""
    parts = [
        '<section id="calculation-sources"><h2>计算与材料清单</h2>',
        "<p>文件按当次运行记录。可用 SHA-256 核对版本。列出输入表示当时可用，"
        "不代表每项都参加了计算。原件及脚本须在有权限的工作台中查看。</p>",
    ]
    for run in science.calculations:
        target = RecordTarget(kind="code", id=run.run_id)
        project = run.environment.get("project")
        source = "项目命令" if project else "脚本"
        parts.append(f"<h3>{escape(run.title)}{link(target, f'查看{source}和输入')}</h3>")
        for note in run.unassigned:
            parts.append(
                f'<p class="qualification">尚未定位到单项的诊断　{escape(note.message)}</p>'
            )
        if project:
            entries = [
                ("项目版本", project["project_id"], project["revision"]),
                ("项目命令", f"目录 {project['cwd']}，可用文件 {project['file_count']} 份",
                 run.script_sha256),
            ]
        else:
            entries = [("入口脚本", run.environment["entry"] or run.language, run.script_sha256)]
        entries.extend([
            ("执行环境", run.environment["version"], run.environment["runtime_sha256"]),
            ("运行记录", run.language, run.environment["invocation_sha256"]),
        ])
        entries.extend(("脚本版本", key, revision) for key, revision in run.scripts.items())
        entries.extend(("输入", item["name"], item["sha256"]) for item in run.inputs)
        entries.extend(("产出", key, sha) for key, sha in run.artifacts.items())
        parts.append(f"<details><summary>核对{source}、输入及产出</summary><dl>")
        for label, name, ref in entries:
            parts.append(f"<dt>{label}　{escape(name)}</dt><dd><code>{escape(ref)}</code></dd>")
        parts.append("</dl></details>")
    return "".join(parts) + "</section>"


def cited_values(claim, evidence, records, link, linked):
    """The same local proof for a cited mark and its use via a frozen judgment."""
    from grammosaic.research.quantity_readings import quantity_text

    notes = {}
    origins = set()
    readings = [
        q
        for ref in getattr(claim, "evidence_refs", ())
        for q in getattr(evidence.get(ref), "quantities", ())
    ]
    readings.extend(
        q
        for use in claim.judgment_uses
        for q in getattr(records.get(use.record_id), "quantity_readings", ())
    )
    for q in readings:
        text = quantity_text(q)
        if not text or not q.context.get("target"):
            continue
        target = RecordTarget.model_validate(q.context["target"])
        label = {
            "plotted_value": "对应图中选区",
            "sample_rate": "交叉表原格",
            "sample_contrast":"组间比较与贡献",
            "table_cell": "原表单元格",
            "coding_contrast": "编码与样本比较",
        }[q.kind]
        address = target.model_dump_json(exclude_none=True)
        original = q.context.get("original", {})
        key = address
        if q.kind == "plotted_value" and all(
            original.get(k) for k in ("run_id", "artifact_name", "sha256", "row_indices", "column")
        ):
            # A mark and its selected members can cite the very same reading.
            # Group the note only. The two original click destinations must survive.
            key = q.model_dump_json(exclude={
                "reference": True, "context": {"target": {"member_focus"}},
            })
            origins.add((
                original["run_id"], original["sha256"],
                original["artifact_name"], original["column"],
            ))
        else:
            origins.add(None)
        links = notes.setdefault((key, text), {})
        if address not in linked:
            links[address] = (target, label)
    if not notes:
        return ""
    lines = []
    if len(origins) == 1 and None not in origins:
        _, _, name, column = origins.pop()
        lines.append(f"<p>数值取自 {escape(name)} 的「{escape(column)}」列。</p>")
    for (_, text), links in notes.items():
        if links:
            first, *others = links.values()
            line = link(*first, reading=text) + "".join(link(*item) for item in others)
        else:
            line = escape(text)
        lines.append(f"<p>{line}</p>")
    return (
        '<details class="quantity-sources"><summary>核对数值和范围</summary>'
        + "".join(lines)
        + "</details>"
    )
