"""Saved progress reports from research records and original numerical readers."""

import re
from datetime import UTC, datetime
from html import escape, unescape
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends
from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, field_validator
from sqlalchemy import JSON, and_, func, or_, select
from sqlalchemy import text as sql_text

from grammosaic.app.accounts.types import User
from grammosaic.app.relationships.assistance import PUBLISHED_RESULT_STATUSES
from grammosaic.app.relationships.contracts import JobOut, PlanOut
from grammosaic.app.relationships.service import published_result_matches
from grammosaic.app.report_narrative import (
    NARRATIVE_STYLE,
    ReportDraft,
    ReportEvidence,
    method_summary,
    render_narrative,
    report_source_issues,
)
from grammosaic.app.storage import (
    ReceiptRecord,
    RelationshipJobRow,
    RelationshipResultRow,
    ReportRow,
    TaskRow,
)
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.modeling.methods.additive_contracts import ResultView
from grammosaic.research.delegations import ResearchDelegation
from grammosaic.research.memory_contracts import MemoryBinding, MemoryEntry
from grammosaic.research.objects import (
    Material,
    MaterialExclusion,
    ResearchRequirement,
    ResultDiscussion,
    WorkspacePlan,
)

PROSE = MarkdownIt("commonmark", {"html": False}).enable("table")


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str | None = None


class ReportSummary(BaseModel):
    id: str
    research_id: str
    plan_id: str | None
    title: str
    created_at: str
    authored_for_delegation_id: str | None = None
    final_for_delegation_id: str | None = None
    publication: Literal["snapshot", "draft", "published"] | None = None
    request_id: int | None = None
    final_review_limitations: list[str] = Field(default_factory=list)

    @field_validator("final_review_limitations", mode="before")
    @classmethod
    def saved_review_limitations(cls, value):
        return value or []


class ReportRequirement(ResearchRequirement):
    # A report freezes guidance content and retains its exact shared-record link.
    # Earlier saved reports may have no explicit directory reference.
    record_id: str | None = None


class ReportResearch(BaseModel):
    id: str
    title: str
    question: str
    notes: str
    version: int
    bag: list[Material]
    requirements: list[ReportRequirement] = Field(default_factory=list)
    exclusions: list[MaterialExclusion] = Field(default_factory=list)


class ReportAnalysis(BaseModel):
    plan: PlanOut
    jobs: list[JobOut]


class ReportMaterials(BaseModel):
    research: ReportResearch
    plans: list[WorkspacePlan]
    analyses: list[ReportAnalysis]
    records: list[MemoryEntry]
    review_limitations: list[str] = Field(default_factory=list)
    delegations: list[ResearchDelegation]
    results: list[ResultDiscussion] = Field(default_factory=list)
    result_views: list[ResultView] = Field(default_factory=list)
    code_artifacts: list[dict] = Field(default_factory=list)
    # Saved prose is a document, not a command to regenerate figures. Keep its
    # original content readable independently of the current authoring schema.
    narrative: dict[str, JsonValue] | None = None
    evidence: list[ReportEvidence] = Field(default_factory=list)
    closure_record_id: str | None = None
    fulfilled_result_ids: list[str] = Field(default_factory=list)

    @field_validator("narrative", mode="before")
    @classmethod
    def document_content(cls, value):
        return value.model_dump(mode="json") if isinstance(value, ReportDraft) else value


class ProgressReport(ReportSummary):
    html: str
    materials: ReportMaterials
    _checked_caption_changes: dict | None = PrivateAttr(default=None)


class ReportPreview(ReportSummary):
    html: str


class ReportDiscussion(ReportSummary):
    narrative: dict[str, JsonValue] | None = None
    results: list[ResultDiscussion] = Field(default_factory=list)
    records: list[MemoryEntry] = Field(default_factory=list)
    closure_record_id: str | None = None


class ReportReading(ReportDiscussion):
    html: str


def _report_projection(model):
    fields = list(model.model_fields)
    paths = [
        f"$.materials.{field}"
        if field in {"narrative", "results", "records", "closure_record_id"}
        else f"$.{field}"
        for field in fields
    ]
    return fields, func.json_extract(ReportRow.payload, *paths, type_=JSON)


def visible_report():
    """Select published editions and legacy reports with no marker of interim work."""
    publication = ReportRow.payload["publication"].as_string()
    narrative_kind = func.json_type(ReportRow.payload, "$.materials.narrative")
    title = func.coalesce(ReportRow.payload["title"].as_string(), "")
    return or_(
        publication == "published",
        and_(
            publication.is_(None),
            or_(
                ReportRow.payload["final_for_delegation_id"].as_string().is_not(None),
                and_(
                    ReportRow.payload["authored_for_delegation_id"].as_string().is_(None),
                    func.coalesce(narrative_kind, "") != "null",
                    or_(narrative_kind.is_not(None), ~title.endswith(" · 研究进度报告")),
                ),
            ),
        ),
    )


def list_reports(researches, owner, research_id, *, include_drafts=True):
    fields, projection = _report_projection(ReportSummary)
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        query = select(projection).where(ReportRow.research_id == research_id)
        rows = session.scalars(query if include_drafts else query.where(visible_report()))
        values = [ReportSummary.model_validate(dict(zip(fields, row, strict=True))) for row in rows]
    return sorted(values, key=lambda item: (item.created_at, item.id), reverse=True)


def read_report(researches, owner, research_id, report_id):
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        return ProgressReport.model_validate(row.payload)


def read_report_preview(
    researches,
    owner,
    research_id,
    report_id,
    *,
    discussion=False,
    include_html=True,
    include_drafts=False,
):
    """Read original prose and identities without loading the materials snapshot."""
    model = (ReportReading if include_html else ReportDiscussion) if discussion else ReportPreview
    fields, projection = _report_projection(model)
    with researches.database.session() as session:
        researches.owned(session, owner, research_id)
        query = select(projection).where(
            ReportRow.id == report_id, ReportRow.research_id == research_id
        )
        row = session.scalar(query if include_drafts else query.where(visible_report()))
        if row is None:
            raise NotFoundError("研究中找不到这份报告。")
        value = dict(zip(fields, row, strict=True))
        if discussion:
            for field in ("results", "records"):
                if value[field] is None:
                    value[field] = []
        return model.model_validate(value)


def text(value):
    return escape("未记录" if value is None else str(value))


def number(value):
    return format(value, ".4g")


def table(headers, rows):
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{text(header)}</th>" for header in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join(f"<td>{text(cell)}</td>" for cell in row) + "</tr>" for row in rows
        )
        + "</tbody></table>"
    )


def direction(definition, terms):
    term = next(item for item in terms if item["variable_id"] == definition["variable_id"])
    name = term.get("label") or term["variable_id"]
    if definition["kind"] == "category_comparison":
        levels = {
            level["code_id"]: level.get("label") or level["code_id"] for level in term["levels"]
        }
        numerator, denominator = definition["numerator_code_id"], definition["denominator_code_id"]
        return (
            f"{name}：{levels[numerator]}（{numerator}）相对 {levels[denominator]}（{denominator}）"
        )
    return f"{name}：增加 {number(definition['original_delta'])} {definition['unit']}"


def _predictive_figure_summary(value):
    return {
        "kind": value.kind,
        "draw_count": value.draw_count,
        "groups": [
            {
                "dimension": group.dimension,
                "event_fraction": group.event_fraction.model_dump(mode="json", exclude={"draws"}),
            }
            for group in value.groups
            if group.dimension == "overall"
        ],
        "checks": [
            check.model_dump(mode="json", exclude={"statistic": {"draws"}})
            for check in value.checks
        ],
    }


