"""Reader tables for one owned edition. Never expand a citation to a whole study or run."""

import json
import re
import sys
from collections import defaultdict
from functools import lru_cache
from itertools import chain
from zlib import error as CompressionError

from grammosaic.errors import ConflictError, GrammosaicError, NotFoundError
from grammosaic.research import (
    code,
    code_handover,
    code_views,
    common_samples,
    study_audit,
)
from grammosaic.research.code_record_links import _positions
from grammosaic.research.comparison_binding import resolve_selection
from grammosaic.research.comparison_members import checked_units
from grammosaic.research.inquiry_graph import comparison_reading
from grammosaic.research.key_comparisons import ComparisonRef, select_key_comparison
from grammosaic.research.knowledge import store, tables
from grammosaic.research.knowledge.export import _SECRET
from grammosaic.research.quantity_readings import quantity_text
from grammosaic.research.report_content import located_parts
from grammosaic.research.report_contracts import ProgressReport
from grammosaic.research.report_evidence import part_targets
from grammosaic.research.sample_table import SampleSelection, tabulate
from grammosaic.storage.workspace import CodeRecordLinks

_STATUS = {
    "reported": "已报告", "unknown": "状态未定", "not_converged": "未收敛",
    "no_finite_estimate": "没有有限估计值", "not_estimable": "无法估计",
    "unsupported": "方法不支持", "unavailable": "无法取得", "not_requested": "未要求",
}
_AFFECTS = {
    "membership": "样本", "point": "点估计", "interval": "区间", "prediction": "预测",
    "calculation": "计算", "unknown": "影响待核对",
}
_LEVEL = {"note": "说明", "warning": "警告", "error": "错误"}
_FIELDS = {
    "point": "估计值", "lower": "区间下限", "upper": "区间上限", "se": "标准误",
    "numerator": "分子", "denominator": "分母", "count": "数量", "weight": "权重",
    "numerator_weight": "分子权重和", "denominator_weight": "分母权重和",
    "members": "成员数", "value": "原值", "unit_count": "计入数量",
    "fit_count": "拟合数量", "average_count": "平均所用数量",
}
# Captions, cells and issue messages are author-controlled text. Withhold the
# entire cell rather than leaving part of a URL, credential or command visible.
_CREDENTIAL = (
    r"password|passwd|api[_-]?key|secret|(?:access[_-]?|refresh[_-]?|auth[_-]?)?token\b"
    r"|authorization|cookie|private[_-]?key|密码|密钥|令牌"
)
_PRIVATE_FIELD = re.compile(_CREDENTIAL, re.I)
_PRIVATE = re.compile(
    r"://|localhost|\b(?:\d{1,3}\.){3}\d{1,3}\b|\[::1\]|"
    r"\.(?:local|internal|lan)\b|[a-z]:[\\/]|\\\\|"
    r"/(?:home|work|mnt|tmp|var|api|users|root|opt|etc|srv|private|run|usr|data)/|"
    r"(?<![\w/])(?:\.{0,2}|~)/[^/\s]+/|"
    rf"(?:{_CREDENTIAL})['\"]?\s*[:=：]|--(?:{_CREDENTIAL})\s+|"
    r"\bbearer\s+|\bbasic\s+[a-z0-9.+/=_-]{16,}|\x00|"
    r"\b(?:work|outputs|inputs|runtime|files|scripts)/[^/\s]+|:\d{2,5}/",
    re.I,
)
_MISSING = (GrammosaicError, OSError, KeyError, ValueError, IndexError, CompressionError)


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str) or _PRIVATE.search(value) or _SECRET.search(value.encode()):
        return "〔涉及地址或敏感内容，已略去〕"
    return value


