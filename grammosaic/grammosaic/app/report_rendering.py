"""Render frozen report materials and scientific results into the authored document."""

from datetime import UTC, datetime
from html import escape
from uuid import uuid4

from markdown_it import MarkdownIt

from grammosaic.app.report_contracts import ProgressReport
from grammosaic.app.report_narrative import (
    NARRATIVE_STYLE,
    ReportDraft,
    render_narrative,
)

PROSE = MarkdownIt("commonmark", {"html": False}).enable("table")


def text(value):
    return escape("未记录" if value is None else str(value))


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


def _progress_intro(research, title, created):
    sections = [
        f'<h1>{escape(title)}</h1><p class="report-meta">生成时间：{escape(created)}</p>',
        "<h2>研究问题</h2><p>" + text(research["question"]) + "</p>",
        "<h3>研究笔记</h3>" + PROSE.render(research["notes"]) if research["notes"] else "",
    ]
    if research["requirements"]:
        sections.append(
            "<h2>持续研究要求</h2><ul>"
            + "".join("<li>" + text(item["text"]) + "</li>" for item in research["requirements"])
            + "</ul>"
        )
    return sections


def render_report(materials, *, report_id=None):
    narrative = ReportDraft.model_validate(materials.narrative) if materials.narrative else None
    research = materials.research.model_dump(mode="json")
    research_id = research["id"]
    created = datetime.now(UTC).isoformat()
    title = narrative.title if narrative is not None else research["title"] + " 研究进度"
    sections = _progress_intro(research, title, created) if narrative is None else []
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
    else:
        sections = [render_narrative(materials, created)]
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
        publication="draft" if narrative else "snapshot",
        title=title,
        html=html,
        created_at=created,
        materials=materials,
    )
