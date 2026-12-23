"""A report carries the edition it used and a dated snapshot of its checks."""

from html import escape

from grammosaic.platform.contracts import Model
from grammosaic.research.knowledge import adoption, store
from grammosaic.research.knowledge.models import ReviewExtent
from grammosaic.research.objects import RecordTarget


class EditionUse(Model):
    id: str
    revision: int
    title: str
    series: str
    recorded_by: str
    scope: str | None
    unresolved: str | None
    source_labels: list[str]
    row_count: int | None
    table_sha256: str | None
    criterion: str | None
    review: ReviewExtent
    choices: list[dict[str, str]]
    passages: list[str]


def freeze(service, owner, study, uses):
    if not uses:
        return []
    from grammosaic.research import inquiry, judgment_evolution

    editions = []
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        decisions = adoption.latest(judgment_evolution.changes(session, study))
        questions = {
            q.id: q.content.text
            for q in inquiry.current_items(session, study)
            if q.content.kind == "question"
        }
        for identity, paths in uses.items():
            item = store.reading(session, store.local(session, study, identity))
            choices = [
                dict(question=questions[qid], purpose=purpose, decision_id=event.id)
                for (qid, purpose), event in decisions.items()
                if event.decision.edition_id == identity and qid in questions
            ]
            sources = []
            for source in item.sources:
                attribution = source.citation or source.label
                if source.described_by:
                    attribution += f"（记录者 {source.described_by}）"
                sources.append(attribution)
            criterion = None
            if item.table and (rule := item.table.criterion):
                criterion = f"{rule['title']}（第 {rule['version']} 版）"
            editions.append(
                EditionUse(
                    id=item.id,
                    revision=item.revision,
                    series=item.series,
                    title=item.title,
                    recorded_by=item.recorded_by,
                    scope=item.scope,
                    unresolved=item.unresolved,
                    source_labels=sources,
                    row_count=item.row_count,
                    table_sha256=item.table.sha256 if item.table else None,
                    criterion=criterion,
                    review=item.review,
                    choices=choices,
                    passages=list(dict.fromkeys(paths)),
                )
            )
    return editions


def notes(science, link):
    if not science or not science.editions:
        return ""
    parts = [
        '<section class="knowledge-sources"><details><summary>核对笔记、'
        "编码版本和人工核读范围</summary>"
    ]
    for item in science.editions:
        target = RecordTarget(kind="knowledge", id=item.id)
        review = item.review
        author = "研究者记录" if item.recorded_by == "user" else "助手整理"
        version = f"{item.title}（第 {item.revision} 版）"
        parts.append(f"<h3>{escape(version)}{link(target, '查看本版依据')}</h3>")
        checks = [author, "研究者已认可规则" if review.rule_accepted else "未登记规则认可"]
        if item.source_labels:
            checks.append(
                f"人工核读出处 {len(review.checked_sources)}/{len(item.source_labels)} 处"
            )
        if item.row_count is not None:
            checks.append(f"人工核读编码 {len(review.checked_rows)}/{item.row_count} 条")
        parts.append(f"<p>{'，'.join(checks)}。</p>")
        if item.criterion:
            parts.append(f"<p>所用判据为{escape(item.criterion)}。</p>")
        if item.choices:
            for decision in item.choices:
                parts.append(
                    f"<p>成稿时，研究问题“{escape(decision['question'])}”在“{escape(decision['purpose'])}”中采用这一版。</p>"
                )
        else:
            parts.append("<p>成稿时，本版未登记为研究问题的正式采用。</p>")
        if item.scope:
            parts.append(f"<p>{escape(item.scope)}</p>")
        if item.unresolved:
            parts.append(f"<p>尚待核实　{escape(item.unresolved)}</p>")
        if item.source_labels:
            parts.append(
                "<ul>" + "".join(f"<li>{escape(s)}</li>" for s in item.source_labels) + "</ul>"
            )
        if item.table_sha256:
            parts.append(f"<small>编码表 SHA-256　<code>{item.table_sha256}</code></small>")
    return "".join(parts) + "</details></section>"