def _values(values, labels=None, fields=None):
    def field(key):
        if labels and key in labels:
            return labels[key]
        for prefix, title in (("focal_", "比较组"), ("reference_", "参照组")):
            if key.startswith(prefix):
                key = key.removeprefix(prefix)
                return title + _FIELDS.get(key, key)
        return _FIELDS.get(key, key)

    readings = []
    for key, value in values.items():
        label = field(key)
        if any(_PRIVATE_FIELD.search(k) for k in (key, label, (fields or {}).get(key, ""))):
            readings.append("〔已略去〕")
        else:
            readings.append(f"{label} {_cell(value) if value is not None else '无读数'}")
    return "，".join(readings)


def _table(title, columns, rows):
    private = {i for i, field in enumerate(columns) if _PRIVATE_FIELD.search(field)}
    return {
        "title": _cell(title),
        "columns": [_cell(c) for c in columns],
        "rows": [
            ["〔已略去〕" if i in private else _cell(v) for i, v in enumerate(row)] for row in rows
        ],
    }


def _comparison(saved, load):
    source = saved.member_source
    if any(_PRIVATE_FIELD.search(column) for column in (
        source.event.column, source.assignment_column or "", *source.keys,
    )):
        raise ConflictError
    selection, _ = load(source.run_id, source.artifact_name)
    fields = {c: i for i, c in enumerate(selection.columns)}
    if len(fields) != len(selection.columns):
        raise ConflictError
    rows = dict(zip(selection.row_indices, selection.rows, strict=True))
    units = checked_units(saved, fields, rows)
    groups = {"focal": saved.focal.label}
    if saved.reference:
        groups["reference"] = saved.reference.label
    if saved.kind == "baseline_shift":
        groups.update(focal=saved.focal.label + "及总体", other="仅总体")
    for key, u in units.items():
        yield [*key, groups[u.group], u.value, "是" if u.value == source.event.value else "否",
               u.weight, u.assignment, u.index + 1]


def _members(ctx, target, population):
    read = target.sample_reading
    if not read:
        raise NotFoundError
    if read.audit:
        from grammosaic.research.sample_diagnosis import diagnose_sample
        from grammosaic.research.sample_filters import AuditQuery

        query = AuditQuery(sample_ref=target.id, audit=read.audit)
        selected = diagnose_sample(*ctx, query, mount=True)
        return ["语言条目", "社会条目", "候选", "共同可用", "不可用的列"], (
            [row["language_key"], row["society_key"], row["label"],
             "是" if row["usable"] else "否", "、".join(row["unavailable"])]
            for row in selected["rows"]
        )
    metric = read.metric
    if read.member_index is not None or metric in {
        "count", "members", "language_count", "society_count", "total_weight",
    }:
        metric = None
    query = SampleSelection(
        sample_ref=target.id, design=read.design, weighting=read.weighting,
        column_ids=read.axes, cell=read.cell, metric=metric, estimate=read.estimate,
    )
    query, comparison = resolve_selection(*ctx, query)
    if read.estimate:
        sample = common_samples.materialize(
            *ctx, target.id, weighting=read.weighting, estimate_query=query,
            comparison=comparison, mount=True,
        )
    else:
        sample = population(target.id, read.weighting)
    rows = sample["members"]
    axes = read.axes or ()
    if read.estimate:
        axes = read.estimate.contrast.column, read.estimate.outcome_id
        selected = set(sample["selection_parent_indices"])
        rows = sample.get("removed_members", rows)
        included = ((r["parent_index"], r, r.get("event")) for r in rows
                    if r["parent_index"] in selected)
    elif read.cell:
        _, hits, base = tabulate(sample["columns"], rows, query, expand=False)
        numerator = set(hits)
        included = ((i, rows[i], i in numerator) for i in (base if metric else hits))
    elif read.member_index is not None:
        included = [(read.member_index, rows[read.member_index], None)]
    else:
        if not set(axes).issubset(sample["columns"]):
            raise ConflictError
        included = ((i, row, None) for i, row in enumerate(rows))
    return [
        "语言条目", "社会条目", "组别", "计入分子", "权重",
        "母样本行号" if read.estimate else "样本行号", *axes,
    ], (
        [r.get("language_key"), r.get("society_key"),
         {"comparison": "比较组", "reference": "参照组"}.get(r.get("side")),
         {True: "是", False: "否"}.get(event), r.get("weight"), i + 1,
         *(r["values"][axis] for axis in axes)]
        for i, r, event in included
    )