def _render_predictive(review, summary):
    name = {"prior": "先验预测检查", "posterior": "后验预测检查"}[review.kind]
    if review.status != "complete":
        return f"<p>{name}：无已保存检查。</p>"
    value = review.value
    status = {"probabilities_only": "仅概率分布", "replicated_data_check": "包含复制数据检查"}[
        value.status
    ]
    components = "、".join(
        {"fixed": "固定效应", "phylogeny": "谱系", "space": "空间", "family": "语系"}[part]
        for part in value.components
    )
    parts = [
        f"<h4>{name}：{status}</h4>",
        f"<p>{value.language_count} 种语言，{value.draw_count} 次联合抽样；"
        f"{'完整模型' if value.model_scope == 'full_model' else '部分模型'}：{components}。</p>",
    ]
    from grammosaic.app.report_figures import render_predictive_figure

    parts.append(render_predictive_figure(summary))
    parts.append(
        "<p>"
        + (
            "固定原观察设计，由所列模型组件的联合先验在看到Y之前每语言生成一次响应。"
            if review.kind == "prior"
            else (
                "固定原观察设计，条件于本次拟合已估计的依赖效应每语言复制一次响应；不验证新组泛化。"
            )
        )
        + "社会类别和Area按原语言内贡献权重分组，贡献权重和不是记录条数或ESS。</p>"
    )
    parts.append("<p>预测摘要用于检查模型与观察的相容性；预测尾比例不是经过校准的 p 值。</p>")
    if value.warnings:
        parts.append("<p>检查限制：" + text("；".join(value.warnings)) + "</p>")
    parts.append(
        f"<p>随机种子：{value.seed}；每语言先平均完整线性预测量，"
        "再转为概率并生成一次 Bernoulli 复制观察。</p>"
    )
    return "".join(parts)


def _generic_predictive_notice(warning):
    """Identify known structural PPC reading guidance, leaving other risks visible."""
    if warning == (
        "The relationship model uses one shared probability "
        "and one Bernoulli outcome per language; "
        "society rows retain membership, not independent outcomes."
    ):
        return True
    if warning == "Predictive tail fractions are descriptive, not calibrated p-values.":
        return True
    overlap_suffix = (
        " groups overlap in languages; "
        "do not treat group rates as independent or sum language counts."
    )
    if warning.endswith(overlap_suffix):
        group = warning.removesuffix(overlap_suffix)
        if group == "society_area:" or group.startswith("nominal_x:"):
            return True
    return False


def predictive_section(
    relationships,
    owner,
    research_id,
    input_job,
    input_id,
    kind,
    run=None,
    *,
    warnings=None,
    saved_checks=None,
    include_html=True,
    verified_result=None,
):
    progress = run.get("predictive") if run else None
    if progress and progress[kind] in {"running", "failed", "stopped"}:
        name = {"prior": "先验", "posterior": "后验"}[kind]
        state = {"running": "执行中", "failed": "失败", "stopped": "已停止"}[progress[kind]]
        reason = progress["errors"].get(kind, "")
        if warnings is not None and progress[kind] in {"failed", "stopped"}:
            warnings.append(f"{name}预测检查：{state}。{reason}")
        return f"<p>{name}预测检查：{state}。{text(reason)}</p>" if include_html else ""
    args = [owner, research_id, input_job, input_id, kind]
    if kind == "posterior":
        args += [run["result_handle"], run["content_result_id"]]
    review = relationships.predictive_review(
        *args, **({"verified_result": verified_result} if verified_result is not None else {})
    )
    if warnings is not None and review.status == "complete":
        name = {"prior": "先验预测检查", "posterior": "后验预测检查"}[kind]
        warnings.extend(
            f"{name}：{warning}"
            for warning in review.value.warnings
            if not _generic_predictive_notice(warning)
        )
    if not include_html:
        return ""
    summary = None
    if review.status == "complete":
        summary = _predictive_figure_summary(review.value)
        if saved_checks is not None:
            saved_checks[kind] = summary
    return _render_predictive(review, summary)


def render_decomposition(value):
    decomposition = value["family_decomposition"]
    labels = {
        "within_family": "语系内部",
        "between_family": "语系之间",
        "between_minus_within": "组间减组内",
    }
    levels = {
        level["code_id"]: level["label"]
        for term in value["input"]["terms"]
        if term["variable_id"] == decomposition["focal_variable_id"]
        for level in term.get("levels", [])
    }
    parts = [
        "<h3>结果：组间—组内分解</h3>",
        "<p>组间关系描述语系平均组成，组内关系描述语言相对本语系的偏离。"
        "组间减组内不是两个具体语系的关系差。各估计层次在相应变量图中分别阅读；"
        "层间差来自同一联合抽样，区间跨零不证明关系相同。"
        "概率差若使用不同增量，不能直接据其大小比较两层关系。</p>",
        "<details><summary>组间／组内原始系数（log-odds）</summary>",
        "<p>类别原始系数各层分别零和；单个系数不是类别发生概率。区间为逐项95%等尾后验区间。</p>",
        table(
            ["原始系数", "层次", "中位数", "95% 区间"],
            [
                (
                    levels.get(item["code_id"], item["code_id"] or item["parameter"]),
                    labels[item["estimand"]],
                    item["posterior"]["median"],
                    f"[{item['posterior']['q025']}, {item['posterior']['q975']}]",
                )
                for item in value["parameters"]
                if item["estimand"] in ("within_family", "between_family")
            ],
        ),
        "</details>",
        "<details><summary>分解对比的原 log-odds 数值与观察支持</summary>",
        table(
            ["方向／原单位增量", "层次", "中位数", "95% 区间", "观察支持"],
            [
                (
                    (levels[item["from_code_id"]] + " → " + levels[item["to_code_id"]])
                    if item["from_code_id"] is not None
                    else f"{item['original_delta']} {item['unit']}",
                    labels[item["estimand"]],
                    item["log_odds"]["median"],
                    f"[{item['log_odds']['q025']}, {item['log_odds']['q975']}]",
                    item["information_reason"] or "设计支持",
                )
                for item in decomposition["contrasts"]
            ],
        ),
        "</details>",
    ]
    return "".join(parts)


def render_probabilities(availability):
    """Explain the saved probability product; variable figures own its numeric display."""
    parts = ["<h3>样本参照概率与概率差</h3>"]
    if availability["status"] != "complete":
        return "".join(parts) + "<p>" + text(availability["reason"]) + "</p>"
    value = availability["result"]
    sampling = value.get("provenance", {}).get("sampling", {})
    draw_description = (
        f"复用保存的全部 {value['draws']} 次联合后验抽样。"
        if sampling.get("selection") == "all_saved_draws"
        else f"{value['draws']} 次联合抽样。"
    )
    parts += [
        "<p>"
        + draw_description
        + (f"抽样种子：{value['seed']}。" if "seed" in value else "")
        + "以最终纳入语言等权为参照；保留其他 X 与原模型已纳入的背景，"
        "先语言内平均线性预测量，再转概率。区间为逐点95%等尾后验区间；关联不表示因果。"
        "类别结构、连续曲线及联合后验概率差按变量展开，不以边际区间相减。</p>",
    ]
    for item in value.get("unavailable", []):
        parts.append("<p>" + text(item.get("reason", item)) + "</p>")
    for curve in value["continuous"]:
        label = {
            "overall": "整体关系",
            "within_family": "语系内部",
            "between_family": "语系之间",
        }[curve.get("estimand", "overall")]
        parts.append(
            "<p>"
            + text(curve["variable_id"])
            + "："
            + label
            + "概率曲线；"
            + text(curve.get("fixed_conditions") or "保留原模型背景")
            + "。</p>"
        )
        if curve.get("unavailable_reason"):
            parts.append("<p>概率曲线不可用：" + text(curve["unavailable_reason"]) + "</p>")
        if curve["difference"] is None:
            parts.append("<p>连续概率差未生成：" + text(curve["difference_reason"]) + "</p>")
    parts.append("<p>概率输出限制：" + text("；".join(value["limitations"])) + "</p>")
    return "".join(parts)


