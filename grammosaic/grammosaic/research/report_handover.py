"""Deliver a published edition without implicitly sharing the study or its files."""

from dataclasses import dataclass
from html import escape
from typing import Literal

from pydantic import Field, StrictBool
from sqlalchemy import select

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research import report_dependencies, report_project, report_supplement
from grammosaic.research.knowledge import assets, export, sources
from grammosaic.research.report_contracts import editable_report
from grammosaic.research.report_evidence import visible_report
from grammosaic.storage.workspace import ReportRow


class HandoverSection(Model):
    title: str
    rows: int


class HandoverRun(Model):
    step: str
    title: str
    language: str
    status: str
    limitations: list[str]


class HandoverItem(Model):
    key: str
    step: str
    role: str
    label: str
    size: int
    sha256: str
    available: bool
    selectable: bool
    reason: str
    preview: str


class ReportHandover(Model):
    fingerprint: str
    edition_sha256: str
    sections: list[HandoverSection]
    runs: list[HandoverRun]
    items: list[HandoverItem]
    limitations: list[str]


class ReportExport(Model):
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: Literal["supplement", "project"]
    selected: list[str]
    confirmation: StrictBool


def _supplement(service, edition, sections):
    # No formula evaluation, remote requests, workbench links or hidden execution objects.
    data = dict(schema="grammosaic-supplement/1", edition=edition, sections=sections)
    html = [
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" '
        'content="default-src &apos;none&apos;;style-src &apos;unsafe-inline&apos;">',
        '<title>研究补充材料</title><style>',
        'body{max-width:74rem;margin:4rem auto;padding:0 2rem;font:16px/1.7 system-ui;'
        'color:#203932;background:#fdfbf6}h2{margin-top:2.6rem}div{overflow:auto}'
        'table{border-collapse:collapse;width:100%}th,td{padding:.45rem .75rem;text-align:left;'
        'vertical-align:top;white-space:pre-wrap;border-bottom:1px solid #d5d9cf;'
        'min-width:6em;overflow-wrap:anywhere}th{background:#edf2ed}code{overflow-wrap:anywhere}'
        '</style><h1>' + escape(edition["title"]) + '</h1>',
        f'<p>第 {edition["number"]} 版的补充材料　仅供本人核对</p>',
        f'<p>交付版指纹 <code>{edition["sha256"]}</code></p>',
        '<p>详表可能保留原值或受限资料，请勿直接转交。编号和范围见各表，不将缺失条目记作零。</p>',
    ]
    for section in sections:
        html.append(f'<h2>{escape(section["title"])}</h2><div><table><thead><tr>')
        html.extend(f"<th>{escape(c)}</th>" for c in section["columns"])
        html.append("</tr></thead><tbody>")
        for row in section["rows"]:
            html.append("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in row) + "</tr>")
        html.append("</tbody></table></div>")
    if not sections:
        html.append("<p>本版没有可另列的明细。</p>")
    html.append("</html>")
    return export.archive(service, {
        "index.html": "".join(html).encode(),
        "tables.json": assets.to_bytes(data),
    })


@dataclass
class Delivery:
    edition: dict
    sections: list[dict]
    steps: list[report_dependencies.Step]
    items: list[report_project.Candidate]
    plan: ReportHandover

    def _check(self, fingerprint):
        if fingerprint != self.plan.fingerprint:
            raise ConflictError("文件或可用范围有变，请重新打开本版清单。")

    def review(self, fingerprint, key):
        self._check(fingerprint)
        for item in self.items:
            if key == item.key and not item.reason:
                return item.data
        raise NotFoundError("本次清单没有这份可核对的文件。")

    def bundle(self, service, command):
        self._check(command.fingerprint)
        if command.kind == "supplement":
            if command.selected or command.confirmation:
                raise InvalidInputError("补充材料只供本人核对，不接受转交选择。")
            return _supplement(service, self.edition, self.sections)
        keys = set(command.selected)
        allowed = {item.key for item in self.items if not item.reason}
        if len(keys) != len(command.selected) or keys - allowed:
            raise InvalidInputError("选择超出了本次可提供的文件，或重复选择了同一项。")
        if keys and not command.confirmation:
            raise InvalidInputError("请先核对所选文件，确认可以向接手人提供。")
        return report_project.project(service, self.plan, self.steps, self.items, keys)


def _role(item, step):
    # Label only verified upstream mounts. A derived file can preserve values
    # even when the original file is omitted from the recipient's package.
    if not item.reason and item.path.startswith("work/files/"):
        source = step.sources.get(item.path.removeprefix("work/files/"))
        if source:
            origin, _, subset = source
            scope = "产物选区" if subset else "产物"
            return f"{item.role} · 来自 {origin} 的{scope}，可能保留原值"
    return item.role


def prepare(service, owner, research_id, report_id):
    with service.database.session() as session:
        study = service.owned(session, owner, research_id)
        row = session.scalar(select(ReportRow).where(
            ReportRow.id == report_id, ReportRow.research_id == research_id, visible_report()
        ))
        if row is None:
            raise NotFoundError("本研究中没有这个交付版。")
        report, _ = editable_report(row.payload)
        if report.id != report_id or not report.edition:
            raise NotFoundError("这份稿件没有可核对的交付版次。")
        sections = report_supplement.sections(session, study, report, service=service)
        edition = dict(
            title=report_supplement._cell(report.title), number=report.edition.number,
            sha256=sources.fingerprint(row.payload),
        )
    steps = report_dependencies.resolve(service, owner, report)
    prefixes = export.private_prefixes(service) + [
        v.encode() for v in (owner, research_id, report_id) if len(v) >= 12
    ]
    items = list(report_project.inventory(steps, prefixes))
    by_name = {step.name: step for step in steps}
    plan = ReportHandover(
        fingerprint="", edition_sha256=edition["sha256"],
        sections=[HandoverSection(title=s["title"], rows=len(s["rows"])) for s in sections],
        runs=[
            HandoverRun(
                step=s.name, title=s.title, language=s.language,
                status="有冻结记录" if s.sealed else "缺少原件", limitations=s.gaps,
            ) for s in steps
        ],
        items=[
            HandoverItem(
                key=i.key, step=i.step, role=_role(i, by_name[i.step]), label=i.path, size=i.size,
                sha256=i.sha256, available=i.data is not None, selectable=not i.reason,
                reason=i.reason, preview=i.preview,
            ) for i in items
        ],
        limitations=[] if steps else ["此版没有可列出的计算记录。"],
    )
    plan.fingerprint = sources.fingerprint([plan.model_dump(), sections])
    return Delivery(edition, sections, steps, items, plan)