def _candidates(screen, facts, load, title):
    """A screen binds the attempt list and its status field, not arbitrary CSV columns."""
    table, digest = load(screen.run_id, screen.artifact_name)
    if (
        digest != facts.sha256 or len(table.rows) != facts.rows
        or len(table.columns) != facts.columns
        or any(len(row) != facts.columns for row in table.rows)
    ):
        raise ConflictError
    selected = set(screen.selected_rows or ())
    if not selected.issubset(table.row_indices):
        raise ConflictError
    failure = screen.not_estimated
    columns = ["原表行号", "初选"]
    if failure:
        if table.columns.count(failure.column) != 1:
            raise ConflictError
        status = table.columns.index(failure.column)
        codes = set(failure.values)
        columns.extend(["无法估计", failure.column])
        if sum(row[status] in codes for row in table.rows) != facts.not_estimated:
            raise ConflictError

    def rows():
        for i, row in zip(table.row_indices, table.rows, strict=True):
            values = [i + 1, ("是" if i in selected else "否") if selected else "未标注"]
            if failure:
                values.extend(["是" if row[status] in codes else "否", row[status]])
            yield values

    return _table(title, columns, rows())


def _choice(session, study, target, where, load, gaps):
    address = study_audit.AuditRevision(subject_id=target.id, version=target.version)
    item = study_audit.read(session, study, "revisions", 0, 1, address).original
    if item.content.kind != "comparison":
        return []
    c = item.content
    title = f"{c.name}（第 {item.version} 版） · {where}"
    output = [_table(
        f"逐项比较 · {title}",
        ["方案", "位置", "目标", "比较条件", "限制", "比较理由", "问题版次"],
        [[case.label, "备选" if i else "基准", case.different_target or c.target,
          "，".join(case.changes.model_dump(exclude_none=True).values()),
          case.limitation, c.reason, item.compared_question_version]
         for i, case in enumerate(c.cases)],
    )]
    if choice := c.selection:
        output.append(_table(
            "选择依据与未选结果 · " + title, ["最初选择", "依据", "其他结果或尝试"],
            [[choice.focus, c.reason, choice.unselected or "本版未说明其他尝试的结果"]],
        ))
        if choice.screens:
            facts = item.selection_snapshot.tables if item.selection_snapshot else []
            if len(facts) != len(choice.screens):
                gaps.append([title, "候选表与成稿时的清单无法逐一对应"])
                return output
            output.append(_table(
                "候选范围 · " + title,
                ["候选表", "尝试单位", "候选总数", "初选行（从 1 起）", "无法估计的次数"],
                [[i + 1, screen.unit, facts[i].rows,
                  "、".join(str(r + 1) for r in screen.selected_rows or ()) or "未标注",
                  facts[i].not_estimated if screen.not_estimated else "未记录"]
                 for i, screen in enumerate(choice.screens)],
            ))
            for i, screen in enumerate(choice.screens):
                label = f"候选表 {i + 1} · {title}"
                try:
                    output.append(_candidates(screen, facts[i], load, label))
                except _MISSING:
                    gaps.append([label, "无法核实候选原表，仅列成稿时的汇总"])
    else:
        gaps.append([title, "本版未记录筛选与未选结果"])
    return output