def render_result(result, checks, *, include_probability_overview=True):
    value = result["value"]
    original = value["input"]
    spec = original["specification"]
    sample, outcome, terms = original["sample"], original["outcome"], original["terms"]
    parts = [
        "<h3>数据与实际样本</h3>",
        f"<p>最终纳入 {sample['languages']} 种语言、{sample['contributions']} 条社会贡献记录。"
        f"范围内原始配对 {sample['original_pairs']} 条；"
        f"宽表 {sample['wide_rows']} 行，候选 {sample['candidate_rows']} 行。"
        "每语言一次二值观察；社会行并非独立语言样本。</p>",
        f"<p>Y：{text(outcome['name'])}（{text(outcome['variable_id'])}）；事件 = "
        f"{text(outcome['event']['label'] or outcome['event']['code_id'])}"
        f"（{text(outcome['event']['code_id'])}），互补 = "
        f"{text(outcome['complement']['label'] or outcome['complement']['code_id'])}"
        f"（{text(outcome['complement']['code_id'])}）。</p>",
        "<details><summary>方法、原设定与资料来源</summary>",
        f"<p>原样本计数中，非空社会对应的贡献为 {sample['societies']} 条；"
        "该字段统计贡献记录，独立社会数需按社会身份去重统计，两者可能相等。</p>",
        "<h3>方法与原设定</h3>",
        "<p>贝叶斯加性二值关系模型；每语言一个 Bernoulli 观察，"
        "语言内社会的线性预测量等权平均。"
        + text(method_summary(spec))
        + "对比条件为其他预测变量与已纳入的依赖效应保持固定。</p>",
    ]
    rows = []
    for term in terms:
        prior = term["prior"]
        kind = {"nominal": "名义类别", "ordinal": "有序类别", "continuous": "连续变量"}[
            term["kind"]
        ]
        if term["kind"] == "continuous":
            rule = term["resolved_scale"]
            representation = (
                f"参照 {rule['reference']}；增量 {rule['amount']} {rule['original_unit']}"
            )
            prior_text = f"正态：均值 {prior['center']}，标准差 {prior['sd']}"
        else:
            representation = "类别效应和为零；" + "、".join(
                str(level.get("label") or level["code_id"]) for level in term["levels"]
            )
            if term.get("ordered_code_ids"):
                representation += "；保存顺序：" + " → ".join(term["ordered_code_ids"])
            prior_text = f"对称中心化高斯；成对对数优势比标准差 {prior['pairwise_log_odds_sd']}"
        rows.append(
            (
                term.get("label") or term["variable_id"],
                term["variable_id"],
                kind,
                representation,
                prior_text,
            )
        )
    parts.append(table(["预测变量", "变量编码", "类型", "表示与尺度", "先验"], rows))
    intercept = spec["intercept_prior"]
    parts.append(
        f"<p>截距先验：正态分布，均值 {intercept['center']}，标准差 {intercept['sd']}。</p>"
    )
    scope = spec["scope"]
    parts.append(
        table(
            ["原纳入范围", "保存的选择"],
            [
                (
                    "语系根",
                    "全部" if scope["family_roots"] is None else "、".join(scope["family_roots"]),
                ),
                (
                    "社会地区",
                    "全部" if scope["society_areas"] is None else "、".join(scope["society_areas"]),
                ),
            ],
        )
    )
    parameters = spec["parameters"]
    dependence_rows = []
    phylogeny = parameters["phylogeny"]
    spatial = parameters["spatial"]
    if phylogeny is None:
        dependence_rows.append(("谱系 BM", "未启用"))
    else:
        dependence_rows.append(
            ("谱系尺度阈值 / 尾概率", f"{phylogeny['sigma']} / {phylogeny['probability']}")
        )
    if spatial is None:
        dependence_rows.append(("社会空间 SPDE", "未启用"))
    else:
        dependence_rows.extend(
            [
                (
                    "空间范围阈值（km）/ 尾概率",
                    f"{spatial['range_km']} / {spatial['range_probability']}",
                ),
                ("空间尺度阈值 / 尾概率", f"{spatial['sigma']} / {spatial['sigma_probability']}"),
                ("球面网格参数", spatial["mesh_globe"]),
            ]
        )
    family = spec.get("family_heterogeneity")
    if family:
        for label, prior in (
            ("语系基线", family["intercept_prior"]),
            ("语系关系变化", family["coefficient"]["prior"] if family["coefficient"] else None),
        ):
            if prior:
                dependence_rows.append(
                    (label + "尺度阈值 / 尾概率", f"{prior['sigma']} / {prior['probability']}")
                )
    decomposition = spec.get("family_decomposition")
    if decomposition:
        prior = decomposition["between_prior"]
        dependence_rows.append(
            (
                "组间关系先验",
                f"正态：均值 {prior['center']}，标准差 {prior['sd']}"
                if "sd" in prior
                else f"对称中心化高斯；成对对数优势比标准差 {prior['pairwise_log_odds_sd']}",
            )
        )
    parts.append(table(["依赖项设置", "原值"], dependence_rows))
    parts += [
        "<h3>资料来源</h3>",
        table(
            ["测量", "变量代码", "数据库", "来源版本"],
            [
                (item["name"], item["variable_id"], item["database"], item["source_version"])
                for item in original["measurements"]
            ],
        ),
        "</details>",
    ]
    diagnostics = value["diagnostics"]
    parts += [
        "<h3>计算检查与近似信息量</h3>",
        f"<p>保存的数值状态：{'通过' if diagnostics['ok'] else '未通过'}；"
        f"权重核验：{'通过' if diagnostics['backend_weights_verified'] else '未通过'}。"
        "</p>",
        "<details><summary>原计算检查记录</summary>"
        f"<p>模式状态码 {text(diagnostics['mode_status'])}</p></details>",
        "".join(checks),
        "<p>先验敏感性分析是否完成，以本报告中的实际方案和比较记录为准。</p>",
    ]
    if diagnostics["warnings"]:
        parts.append("<p>数值警告：" + text("；".join(diagnostics["warnings"])) + "</p>")
    loo = value["loo"]
    if loo["status"] == "complete":
        summary = loo["result"]
        parts += [
            "<h4>语言级 PSIS-LOO</h4>",
            f"<p>LOOIC {number(summary['looic'])}；ELPD {number(summary['elpd_loo'])}；"
            f"高或非有限 Pareto k：{summary['bad_pareto_k_count']}。</p>",
            "<details><summary>LOO 精确数值、抽样与阈值</summary>",
            table(
                ["检查量", "保存值"],
                [
                    (label, summary[key])
                    for label, key in (
                        ("LOOIC", "looic"),
                        ("ELPD", "elpd_loo"),
                        ("有效预测复杂度", "p_loo"),
                        ("语言数", "observations"),
                        ("抽样数", "draws"),
                        ("随机种子", "seed"),
                        ("Pareto k 阈值", "pareto_k_threshold"),
                        ("高或非有限 Pareto k 数", "bad_pareto_k_count"),
                        ("非有限 Pareto k 数", "nonfinite_pareto_k_count"),
                        ("ELPD 蒙特卡洛标准误", "mcse_elpd_loo"),
                    )
                ],
            ),
            "</details>",
            "<p>留一近似："
            + (
                "通过 Pareto k 检查"
                if summary["reliable"]
                else "受高或非有限 Pareto k 限制，不能仅按评分选择结论"
            )
            + "。语言级留一预测不等于新语系预测或因果验证。</p>",
        ]
    else:
        parts.append("<p>语言级 PSIS-LOO：" + text(loo.get("reason") or "没有已保存结果") + "</p>")
    parts += [
        "<h3>限制与未完成事项</h3><ul>"
        + "".join(f"<li>{text(item['message'])}</li>" for item in original["limitations"])
        + "</ul>",
    ]
    if include_probability_overview:
        parts.append(render_probabilities(value["category_probabilities"]))
    if value.get("family_decomposition"):
        parts.append(render_decomposition(value))
    from grammosaic.app.report_figures import render_figure

    probability = value["category_probabilities"]
    product = (
        probability["result"]
        if include_probability_overview and probability["status"] == "complete"
        else None
    )
    decomposition = value.get("family_decomposition")
    ess = value.get("ess", {})
    has_ess = ess.get("version") == "conditional-local-contrast-ess-v1"
    parts.append(
        "<h3>按变量阅读结果</h3><p>展开一种变量，查看类别整体结构、原保存区间与确切方向。"
        "优势比不是概率差，关联不表示因果；区间校准尚未建立。</p>"
    )
    for term in terms:
        variable = term["variable_id"]
        name = next(
            item["name"] for item in original["measurements"] if item["variable_id"] == variable
        )
        parts.append(
            '<details class="result-variable"><summary>'
            + text(name)
            + "（"
            + text(variable)
            + "）</summary>"
        )
        selections = []
        if product:
            if any(item["variable_id"] == variable for item in product["categories"]):
                selections.append(("probability", "overall"))
            if any(item["variable_id"] == variable for item in product["differences"]):
                selections.append(("probability_difference", "overall"))
            for curve in product["continuous"]:
                if curve["variable_id"] != variable or curve.get("unavailable_reason"):
                    continue
                level = curve.get("estimand", "overall")
                selections.append(("probability", level))
                if curve["difference"] is not None:
                    selections.append(("probability_difference", level))
        if any(item["definition"]["variable_id"] == variable for item in value["contrasts"]):
            selections.append(("relationship", "overall"))
        if decomposition and decomposition["focal_variable_id"] == variable:
            for level in ("within_family", "between_family", "between_minus_within"):
                if any(item["estimand"] == level for item in decomposition["contrasts"]):
                    selections.append(("relationship", level))
        if not selections:
            parts.append("<p>此变量没有已保存的图形估计。</p>")
        for kind, level in dict.fromkeys(selections):
            parts.append(
                render_figure(
                    result,
                    dict(
                        result_handle=result["id"], variable_id=variable, kind=kind, estimand=level
                    ),
                )
            )
        if has_ess:
            estimates = [
                item for item in ess["estimates"] if item["definition"]["variable_id"] == variable
            ]
            parts += [
                "<details><summary>此变量的近似 ESS 与不可用原因</summary>",
                table(
                    ["对比", "近似 ESS / 不可用原因"],
                    [
                        (
                            direction(item["definition"], terms),
                            item["ess"]
                            if item["status"] == "available"
                            else item["reason"]["message"],
                        )
                        for item in estimates
                    ],
                ),
                "</details>",
            ]
        parts.append("</details>")
    if has_ess:
        parts += [
            "<p>近似 ESS 是固定依赖参数与局部线性化条件下的对比信息量等效估计，"
            "不是单一有效语言数，也不是 MCMC ESS。</p>",
            "<p>" + text("；".join(ess["limitations"])) + "</p>",
        ]
    else:
        parts.append("<p>此结果未提供已完成的近似 ESS。</p>")
    return "".join(parts)


