"""Render frozen report materials and scientific results into the authored document."""

from datetime import UTC, datetime
from html import escape
from uuid import uuid4

from grammosaic.app.report_narrative import (
    NARRATIVE_STYLE,
    render_narrative,
)
from grammosaic.platform.prose import render_prose
from grammosaic.research.report_content import ReportDraft
from grammosaic.research.report_contracts import ProgressReport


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


def _pending_notes(entry):
    """Group matching explanations without extending them to other questions."""
    if entry.question_uses:
        questions = {}
        for use in entry.question_uses:
            if use.status != "pending":
                continue
            for cause in use.causes:
                questions.setdefault(cause.reason, []).append(use.question)
        for reason, names in questions.items():
            label = "、".join(f"「{text(q)}」" for q in dict.fromkeys(names) if q)
            yield f"<p><strong>{label}待核实</strong>　{text(reason)}</p>"
        return
    if entry.status != "needs_review" and not entry.fact_checks:
        return
    yield "<p><strong>待核实：原判断或所依赖的依据需要重新检查。</strong></p>"
    # Checks below carry their own disposition and rationale.
    pending = {
        check.judgment_review.reason
        for check in entry.judgment_checks
        if check.judgment_review.outcome == "pending"
    }
    reasons = [*entry.review_summary, *(cause.reason for cause in entry.fact_checks)]
    for reason in dict.fromkeys(reasons):
        if reason not in pending:
            yield "<p>" + text(reason) + "</p>"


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
                render_prose(
                    (item.summary or item.content or item.text)
                    if summary_only
                    else (item.content or item.text)
                )
            )
            parts.extend(_pending_notes(item))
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
                and item.id not in embedded_checks
                and item.judgment_review is not None
            ):
                checks.append(item.judgment_review)
            dispositions = dict.fromkeys(
                (review.outcome, review.reason) for review in checks
                if not (item.question_uses and review.outcome == "pending")
            )
            for outcome, reason in dispositions:
                disposition = {
                    "retain": "保留原判断",
                    "revise": "修订判断",
                    "withdraw": "撤回判断",
                    "coexist": "条件并存",
                    "pending": "仍待检查",
                }[outcome]
                parts.append("<p>检查处置：" + disposition + "</p>")
                parts.append("<p>检查理由：" + text(reason) + "</p>")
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
        "<h3>研究笔记</h3>" + render_prose(research["notes"]) if research["notes"] else "",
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