def _coding(session, study, edition, targets, where):
    row = store.local(session, study.id, edition.id)
    if row.revision != edition.revision or row.series != edition.series:
        raise ConflictError
    if row.kind not in {"coding", "criterion"}:
        return
    data = row.payload
    if data.get("retention") == "locations":
        raise NotFoundError
    title = f"{edition.title}（第 {edition.revision} 版） · {where}"
    protocol = data.get("protocol") or {}
    rows = [
        ["判据", edition.criterion], ["说明", data.get("statement")],
        ["编码单位", protocol.get("unit")],
        ["依据", protocol.get("motivated_by")], ["可以比较的条件", protocol.get("comparable_when")],
        ["暂不判定的条件", protocol.get("undecided_when")],
        ["例外", "，".join(protocol.get("exceptions", []))], ["适用范围", edition.scope],
        ["待核对", edition.unresolved],
        ["成稿时的规则认可", "已认可" if edition.review.rule_accepted else "未登记认可"],
    ]
    if edition.row_count is not None:
        checked = len(edition.review.checked_rows)
        rows.append(["成稿时人工核读的行数", f"{checked}/{edition.row_count}"])
    yield _table("编码依据 · " + title, ["项目", "说明"], [r for r in rows if r[1]])
    fields = defaultdict(set)
    for target in targets:
        for i in target.row_indices or ():
            fields[i].add(target.column)
    if not fields:
        return
    table = data["table"]
    if not table or not edition.table_sha256 or edition.table_sha256 != table["sha256"]:
        raise ConflictError
    _, records = tables.table_data(session, row)
    adjustments = {tuple(v["key"]): v for v in table.get("adjustments", [])}
    detail = []
    for i in sorted(fields):
        key = tuple(records[i][k] for k in table["key"])
        change = adjustments.get(key)
        reason = "未记录单独调整理由"
        if change and (None in fields[i] or fields[i].intersection(change["values"])):
            reason = change["reason"]
        detail.append([
            i + 1, *key, "，".join(f"{k}={records[i][k]}" for k in sorted(fields[i] - {None})),
            reason,
        ])
    columns = ["行号", *table["key"], "所引字段", "调整理由"]
    yield _table("编码记录 · " + title, columns, detail)


def _science(science, positions):
    estimates, checks = [], []
    runs = {}
    for saved in science.results:
        if not (uses := [positions[p] for p in saved.uses if p in positions]):
            continue
        item = saved.item
        runs.setdefault(saved.run_id, len(runs) + 1)
        title = f"第 {len(estimates) + 1} 项（计算 {runs[saved.run_id]}） · {item.label}"
        estimates.append([
            "、".join(uses), title, item.target, item.scope, item.contrast, item.focal,
            item.reference, item.weighting,
            _values(item.values, item.labels, item.fields), item.unit, item.method,
            item.interval_method,
            _STATUS.get(item.point_status, "未注明"), _STATUS.get(item.interval_status, "未注明"),
            "、".join(str(i + 1) for i in item.source.row_indices or ()),
        ])
        for issue in item.diagnostics:
            checks.append([title, _AFFECTS.get(issue.affects, issue.affects),
                           _LEVEL.get(issue.severity, issue.severity), issue.message])
        if not item.diagnostics:
            checks.append([title, "", "", "本项未附诊断记录"])
    if not estimates:
        return
    for calc in science.calculations:
        if calc.run_id in runs:
            for issue in calc.unassigned:
                checks.append([
                    f"计算 {runs[calc.run_id]}（未定位到单项）",
                    _AFFECTS.get(issue.affects, issue.affects),
                    _LEVEL.get(issue.severity, issue.severity), issue.message,
                ])
    yield _table("计算详表", [
        "正文位置", "项目", "目标", "范围", "比较方向", "比较组", "参照组",
        "权重", "原始读数", "单位",
        "方法", "区间方法", "点估计状态", "区间状态", "原表行号",
    ], estimates)
    yield _table("计算诊断", ["项目", "影响", "程度", "记录"], checks)