def _cited_result_job(session, research_id, binding):
    result = session.get(RelationshipResultRow, binding.analysis_result)
    run = session.get(RelationshipJobRow, result.run_id) if result else None
    if (
        run is None
        or run.research_id != research_id
        or run.plan_id != binding.analysis_plan
        or not published_result_matches(run, result)
        or run.binding["plan"]["revision"] != binding.analysis_revision
        or run.binding["plan"]["specification"]["version"] != binding.analysis_contract
        or result.payload.get("input_job_id") != binding.analysis_input_job
        or result.payload.get("input_id") != binding.analysis_input_id
        or result.payload.get("content_result_id") != binding.analysis_content_result_id
    ):
        raise ConflictError("报告引用了本次研究之外的结果或已改变的原身份。")
    return run


def collect_materials(
    researches,
    relationships,
    owner,
    research_id,
    plan_id=None,
    *,
    delegation_id=None,
    cited_bindings=(),
    cited_record_ids=(),
    cited_only=False,
):
    from grammosaic.research.records import read_records
    from grammosaic.research.workspace import output

    with researches.database.session() as session:
        record = researches.owned(session, owner, research_id)
        research = output(record)
        research["requirements"] = [
            {**item, "record_id": f"requirement:{item['id']}:{item['version']}"}
            for item in research["requirements"]
            if item.get("status", "active") == "active"
        ]
        records = read_records(session, record)
        delegation = None
        delegated_tasks = set()
        if delegation_id is not None:
            from grammosaic.research.delegations import find

            delegation = find(record, delegation_id)
            if delegation["deliverable"] != "research":
                raise ConflictError("这项委托不是研究报告委托。")
            delegated_tasks = {
                row.id
                for row in session.scalars(
                    select(TaskRow).where(TaskRow.research_id == research_id)
                )
                if row.payload.get("delegation_id") == delegation_id
            }
    plans = research["plans"]
    selected_plan_ids = (
        (
            {target["id"] for target in delegation["targets"] if target["kind"] == "plan"}
            | ({delegation["plan"]["id"]} if delegation.get("plan") else set())
        )
        if delegation is not None
        else set()
        if cited_only
        else {plan_id}
        if plan_id is not None
        else None
    )
    if selected_plan_ids is not None:
        plans = [plan for plan in plans if plan["id"] in selected_plan_ids]
        if not plans and selected_plan_ids:
            raise NotFoundError("研究中找不到选中的方案。")
    if delegation is not None:
        research = {
            **research,
            "question": delegation["request"],
        }
    analyses = [
        ReportAnalysis(
            plan=plan,
            jobs=relationships.jobs(owner, research_id, plan["id"]),
        )
        for plan in (relationships.plans(owner, research_id) if not cited_only else [])
        if selected_plan_ids is None
        or (plan.get("workspace_plan") or {}).get("id") in selected_plan_ids
        or any(current["analysis_plan_id"] == plan["id"] for current in plans)
    ]
    if cited_bindings:
        # Report reuse is read authority, independent of the plans this delegation
        # may edit. Add only exact original results actually cited in this turn.
        selected = {analysis.plan.id for analysis in analyses}
        extra = {}
        with researches.database.session() as session:
            researches.owned(session, owner, research_id)
            for binding in cited_bindings:
                if binding.analysis_plan in selected or binding.analysis_result is None:
                    continue
                run = _cited_result_job(session, research_id, binding)
                saved = run.binding["plan"]
                original = saved.get("workspace_plan")
                if delegation is not None and (not original or not original["variables"]):
                    raise ConflictError("解释引用了本次委托材料范围之外的原结果。")
                key = (run.plan_id, binding.analysis_revision)
                if key not in extra:
                    extra[key] = ReportAnalysis(plan=saved, jobs=[])
                if run.id not in {job.id for job in extra[key].jobs}:
                    extra[key].jobs.append(JobOut.model_validate(run.payload))
        analyses.extend(extra.values())
        for analysis in extra.values():
            original = analysis.plan.workspace_plan
            if original is not None and original.id not in {plan["id"] for plan in plans}:
                plans.append(original.model_dump(mode="json"))
    analysis_ids = {analysis.plan.id for analysis in analyses}
    records = [
        item
        for item in records
        if item.id in cited_record_ids
        or not cited_only
        and item.status != "superseded"
        and (item.content is not None or item.kind == "researcher_note")
        and (
            selected_plan_ids is None
            or (
                all(
                    binding.analysis_plan in analysis_ids
                    for binding in item.bindings
                    if binding.analysis_plan is not None
                )
                and (
                    delegation is None
                    or item.source_task in delegated_tasks
                    or any(binding.analysis_plan in analysis_ids for binding in item.bindings)
                )
            )
        )
    ]
    return ReportMaterials(
        research=ReportResearch.model_validate(
            {
                **research,
                "bag": [
                    next(item for item in research["materials"] if item["id"] == identity)
                    for identity in research["bag"]
                ],
            }
        ),
        plans=plans,
        analyses=analyses,
        records=records,
        delegations=[
            value
            for value in research.get("delegations", [])
            if not cited_only
            and (
                value["id"] == delegation_id
                if delegation_id is not None
                else selected_plan_ids is None
                or value["plan"] is not None
                and value["plan"]["id"] in selected_plan_ids
            )
        ],
    )


def review_reason_text(reason):
    if reason.startswith("Awaiting upstream judgment check: "):
        return "这项解释取决于一条正在核对的研究判断。"
    if reason.startswith("Changed basis requires judgment check: "):
        return "原判断所依赖的依据发生变化，尚待核对其影响。"
    if reason.startswith("Judgment check pending for record "):
        return "已有检查仍待定，尚缺决定性信息。"
    if reason.startswith("Original frozen scope unknown: "):
        return "原判断的依据或适用条件记录不完整，需要核实。"
    if reason == "The judgment contains unresolved evidence references.":
        return "原判断引用的依据尚未找到或核实。"
    if reason.startswith("Explicit supporting record ") and reason.endswith(
        " is unavailable or needs review."
    ):
        return "原判断明确依赖的记录无法读取或仍待核实，需要重新检查。"
    return reason


def impact_reason_text(reason):
    if reason.startswith("Saved adopted reading exported to code "):
        return "代码分析实际采用的材料含义发生变化，需要核对对本判断的影响。"
    if reason.startswith("Frozen adopted input used by preparation "):
        return "原准备实际采用的材料发生变化，需要核对对本判断的影响。"
    return {
        "Explicit supporting record is unavailable.": "原判断明确依赖的记录无法读取。",
        "Explicit supporting record was revised or withdrawn.": (
            "原判断明确依赖的判断已修订或撤回。"
        ),
        "Explicit supporting record was withdrawn.": "原判断明确依赖的判断已撤回。",
        "Explicit supporting record needs review.": "原判断明确依赖的判断仍待核实。",
        "Explicit supporting judgment requires this check.": (
            "上游判断尚有未完成的检查，需要核对对本判断的影响。"
        ),
    }.get(reason, reason)


def render_records(records, *, summary_only=False, heading="研究记录与解释"):
    embedded_checks = {
        check.record_id
        for entry in records
        if entry.record_type == "finding"
        and entry.status != "superseded"
        and entry.action != "retire"
        for check in entry.judgment_checks
    }
    records = [
        entry
        for entry in records
        if not (
            entry.id in embedded_checks
            and entry.record_type == "reason"
            and entry.judgment_review is not None
            and entry.concern is None
            and entry.closure_review is None
            and not entry.motivates
            and not entry.research_question
            and not entry.qualification
            and not entry.limitations
        )
    ]
    parts = ["<h2>" + text(heading) + "</h2>"]
    for retired, heading in ((False, "已保存记录"), (True, "不再采用的解释与理由")):
        selected = [item for item in records if (item.action == "retire") == retired]
        if not selected:
            continue
        parts.append(f"<h3>{heading}</h3>")
        for item in selected:
            parts.append('<section class="research-record">')
            if item.judgment_kind:
                label = {
                    "hypothesis": "待检验解释",
                    "observation": "资料／计算发现",
                    "interpretation": "研究解释",
                }[item.judgment_kind]
                parts.append("<p>" + label + "</p>")
            if item.research_question:
                parts.append("<p>研究问题：" + text(item.research_question) + "</p>")
            parts.append(
                PROSE.render(
                    (item.summary or item.content or item.text)
                    if summary_only
                    else (item.content or item.text)
                )
            )
            if item.status == "needs_review":
                parts.append("<p><strong>待核实：原判断或所依赖的依据需要重新检查。</strong></p>")
                represented = (
                    {
                        "Changed basis requires judgment check: " + impact.trigger_record_id
                        for impact in item.pending_impacts
                    }
                    | {
                        f"Explicit supporting record {impact.trigger_record_id} "
                        "is unavailable or needs review."
                        for impact in item.pending_impacts
                    }
                    | {
                        f"Judgment check pending for record {trigger}."
                        for check in item.judgment_checks
                        if check.judgment_review.outcome == "pending"
                        for trigger in check.judgment_review.trigger_record_ids
                    }
                )
                for reason in dict.fromkeys(
                    review_reason_text(reason)
                    for reason in item.review_reasons
                    if reason not in represented
                ):
                    parts.append("<p>" + text(reason) + "</p>")
            if item.qualification:
                label = "记录中的判断适用范围：" if summary_only else "限定："
                parts.append("<p>" + label + text(item.qualification) + "</p>")
            if item.limitations:
                parts.append("<p>原分析限制：" + text("；".join(item.limitations)) + "</p>")
            if item.reconsider_when:
                parts.append("<p>何时重新评估：" + text(item.reconsider_when) + "</p>")
            checks = [check.judgment_review for check in item.judgment_checks]
            if (
                item.record_type != "finding"
                and item.judgment_review is not None
                and item.judgment_review not in checks
            ):
                checks.append(item.judgment_review)
            for review in checks:
                disposition = {
                    "retain": "保留原判断",
                    "revise": "修订判断",
                    "withdraw": "撤回判断",
                    "coexist": "条件并存",
                    "pending": "仍待检查",
                }[review.outcome]
                parts.append("<p>检查处置：" + disposition + "</p>")
                parts.append("<p>检查理由：" + text(review.reason) + "</p>")
            for reason in dict.fromkeys(
                impact_reason_text(impact.reason) for impact in item.pending_impacts
            ):
                parts.append("<p>尚待核对的依据变化：" + text(reason) + "</p>")
            if item.concern is not None:
                concern = item.concern
                label = {
                    "open": "待处理",
                    "addressed": "已处理",
                    "unavailable": "暂无法解决",
                    "not_applicable": "已不适用",
                }[concern.status]
                parts.extend(
                    [
                        "<h3>研究疑点 · " + label + "</h3>",
                        "<p>" + text(concern.question) + "</p>",
                        "<p>" + text(concern.why_it_matters) + "</p>",
                        "<p>对结论的影响：" + text(concern.conclusion_impact) + "</p>",
                        "<p>" + text(concern.next_step_or_reason) + "</p>",
                    ]
                )
                if concern.expected_answer_change:
                    parts.append(
                        "<p>检查结果可能改变什么：" + text(concern.expected_answer_change) + "</p>"
                    )
            if item.closure_review is not None:
                parts.append(render_closure_review(item))
            parts.append("</section>")
    if not records:
        parts.append("<p>尚无单独保存的研究解释。</p>")
    return "".join(parts)


def render_closure_review(entry):
    review = entry.closure_review
    label = {
        "supported": "当前证据支持的回答",
        "evidence_limited": "证据有限的回答",
        "incomplete": "尚未完成的研究",
    }[review.outcome]
    parts = ["<h2>" + label + "</h2>"]
    if entry.status != "active" or entry.action == "retire":
        parts.append("<p>这项结束判断需要重新审视。</p>")
    parts.extend(["<p>" + text(review.answer) + "</p>", "<p>" + text(review.stop_reason) + "</p>"])
    if review.remaining_uncertainties:
        parts.append("<h3>尚存的不确定性</h3><ul>")
        parts.extend("<li>" + text(value) + "</li>" for value in review.remaining_uncertainties)
        parts.append("</ul>")
    return "".join(parts)


def closure_record(records, identity, *, complete):
    """Validate a declared review's identity/state, not the scientific sufficiency of its prose."""
    if identity is None:
        if complete:
            raise InvalidInputError(
                "Save the scientific closure_review with research.record.save, then supply "
                "closure_record_id for final delivery. Use complete=false for an interim report."
            )
        return None
    entry = next((item for item in records if item.id == identity), None)
    if entry is None or entry.closure_review is None:
        raise InvalidInputError(
            "closure_record_id must name a saved review in this research delegation."
        )
    if (
        entry.status == "superseded"
        or entry.action == "retire"
        or (complete and entry.status != "active")
    ):
        raise InvalidInputError(
            "The scientific closure review or its supporting records need review. "
            "Read and correct the affected judgment before using it for delivery."
        )
    if complete and entry.closure_review.outcome == "incomplete":
        raise InvalidInputError(
            "An incomplete scientific review cannot complete the research. "
            "Save an interim report with complete=false and retain the actual block or stop."
        )
    return entry


def _closure_delivery_basis(research, records, review, plan_ids):
    from grammosaic.assistant.tasks.reviewers import record_stamp

    return {
        "records": record_stamp(
            research.payload,
            [item.model_dump(mode="json") for item in records],
            review.model_dump(mode="json"),
        ),
        "scopes": [
            {
                "id": plan["id"],
                "definition": plan.get("definition"),
                "scope": plan.get("scope"),
                "variables": [
                    {key: value.get(key) for key in ("id", "measurement", "scope")}
                    for value in plan.get("variables", [])
                ],
            }
            for plan in research.payload.get("plans", [])
            if plan["id"] in plan_ids
        ],
    }


def _progress_intro(research, plans, title, created):
    sections = [
        f'<h1>{escape(title)}</h1><p class="report-meta">生成时间：{escape(created)}</p>',
        "<h2>研究问题</h2><p>" + text(research["question"]) + "</p>",
        "<h3>研究笔记</h3>" + PROSE.render(research["notes"]) if research["notes"] else "",
        "<p>结果按各自原输入呈现，与当前方案的修改分开记录。</p>",
    ]
    if research["requirements"]:
        sections.append(
            "<h2>持续研究要求</h2><ul>"
            + "".join("<li>" + text(item["text"]) + "</li>" for item in research["requirements"])
            + "</ul>"
        )
    for plan in plans:
        sections += [
            "<h2>当前方案：" + escape(plan["title"]) + "</h2>",
            "<p>方案问题：" + text(plan.get("question", "")) + "</p>",
        ]
        definition = plan["definition"]
        selected_y = definition["y_id"] or "尚未选择"
        selected_x = [term["variable_id"] for term in definition["terms"]]
        selected_codes = (
            "；".join(f"{code} → {event}" for code, event in definition["y_codes"].items())
            or "尚未选择"
        )
        sections += [
            table(
                ["当前方案角色", "保存的选择"],
                [
                    ("语言侧 Y", selected_y),
                    ("Y 事件编码", selected_codes),
                    ("解释变量 X", "、".join(selected_x) or "尚未选择"),
                    (
                        "设计状态",
                        "已保存采用内容，未定项保留；实际执行情况见下文",
                    ),
                ],
            )
        ]
        if not plan.get("analysis_plan_id"):
            sections.append(
                "<p>当前方案尚未绑定分析规格；当前采用内容尚未执行。已有分析在下文按原条件列出。"
                "</p>"
            )

    return sections