def _chart(figure, plotted, label):
    table = plotted[figure["chart_data_key"]]
    if not table.get("sha256") or figure.get("chart_source_sha256") != table["sha256"]:
        raise ConflictError
    names = {}
    if fields := table.get("count_columns"):
        names = dict(zip(fields, ["核验分子", "核验分母"], strict=True))
    elif fields := table.get("member_columns"):
        names = dict(zip(fields, ["分子关联行数", "分母关联行数"], strict=True))
    if "chart_data_columns" in figure and (
        set(figure["chart_data_columns"]) | set(names) != set(table["columns"])
    ):
        raise ConflictError
    if any(len(row) != len(table["columns"]) for row in table["rows"]):
        raise ConflictError
    columns = [names.get(c, c) for c in table["columns"]]
    return _table(
        f"绘图所用数值 · {label}", ["原表行号", *columns],
        ([i + 1, *row] for i, row in zip(table["row_indices"], table["rows"], strict=True)),
    )


def _plot_links(run, chart, load, digest):
    """Reconstruct declared positions from the sealed CSV, including reordered mounts."""
    columns = {link.source_rows_column for link in chart.member_links}
    if not columns:
        return []
    if chart.source.run_id != run.id:
        # The edition has no frozen calculation declarations for a different plot run.
        raise ConflictError
    name = chart.source.artifact_name
    plot, verified = load(run.id, name)
    if verified != digest or not run.science_choices:
        raise ConflictError
    mounts = {item.name: item.provenance for item in run.resolved_files}
    links = []
    for use in run.science_choices.calculation_inputs or ():
        if use.output != name or use.source_rows_column not in columns:
            continue
        selection = (mounts.get(use.name, {}).get("selection") or {}).get("row_indices")
        # The original table reader checks each resulting row in one batch below.
        positions = _positions(
            chain([plot.columns], plot.rows), use.source_rows_column,
            len(selection) if selection else sys.maxsize, selection,
            set(use.row_indices) if use.row_indices else None,
        )
        links.append(CodeRecordLinks(
            run_id=run.id, output=name, mount=use.name, column=use.source_rows_column,
            positions=positions,
        ))
    return links


def _member_keys(binding, columns, rows, indices):
    """Only keys explicitly named on the saved binding, never auto-detected headers."""
    glottocode = binding.glottocode_column
    if isinstance(binding, code_views.ViewSource) and glottocode == "glottocode":
        # Older authored views persisted this default even if the author never set it.
        glottocode = None
    fields = [
        key for key in (
            binding.language_key_column, getattr(binding, "society_key_column", None), glottocode,
            getattr(binding, "key", None),
        ) if key
    ]
    if not fields:
        return ""
    if any(columns.count(k) != 1 or _PRIVATE_FIELD.search(k) for k in fields):
        raise ConflictError
    positions = {k: columns.index(k) for k in fields}
    return "\n".join(
        f"{i + 1}　" + json.dumps(
            {k: _cell(rows[i][j]) for k, j in positions.items()}, ensure_ascii=False,
        )
        for i in indices
    )