def render_report(materials, relationships, owner, *, plan_id=None, report_id=None):
    materials = materials.model_copy(update={"results": [], "result_views": []})
    # Rendering is a new operation and uses the current figure contract. Reading
    # a saved report never rerenders it or discards its original author text.
    narrative = ReportDraft.model_validate(materials.narrative) if materials.narrative else None
    research = materials.research.model_dump(mode="json")
    research_id = research["id"]
    plans = [plan.model_dump(mode="json") for plan in materials.plans]
    created = datetime.now(UTC).isoformat()
    title = narrative.title if narrative is not None else research["title"] + " · 研究进度报告"
    sections = _progress_intro(research, plans, title, created) if narrative is None else []
    count = 0

    scientific_sections = []
    predictive_warnings = list(materials.review_limitations)
    predictive_figures = {}
    seen = set()
    results = {}
    for analysis in materials.analyses:
        original = analysis.plan.workspace_plan
        jobs = [job.model_dump(mode="json") for job in analysis.jobs]
        if narrative is None:
            sections.append(
                "<h2>已保存分析：" + text(original.title if original else "已保存方案") + "</h2>"
            )
            if original is not None:
                sections.append("<p>当前分析问题：" + text(original.question) + "</p>")
            sections += [
                "<h3>执行进度</h3>",
                table(
                    ["任务", "原修订", "状态", "失败说明"],
                    [
                        (
                            "模型后处理"
                            if job["kind"] == "run" and job["result_handle"]
                            else {
                                "input": "构建输入",
                                "run": "模型拟合",
                                "inclusion": "独立纳入分析",
                            }[job["kind"]],
                            job["revision"],
                            {
                                "queued": "排队",
                                "running": "执行中",
                                "ready": "已准备",
                                "succeeded": "完成",
                                "failed": "失败",
                                "stopped": "已停止",
                                "interrupted": "已中断",
                            }[job["status"]],
                            job.get("error") or "—",
                        )
                        for job in jobs
                    ],
                ),
            ]
        has_result = False
        for job in jobs:
            if job["kind"] != "run" or job["status"] not in PUBLISHED_RESULT_STATUSES:
                continue
            if job["status"] != "succeeded" and not job.get("result_handle"):
                continue
            binding = (job.get("result_handle"), job.get("input_id"), job.get("content_result_id"))
            if not all(binding):
                raise ValueError("已完成任务缺少原结果身份。")
            has_result = True
            if binding in seen:
                continue
            seen.add(binding)
            result = relationships.result(owner, research_id, *binding)
            materials.results.append(
                ResultDiscussion(
                    kind="result",
                    result_handle=binding[0],
                    input_id=binding[1],
                    content_result_id=binding[2],
                )
            )
            materials.result_views.append(ResultView.model_validate(result["value"]))
            results[binding[0]] = result
            saved_checks = {} if narrative is not None else None
            checks = [
                predictive_section(
                    relationships,
                    owner,
                    research_id,
                    result["input_job_id"],
                    binding[1],
                    kind,
                    job,
                    warnings=predictive_warnings,
                    saved_checks=saved_checks,
                    verified_result=result,
                )
                for kind in ("prior", "posterior")
            ]
            if saved_checks is not None:
                predictive_figures[binding[0]] = saved_checks
            count += 1
            frozen_plan = PlanOut.model_validate(result["plan"])
            adopted = frozen_plan.workspace_plan
            result_section = [
                f'<h3 id="report-result-{count}">分析 {count} · '
                + text(adopted.title if adopted else "已保存分析")
                + f" · 原修订 {frozen_plan.revision}：已保存拟合</h3>",
            ]
            if adopted is not None:
                snapshot = adopted.model_dump(mode="json")
                result_section.append("<p>原分析问题：" + text(adopted.question) + "</p>")
                result_section.extend(
                    "<p>选择理由：" + text(item["reason"]) + "</p>"
                    for item in snapshot["choice_reasons"]
                )
                current = next((plan for plan in plans if plan["id"] == adopted.id), None)
                if (
                    not result["current_specification_matches"]
                    or current is not None
                    and any(
                        current[key] != snapshot[key]
                        for key in ("question", "objective", "variables", "definition")
                    )
                ):
                    result_section.append("<p>当前方案已修改。此拟合使用原修订的设置和材料。</p>")
            if job["status"] != "succeeded":
                postprocessing = {
                    "running": "执行中",
                    "failed": "失败",
                    "stopped": "已停止",
                    "interrupted": "已中断",
                }[job["status"]]
                error = " " + text(job["error"]) if job.get("error") else ""
                result_section.append(f"<p>拟合已保存，后处理：{postprocessing}。{error}</p>")
            result_section.append(
                render_result(result, checks, include_probability_overview=narrative is None)
            )
            if narrative is None:
                sections.extend(result_section)
            else:
                heading, *body = result_section
                scientific_sections.extend([
                    '<details class="report-analysis-detail"><summary>'
                    + heading.split(">", 1)[1].removesuffix("</h3>")
                    + f'</summary><div id="report-result-{count}">',
                    *body,
                    '</div></details>',
                ])
        if not has_result:
            if narrative is None and original is not None:
                sections.extend(
                    "<p>当前选择理由：" + text(item.reason) + "</p>"
                    for item in original.choice_reasons
                )
            for job in jobs:
                if job["kind"] == "input" and job["status"] == "ready" and job.get("input_id"):
                    run = next(
                        (
                            item
                            for item in reversed(jobs)
                            if item["kind"] == "run" and item.get("input_job_id") == job["id"]
                        ),
                        None,
                    )
                    prior = predictive_section(
                        relationships,
                        owner,
                        research_id,
                        job["id"],
                        job["input_id"],
                        "prior",
                        run,
                        warnings=predictive_warnings,
                        include_html=narrative is None,
                    )
                    if narrative is None:
                        sections.append(prior)
            if narrative is None:
                sections.append(
                    "<p>这项分析尚无已完成的模型结果，不能报告后验关联或有效样本量。</p>"
                )
    if narrative is None:
        sections.append(render_records(materials.records))
        outstanding = [value for value in materials.delegations if value.status != "completed"]
        if outstanding:
            sections.append("<h2>尚未交付的工作</h2>")
            sections.append(
                table(
                    ["原请求", "状态", "实际反馈"],
                    [(value.request, value.status, value.feedback) for value in outstanding],
                )
            )
        sections += [
            "<h2>完成情况与限制</h2>",
            f"<p>本报告包含 {count} 份实际完成的原结果。"
            + ("" if count else "这是部分进度报告，尚无可报告的模型结果。")
            + "</p>",
        ]
    else:
        sections = [
            render_narrative(
                materials,
                results,
                created,
                "".join(scientific_sections),
                warnings=predictive_warnings,
                predictive_figures=predictive_figures,
            )
        ]
    html = (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><title>'
        + escape(title)
        + "</title><style>body{max-width:960px;margin:2rem auto;"
        "padding:1rem;font:16px/1.65 system-ui;color:#333333;overflow-wrap:anywhere}"
        "h1{font-size:1.5rem;line-height:1.45;margin:0 0 1rem}"
        "h2{font-size:1.2rem;margin-top:2rem}h3{font-size:1.05rem}"
        ".report-meta{font-size:.85rem;color:#666666}"
        ".research-record{border-top:1px solid #dddddd;padding:1rem 0}"
        ".research-record h2{font-size:1.1rem;margin-top:.75rem}"
        ".research-record h3,.research-record h4{font-size:1rem;margin:.9rem 0 .4rem}"
        "table{border-collapse:collapse;width:100%;margin:1rem 0}"
        "td,th{border:1px solid #ccc;padding:.5rem;text-align:left}"
        "details{margin:1rem 0}svg{max-width:100%}dt{font-weight:600}"
        "dd{margin-bottom:.6rem;overflow-wrap:anywhere}"
        "dl{border-left:2px solid #ddd;padding-left:1rem}"
        "li{margin-bottom:.5rem}"
        + (NARRATIVE_STYLE if materials.narrative is not None else "")
        + "</style></head><body>"
        + "".join(sections)
        + "</body></html>"
    )
    return ProgressReport(
        id=report_id or str(uuid4()),
        research_id=research_id,
        plan_id=plan_id,
        title=title,
        html=html,
        created_at=created,
        materials=materials,
    )


def _check_report_artifacts(researches, owner, research_id, materials, session):
    from grammosaic.app.code_reports import validate_current_artifacts
    from grammosaic.app.report_narrative import ReportContentError

    selections = (
        (item["run_id"], item["name"])
        for item in materials.code_artifacts
        if "run_id" in item
    )
    try:
        validate_current_artifacts(
            researches, owner, research_id, selections, evidence=materials.evidence, session=session
        )
    except ReportContentError as error:
        raise InvalidInputError(str(error)) from error


def _check_report_sources(materials):
    draft = ReportDraft.model_validate(materials.narrative)
    issues = report_source_issues(draft, materials.evidence)
    if issues:
        locations = ", ".join(dict.fromkeys(issue["claim_path"] for issue in issues))
        raise InvalidInputError(
            f"Resolve the source citations at {locations} before publishing. "
            "Read the saved draft and attach the exact saved reading in source_refs, "
            "or revise the claim and its basis to reflect its actual support. "
            "Save and review the corrected draft before publishing."
        )


def finalize_saved_report(
    researches, owner, research_id, report_id, *, delegation_id, task_context, closure_record_id
):
    """Complete a mandate with the exact saved document inspected by reviewers."""
    from grammosaic.assistant.tasks.reviewers import require_closure_covered, require_report_covered
    from grammosaic.research.autoresearch import active_for_task, finalize
    from grammosaic.research.records import read_records

    with researches.database.session() as session:
        session.execute(sql_text("BEGIN IMMEDIATE"))
        current = researches.owned(session, owner, research_id)
        task = researches.check_task(session, research_id, task_context)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        report = ProgressReport.model_validate(row.payload)
        if (
            row.payload.get("final_for_delegation_id") == delegation_id
            and task.payload.get("delegation_id") == delegation_id
        ):
            return report
        delegation = active_for_task(current, task)
        if delegation is None or delegation["id"] != delegation_id:
            raise ConflictError("报告必须来自当前研究委托。")
        if (
            row.payload.get("authored_for_delegation_id") != delegation_id
            or report.materials.narrative is None
        ):
            raise InvalidInputError(
                "Final delivery requires an authored report saved for this mandate."
            )
        _require_latest_draft(session, row)
        _check_report_sources(report.materials)
        _check_report_artifacts(researches, owner, research_id, report.materials, session)
        records = read_records(session, current)
        review = closure_record(records, closure_record_id, complete=True)
        if report.materials.closure_record_id != closure_record_id:
            raise InvalidInputError(
                "Save a report citing the current closure_record_id before final delivery."
            )
        source = session.get(TaskRow, review.source_task)
        if source is None or source.payload.get("delegation_id") != delegation_id:
            raise InvalidInputError("The closure review belongs to a different research mandate.")
        plan_ids = {plan.id for plan in report.materials.plans}
        if row.payload.get("closure_delivery_basis") != _closure_delivery_basis(
            current, records, review, plan_ids
        ):
            raise InvalidInputError(
                "The scientific basis changed; save and review an updated report."
            )
        limitations = require_closure_covered(session, current, review, records)
        limitations += require_report_covered(
            session, current, report_id, task_context=task_context
        )
        finalize(current, task)
        row.payload = {
            **row.payload,
            "publication": "published",
            "final_for_delegation_id": delegation_id,
            "final_review_limitations": list(dict.fromkeys(limitations)),
        }
        report = ProgressReport.model_validate(row.payload)
        session.commit()
    return report


def _report_request(session, task):
    from grammosaic.app.research.user_messages import bound_user_message

    message = bound_user_message(session, task)
    return message.event_id if message is not None else None


def _require_latest_draft(session, row):
    payload = row.payload
    field, identity = next(
        (
            (field, payload[field])
            for field in ("request_id", "authored_for_delegation_id", "source_task_id")
            if payload.get(field) is not None
        ),
        (None, None),
    )
    if field is None:
        return
    value = ReportRow.payload[field]
    scope = value.as_integer() if field == "request_id" else value.as_string()
    created = ReportRow.payload["created_at"].as_string()
    latest = session.scalar(
        select(ReportRow.id)
        .where(
            ReportRow.research_id == row.research_id,
            scope == identity,
            ReportRow.payload["materials"]["narrative"].as_string().is_not(None),
        )
        .order_by(created.desc(), ReportRow.id.desc())
        .limit(1)
    )
    if latest != row.id:
        raise ConflictError("Publish the latest saved revision for this report request.")


def publish_saved_report(researches, owner, research_id, report_id, *, task_context):
    """Publish the exact reviewed document for the current bounded writing request."""
    from grammosaic.assistant.tasks.reviewers import require_report_covered
    from grammosaic.research.delegations import find

    if task_context is None:
        raise InvalidInputError("Publishing a report requires a durable assistant task.")
    with researches.database.session() as session:
        session.execute(sql_text("BEGIN IMMEDIATE"))
        current = researches.owned(session, owner, research_id)
        task = researches.check_task(session, research_id, task_context)
        row = session.get(ReportRow, report_id)
        if row is None or row.research_id != research_id:
            raise NotFoundError("研究中找不到这份报告。")
        report = ProgressReport.model_validate(row.payload)
        request_id = _report_request(session, task)
        delegation_id = task.payload.get("delegation_id")
        delegation = find(current, delegation_id) if delegation_id else None
        belongs = (
            report.request_id == request_id
            if request_id is not None
            else report.request_id is None
            and row.payload.get("source_task_id") == task.id
            and row.payload.get("source_task_generation") == task.generation
        )
        if (
            not belongs
            or (delegation is not None and delegation["deliverable"] == "research")
            or report.authored_for_delegation_id is not None
            or report.publication is None
            or report.materials.narrative is None
        ):
            raise ConflictError("Publish an authored draft saved for this report request.")
        if report.publication == "published":
            return report
        _require_latest_draft(session, row)
        _check_report_sources(report.materials)
        _check_report_artifacts(researches, owner, research_id, report.materials, session)
        limitations = require_report_covered(session, current, report_id, task_context=task_context)
        row.payload = {
            **row.payload,
            "publication": "published",
            "final_review_limitations": limitations,
        }
        report = ProgressReport.model_validate(row.payload)
        session.commit()
        return report


def checked_caption_revision(session, task, report, revision):
    """Reuse the author's actual body read only for a verified, local rendered delta."""
    from grammosaic.assistant.tasks.reviewers import _report_body_read

    base_id, before, after = revision
    base = session.get(ReportRow, base_id)
    if (
        base is None
        or base.research_id != report.research_id
        or base.payload.get("source_task_id") != task.id
        or base.payload.get("source_task_generation") != task.generation
        or base.payload.get("request_id") != report.request_id
        or base.payload.get("publication") != "draft"
        or not before
        or not after
        or not _report_body_read(session, task.id, base_id)
    ):
        return None
    original_evidence = (base.payload.get("materials") or {}).get("evidence", [])
    if original_evidence != [item.model_dump(mode="json") for item in report.materials.evidence]:
        return None
    captions = rendered_caption_delta(
        base.payload["html"], base.payload["created_at"],
        report.html, report.created_at, before, after,
    )
    return {"base_report_id": base_id, **captions} if captions else None


def rendered_caption_delta(original, original_date, revised, revised_date, before, after):
    """Compare markup, allowing one caption, its matching alt text and the save time to change."""
    previous, replacement = escape(before), escape(after)
    captures = re.finditer(
        r'<(?:figcaption|p class="figure-caption")>([^<]*)</(?:figcaption|p)>', original
    )
    candidates = [
        (*match.span(1), match[1])
        for match in captures
        if match[1] == previous or match[1].startswith(previous + " ")
    ]
    if len(candidates) != 1:
        return None
    start, end, text = candidates[0]
    updated = replacement + text[len(previous):]
    expected = original[:start] + updated + original[end:]
    expected = expected.replace(
        '<p class="report-meta">' + escape(original_date) + "</p>",
        '<p class="report-meta">' + escape(revised_date) + "</p>",
        1,
    )
    if expected != revised:
        label = '<img alt="' + text + '"'
        if expected.count(label) != 1:
            return None
        expected = expected.replace(label, '<img alt="' + updated + '"', 1)
    if expected != revised:
        return None
    return {"rendered_before": unescape(text), "rendered_after": unescape(updated)}