def _chart_members(ctx, figure, label, load, digests, access):
    manifest = figure.get("view_manifest")
    if not manifest:
        return
    frozen = code_views.CodeView.model_validate(manifest)
    if not (frozen.chart.member_links or frozen.chart.contributions or any(
        s.sample_members for m in frozen.selections for s in m.sources
    )):
        return
    if not ctx[0] or not figure.get("execution"):
        raise NotFoundError
    execution = dict(figure["execution"])
    execution.pop("inputs_reference", None)
    run = code.CodeRun.model_validate(execution)
    if run.id != figure["run_id"] or run.research_id != ctx[2] or run.status != "succeeded":
        raise ConflictError
    expected = dict(digests)
    for item in run.artifacts:
        key = run.id, item.name
        if expected.setdefault(key, item.sha256) != item.sha256:
            raise ConflictError
    for mounted in run.resolved_files:
        origin = mounted.provenance
        if access.restriction({**origin, "kind": mounted.kind}):
            raise ConflictError
        if mounted.kind == "artifact" and (item := origin.get("artifact")):
            key = origin["run_id"], item["name"]
            if expected.setdefault(key, item["sha256"]) != item["sha256"]:
                raise ConflictError
    if any(access.restriction(source) for source in run.source_refs):
        raise ConflictError
    name = figure["name"]
    raw, saved = code.calculation_input(*ctx, run.id, name)
    if saved.sha256 != figure["source_sha256"] or saved.sha256 != expected[run.id, name]:
        raise ConflictError
    original = code_views.CodeView.model_validate_json(raw)
    original.primary = frozen.primary
    chart = original.chart
    # Generated labels can contain the raw category, group or point key.
    if chart.member_links != frozen.chart.member_links or any(
        _PRIVATE_FIELD.search(field) for field in (chart.x, chart.group, chart.point_key) if field
    ):
        raise ConflictError
    identities = {
        s.run_id or run.id for m in original.selections for s in m.sources if s.sample_members
    }
    identities.add(original.chart.source.run_id or run.id)
    if spec := original.chart.contributions:
        identities.add(spec.run_id or run.id)
    if any(access.restriction({"run_id": other}) for other in identities - {run.id}):
        raise ConflictError
    observed = {}
    view = code_views._resolve_chart(
        *ctx, run, original, selection_digests=observed,
        record_links=_plot_links(run, frozen.chart, load, figure["chart_source_sha256"]),
    )
    plot = view.chart.source.run_id, view.chart.source.artifact_name
    marks = {m.id: code_views.chart_source_rows(view.chart, m) for m in view.selections}
    if (
        view.original_manifest() != manifest or marks != figure["chart_marks"]
        or observed[plot] != figure["chart_source_sha256"]
    ):
        raise ConflictError
    # The view reader batches by original table and checks owned uploads against
    # the exact file ID, filename and SHA from this edition's execution.
    members = [mark.model_copy(update={
        "sources": [s for s in mark.sources if s.sample_members],
    }) for mark in view.selections]
    tables = code_views._read_sources(
        *ctx, run, members, digests=observed, plot=(plot, view.columns, view.rows),
    )
    if any(isinstance(k, tuple) and expected.get(k) != v for k, v in observed.items()):
        raise ConflictError
    declared = {link.source_rows_column: link for link in original.chart.member_links}
    roles = {"numerator": "分子", "denominator": "完整分母", "excluded": "排除"}
    result = []
    for mark in members:
        for source in chain(mark.sources, view.empty_members.get(mark.id, ())):
            key = source.table_key()
            indices = getattr(source, "row_indices", ())
            field = getattr(source, "source_rows_column", None) or getattr(
                source, "derived_from", None
            )
            binding = declared.get(field, source)
            if (spec := view.chart.contributions) and key == (spec.run_id, spec.artifact_name):
                binding = spec
            identity = _member_keys(binding, *tables[key], indices) if indices else ""
            digest = observed.get(key)
            if not digest and not indices:
                if isinstance(key, tuple):
                    _, digest = load(*key)
                    if digest != expected.get(key):
                        raise ConflictError
                else:
                    # bind_records verified the upload header even for an all-empty link.
                    digest = key.sha256
                observed[key] = digest
            if not digest:
                raise ConflictError
            result.append([
                mark.label, "、".join(str(i + 1) for i in marks[mark.id]),
                roles.get(source.member_role, "成员"), source.member_group, source.member_unit,
                digest[:16], "、".join(str(i + 1) for i in indices) or "空集", identity,
            ])
    if result:
        yield _table(f"图中成员定位 · {label}", [
            "标记", "绘图表行号", "角色", "组别", "单位", "来源 SHA-256 前 16 位",
            "成员原表行号", "已声明的成员键（按行号）",
        ], result)