def generate_report(
    researches,
    relationships,
    owner,
    research_id,
    plan_id=None,
    *,
    delegation_id=None,
    task_context=None,
    operation_id=None,
    cited_bindings: list[MemoryBinding] | None = None,
    cited_record_ids: set[str] | None = None,
    narrative: ReportDraft | None = None,
    evidence: list[ReportEvidence] | None = None,
    caption_revision: tuple[str, str, str] | None = None,
    complete: bool = False,
    closure_record_id: str | None = None,
    report_id: str | None = None,
):
    from grammosaic.research.operation_receipts import read_receipt, request_digest

    if complete:
        if report_id is None or narrative is not None:
            raise ConflictError(
                "Save the authored report with complete=false, read and review its saved body, "
                "then finalize with complete=true and report_id (without report prose)."
            )
        if delegation_id is None:
            if closure_record_id is not None:
                raise InvalidInputError("A bounded report cannot finalize a mandate closure.")
            return publish_saved_report(
                researches, owner, research_id, report_id, task_context=task_context
            )
        return finalize_saved_report(
            researches,
            owner,
            research_id,
            report_id,
            delegation_id=delegation_id,
            task_context=task_context,
            closure_record_id=closure_record_id,
        )
    if report_id is not None:
        raise InvalidInputError("report_id is only used to finalize a reviewed saved report.")
    receipt_digest = request_digest("progress_report", research_id, plan_id, {})
    if operation_id is not None and (narrative is not None or delegation_id is not None):
        raise ConflictError("进度报告操作不能用于叙述报告。")
    if task_context is not None or operation_id is not None:
        with researches.database.session() as session:
            researches.owned(session, owner, research_id)
            if task_context is not None:
                researches.check_task(session, research_id, task_context)
            previous = (
                read_receipt(session, owner, operation_id, receipt_digest) if operation_id else None
            )
            if previous is not None:
                return read_report(researches, owner, research_id, previous["report_id"])
    cited_bindings = cited_bindings or []
    cited_record_ids = cited_record_ids or set()
    bounded = narrative is not None and task_context is not None and delegation_id is None
    if (cited_bindings or cited_record_ids) and delegation_id is None and not bounded:
        raise ConflictError("报告引用需要来自当前助手任务或研究委托。")
    if bounded and closure_record_id is not None:
        raise InvalidInputError(
            "Only a report for the current research mandate can attach a closure review."
        )
    if delegation_id is not None:
        from grammosaic.research.autoresearch import active_for_task

        with researches.database.session() as session:
            record = researches.owned(session, owner, research_id)
            task = researches.check_task(session, research_id, task_context)
            delegation = active_for_task(record, task)
            if delegation is None or delegation["id"] != delegation_id:
                raise ConflictError("报告必须来自当前研究委托。")
        if narrative is None:
            raise ConflictError("研究委托交付需要围绕研究问题撰写报告。")
        if plan_id is not None:
            raise ConflictError("委托报告按整个委托汇集方案，不单独切换方案范围。")
    materials = collect_materials(
        researches,
        relationships,
        owner,
        research_id,
        plan_id,
        delegation_id=delegation_id,
        cited_bindings=cited_bindings,
        cited_record_ids=cited_record_ids | (narrative.comparison_record_ids() if narrative else set()),
        cited_only=bounded,
    )
    # Authored claims belong to this document. Scientific judgments enter shared
    # memory through research.record.save; cited records retain their own identity.
    review = closure_record(materials.records, closure_record_id, complete=complete)
    materials.closure_record_id = closure_record_id
    delivery_plan_ids = {plan.id for plan in materials.plans}
    delivery_basis = None
    if delegation_id is not None and review is not None:
        from grammosaic.research.records import read_records

        with researches.database.session() as session:
            current = researches.owned(session, owner, research_id)
            delivery_basis = _closure_delivery_basis(
                current, read_records(session, current), review, delivery_plan_ids
            )
    materials.evidence = evidence or []
    if narrative is not None:
        from grammosaic.app.code_reports import collect_artifacts

        report_source_issues(narrative, materials.evidence, annotate=True)
        materials.narrative = narrative.model_dump(mode="json")
        materials.code_artifacts = collect_artifacts(
            researches, owner, research_id, narrative, evidence=materials.evidence
        )
    materials.fulfilled_result_ids = sorted(
        {
            binding.analysis_result
            for binding in cited_bindings
            if binding.analysis_result is not None
        }
    )
    report_id = str(uuid4())
    report = render_report(materials, relationships, owner, plan_id=plan_id, report_id=report_id)
    with researches.database.session() as session:
        session.execute(sql_text("BEGIN IMMEDIATE"))
        record = researches.owned(session, owner, research_id)
        task = researches.check_task(session, research_id, task_context)
        _check_report_artifacts(researches, owner, research_id, materials, session)
        if operation_id is not None:
            previous = read_receipt(session, owner, operation_id, receipt_digest)
            if previous is not None:
                return read_report(researches, owner, research_id, previous["report_id"])
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=operation_id,
                    request_hash=receipt_digest,
                    result={"report_id": report.id},
                )
            )
        if delegation_id is not None:
            from grammosaic.research.autoresearch import active_for_task
            from grammosaic.research.records import read_records

            delegation = active_for_task(record, task)
            if delegation is None or delegation["id"] != delegation_id:
                raise ConflictError("报告必须来自当前研究委托。")
            if review is not None:
                # Recheck inside the write transaction: expert correction or stop may
                # have occurred while the report and figures were being rendered.
                current_records = read_records(session, record)
                current_review = closure_record(
                    current_records, closure_record_id, complete=complete
                )
                source = session.get(TaskRow, current_review.source_task)
                if (
                    source is None
                    or source.research_id != research_id
                    or source.payload.get("delegation_id") != delegation_id
                ):
                    raise InvalidInputError(
                        "The closure review belongs to a different research mandate."
                    )
                if current_review != review:
                    raise InvalidInputError(
                        "The closure review changed while rendering; reread it."
                    )
                if (
                    _closure_delivery_basis(
                        record, current_records, current_review, delivery_plan_ids
                    )
                    != delivery_basis
                ):
                    raise InvalidInputError(
                        "The scientific basis changed while rendering; save an updated report."
                    )
        report.authored_for_delegation_id = delegation_id if narrative is not None else None
        report.publication = "snapshot" if narrative is None else "draft"
        if narrative is not None and task is not None:
            report.request_id = _report_request(session, task)
        if caption_revision is not None and task is not None and delegation_id is None:
            report._checked_caption_changes = checked_caption_revision(
                session, task, report, caption_revision
            )
        selected_analysis_ids = {analysis.plan.id for analysis in materials.analyses}
        for binding in cited_bindings:
            if delegation_id is not None and binding.analysis_plan not in selected_analysis_ids:
                raise ConflictError("解释引用了本次委托之外的方案。")
            if binding.analysis_result is not None:
                _cited_result_job(session, research_id, binding)
        session.add(
            ReportRow(
                id=report.id,
                research_id=research_id,
                payload={
                    **report.model_dump(mode="json", exclude={"final_for_delegation_id"}),
                    "source_task_id": task_context["task_id"] if task_context else None,
                    "source_task_generation": task_context["generation"] if task_context else None,
                    **({"closure_delivery_basis": delivery_basis} if delivery_basis else {}),
                    **({"checked_caption_changes": report._checked_caption_changes}
                       if report._checked_caption_changes else {}),
                },
            )
        )
        session.commit()
    return report


def install_routes(app, researches, relationships, user):
    CurrentUser = Annotated[User, Depends(user)]

    @app.post("/api/researches/{research_id}/report", response_model=ReportPreview)
    def report(research_id: str, body: ReportRequest, current: CurrentUser):
        return generate_report(researches, relationships, current.id, research_id, body.plan_id)

    @app.get("/api/researches/{research_id}/reports", response_model=list[ReportSummary])
    def reports(research_id: str, current: CurrentUser):
        return list_reports(researches, current.id, research_id, include_drafts=False)

    @app.get("/api/researches/{research_id}/reports/{report_id}", response_model=ReportPreview)
    def saved_report(research_id: str, report_id: str, current: CurrentUser):
        return read_report_preview(researches, current.id, research_id, report_id)