def sections(session, study, report: ProgressReport, *, service=None) -> list[dict]:
    """The caller authorizes the owned study and passes the stored published edition."""
    if (
        report.research_id != study.id or report.materials.research.id != study.id
        or report.publication != "published"
    ):
        raise NotFoundError
    m = report.materials
    evidence = {e.reference: e for e in m.evidence if e.research_id in (None, study.id)}
    references = {k: e.workbench_objects for k, e in evidence.items()}
    records = {r.id: r for r in m.records}
    ctx = service, study.owner_id, study.id
    if service:
        service.require_owner(session, study.owner_id, study.id)
    access = code_handover.Access(*ctx)
    digests = {
        (calc.run_id, name): digest
        for calc in m.science.calculations
        for name, digest in calc.artifacts.items()
    } if m.science else {}

    # Request-local and bounded. Repeated references often share a large population or CSV.
    @lru_cache(maxsize=1)
    def load(run, name):
        if not service or access.restriction({"run_id": run}):
            raise NotFoundError
        data, artifact = code.calculation_input(*ctx, run, name)
        if digests.get((run, name), artifact.sha256) != artifact.sha256:
            raise ConflictError
        return code.read_table_selection(name, None, data=data), artifact.sha256

    @lru_cache(maxsize=1)
    def population(identity, weighting):
        return common_samples.materialize(*ctx, identity, weighting=weighting)

    positions, details, gaps = {}, [], []
    targets, comparisons = {}, {}
    quantities, reasons, judgments = [], [], []
    knowledge = defaultdict(list)
    figures = {(a["run_id"], a["name"]): a for a in m.code_artifacts if a.get("run_id")}
    plotted = {
        a["chart_data_key"]: a["chart_data"] for a in figures.values() if a.get("chart_data")
    }
    citations = defaultdict(list)
    for citation in m.judgment_citations:
        citations[citation.claim_path].append(citation)

    for index, (path, part) in enumerate(located_parts(m.narrative or {}), 1):
        excerpt = _cell(part.get("text") or part.get("caption"))
        label = f"第 {index} 处" + (" · " + excerpt[:24] if excerpt else "")
        if path:
            positions[path] = label
        if part.get("kind") == "table":
            details.append(_table(f"作者详表 · {part['text']}", part["columns"], part["rows"]))
        if part.get("kind") == "artifact":
            figure = figures.get((part["run_id"], part["name"]), {})
            if figure.get("chart_data_key"):
                try:
                    details.append(_chart(figure, plotted, label))
                except _MISSING:
                    gaps.append([label, "无法核实成稿时的绘图数据"])
                else:
                    try:
                        details.extend(_chart_members(ctx, figure, label, load, digests, access))
                    except _MISSING:
                        gaps.append([label, "图中成员依赖受限或无法按原版核实，未列成员定位"])
        selected = list(part_targets(part, references))
        readings = [
            q for key in ("evidence_refs", "source_refs", "result_refs")
            for ref in part.get(key, ()) if ref in evidence
            for q in evidence[ref].quantities
        ]
        for cite in citations[path]:
            if not (record := records.get(cite.record_id)):
                gaps.append([label, "未保存所引判断"])
                continue
            use = cite.application(record)
            if not use and cite.question_id:
                gaps.append([label, "成稿时未保存此判断在所引问题下的对应决定"])
            judgments.append([
                label, record.title, "历史判断" if cite.use == "historical" else "当时的判断",
                use.question if use else None, use.reason if use else None,
                cite.scope_limit or (use.citation_limit if use else None),
            ])
            if any(u["record_id"] == record.id for u in part.get("judgment_uses", ())):
                selected.extend(record.evidence_objects)
                readings.extend(record.quantity_readings)
                for dep in record.material_dependencies:
                    reasons.append([label, record.title, dep.reason])
        for q in {q.model_dump_json(): q for q in readings}.values():
            try:
                text = quantity_text(q)
            except _MISSING:
                gaps.append([label, "所引数值的统计口径不完整"])
                continue
            if text:
                raw = {**(q.context.get("basis") or {}), **q.values}
                quantities.append([label, text, _values(raw)])
        for target in selected:
            if target.kind == "record" and (target.pointer or "").startswith("/key_comparisons/"):
                comparisons.setdefault((target.id, target.pointer), []).append(label)
            elif target.kind in {"common_sample", "knowledge", "inquiry"} or target.source_record:
                targets.setdefault(target.location_key(), (target, []))[1].append(label)

    if m.science:
        details.extend(_science(m.science, positions))
    if quantities:
        details.append(_table("引用读数", ["正文位置", "口径与解释", "原始读数"], quantities))
    if reasons:
        details.append(_table("材料选用理由", ["正文位置", "判断", "依据"], reasons))
    if judgments:
        details.append(_table(
            "判断的适用范围", ["正文位置", "判断", "用途", "问题", "理由", "范围限定"], judgments,
        ))
    rates = []
    for (identity, pointer), labels in comparisons.items():
        where = "、".join(dict.fromkeys(labels))
        try:
            ref = ComparisonRef(record_id=identity, comparison_index=int(pointer.split("/")[2]))
            saved = select_key_comparison(ref, records[identity])
        except _MISSING:
            gaps.append([where, "未保存所引比较"])
            continue
        rate = comparison_reading(ref.comparison_index, saved)
        for group in (rate.focal, rate.reference):
            if group:
                rates.append([
                    where, rate.outcome, rate.scope, group.label, rate.weighting or "计数",
                    group.numerator, group.denominator, group.rate,
                    rate.difference if group is rate.focal else None,
                    {"proportion": "单一比例", "baseline_shift": "与总体比较",
                     "group_contrast": "两组比较"}[saved.kind],
                ])
        source = saved.member_source
        if not source or not service:
            gaps.append([where, "未取得可逐条核对的比较成员表"])
            continue
        try:
            rows = _comparison(saved, load)
            details.append(_table(
                f"比较成员 · {where} · {rate.outcome}（{source.unit}）",
                [*source.keys, "组别", "观察值", "计入分子", "权重", "分配", "原表行号"], rows,
            ))
        except _MISSING:
            gaps.append([where, "比较成员原表无法核实，保留成稿时的汇总"])
    if rates:
        details.insert(0, _table("逐项比较", [
            "正文位置", "事件", "范围", "组别", "计权方式", "分子", "分母", "比例",
            "比较组减参照组", "类型",
        ], rates))
    for target, labels in targets.values():
        where = "、".join(dict.fromkeys(labels))
        if source := target.source_record:
            details.append(_table(
                f"原始观察定位 · {where}", ["列", "对象", "观察标识", "原始序号"],
                [[source.column_id, source.object_key, source.observation_id, source.ordinal]],
            ))
        elif target.kind == "knowledge":
            knowledge[target.id].append((target, labels))
        elif target.kind == "inquiry":
            try:
                details.extend(_choice(session, study, target, where, load, gaps))
            except _MISSING:
                gaps.append([where, "本版所引研究问题或比较无法按原版核实"])
        else:
            try:
                if not service:
                    raise NotFoundError
                columns, rows = _members(ctx, target, population)
                read = target.sample_reading
                kind = "核查选区" if read.audit else "样本成员"
                title = f"{kind} · {where} · {read.title(exact='/' in target.id)}"
                if read.cell:
                    title += " · " + "、".join(read.cell)
                details.append(_table(title, columns, rows))
            except _MISSING:
                gaps.append([where, "无法核实所引范围的成员，未改用其他样本"])
    covered = defaultdict(set)
    for edition in m.science.editions if m.science else ():
        if not (uses := [positions[p] for p in edition.passages if p in positions]):
            continue
        try:
            uses_here = set(uses)
            selected = [t for t, labels in knowledge.get(edition.id, ())
                        if not uses_here.isdisjoint(labels)]
            covered[edition.id].update(uses_here)
            details.extend(_coding(session, study, edition, selected, "、".join(uses)))
        except _MISSING:
            gaps.append(["、".join(uses), "未取得可核实的原版编码说明或所引行"])
    if any(set(labels) - covered[key]
           for key, targets in knowledge.items() for _, labels in targets):
        gaps.append(["编码与笔记", "部分所引版本没有成稿时的版本清单"])
    if not details and not gaps:
        gaps.append(["本版", "没有可单列的比较、读数、编码或详表"])
    if gaps:
        details.append(_table("未能随附的内容", ["位置", "说明"], gaps))
    return details
