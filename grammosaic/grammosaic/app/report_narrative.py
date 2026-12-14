"""Question-led report content; prose cites observations, figures use saved numbers."""

import re
from functools import partial
from html import escape
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import Field, JsonValue, model_validator

from grammosaic.platform.contracts import Model
from grammosaic.research.bibliography import attribution, doi as normalized_doi
from grammosaic.research.cited_objects import cited_objects, selected_judgment
from grammosaic.research.claims import Claim
from grammosaic.research.key_comparisons import ComparisonRef, ResolvedKeyComparison
from grammosaic.research.objects import RecordTarget, VisualizationReference, VisualizationView
from grammosaic.research.quantity_readings import CitedQuantity, cited_quantities

PROSE = MarkdownIt("commonmark", {"html": False}).enable("table")
BIBLIOGRAPHY_FIELDS = (
    "authors",
    "editors",
    "year",
    "title",
    "journal",
    "venue",
    "publisher",
    "doi",
    "bibliographic_url",
    "url",
    "page",
    "pages",
    "page_start",
    "page_end",
    "page_label",
    "citation",
)


class ReportContentError(ValueError):
    """An editable report selection does not match the saved research products."""


class ReportCategoryLabel(Model):
    code_id: str = Field(min_length=1)
    label: str = Field(min_length=1)


class ReportJudgmentUse(Model):
    record_id: str = Field(
        min_length=1, description="Saved finding ID from the research context or a reading."
    )
    question_id: str | None = Field(default=None, description="Its application when shared.")
    use: Literal["current", "historical"] = "current"


class ComparisonSelection(Model):
    judgment_uses: list[ReportJudgmentUse] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="Cite the saved judgments this passage adopts directly. Select a question "
        "when shared or mark a past position historical. Independent readings of the same "
        "evidence need no judgment link. Keep original source and comparison citations.",
    )
    comparison_refs: list[ComparisonRef] = Field(
        default_factory=list,
        description="Render these exact saved comparisons here. Write the implication in prose; "
        "the report supplies the counts or weight sums, denominator and contrast from the record.",
    )


class ReportClaim(Claim, ComparisonSelection):
    method_references: list[str] = Field(
        default_factory=list,
        description="Canonical URLs from method_references for the published methods used in "
        "this paragraph. Use source_refs for other works read during this study.",
    )
    source_refs: list[str] = Field(
        default_factory=list,
        description="Cite exact saved readings from literature, web, definitions or uploaded "
        "passages. An observed native URL can cite a work bibliographically; only saved wording "
        "can document an exact passage. Use evidence_refs for internal calculations.",
    )

    @model_validator(mode="before")
    @classmethod
    def accept_shared_claim(cls, value):
        return value.model_dump() if isinstance(value, Claim) and not isinstance(value, cls) else value


class ReportFigure(ComparisonSelection):
    caption: str = ""
    title: str | None = Field(default=None, min_length=1)
    event_label: str | None = Field(default=None, min_length=1)
    result_handle: str = Field(min_length=1)
    variable_id: str | None = Field(default=None, min_length=1)
    check_id: str = "overall"
    kind: Literal["probability", "probability_difference", "relationship", "predictive"]
    predictive_kind: Literal["prior", "posterior"] = "posterior"
    estimand: Literal["overall", "within_family", "between_family", "between_minus_within"] = (
        "overall"
    )
    category_labels: list[ReportCategoryLabel] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_variable(self):
        if self.kind != "predictive" and self.variable_id is None:
            raise ValueError("A model estimand figure requires variable_id")
        if self.kind == "predictive" and (self.title is not None or self.event_label is not None):
            raise ValueError("Authored title and event_label require a model estimand figure")
        return self


class ReportCodeArtifact(ComparisonSelection):
    run_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    caption: str = ""


class ReportVisualizationFigure(ComparisonSelection):
    visualization_id: str = Field(min_length=1)
    reading: "VisualizationView | None" = None
    object_keys: list[str] = Field(default_factory=list)
    caption: str = ""

    def saved_view_key(self):
        """Identify the rendered source view independently of its accompanying text."""
        return self.model_dump_json(exclude={"caption", "comparison_refs", "judgment_uses"})


class ReportFinding(Model):
    title: str = Field(min_length=1)
    claim: ReportClaim
    figures: list[ReportFigure] = Field(default_factory=list)
    artifacts: list[ReportCodeArtifact] = Field(default_factory=list)
    visualizations: list[ReportVisualizationFigure] = Field(default_factory=list)


class ReportDraft(Model):
    title: str = Field(min_length=1)
    answer: ReportClaim = Field(description="Give the linguistic answer and its supported scope; let the findings carry the detailed numbers.")
    introduction: list[ReportClaim] = Field(
        default_factory=list,
        description="Open the standalone report with the phenomenon, question and its motivation. "
        "Cite original definitions and relevant prior work at the point of use.",
    )
    process: list[ReportClaim] = Field(default_factory=list, description="Explain the measurement, sample and decisions needed to understand the comparison.")
    findings: list[ReportFinding] = Field(default_factory=list)
    limitations: list[ReportClaim] = Field(default_factory=list)

    def claims(self):
        return [claim for _, claim in self.located_claims()]

    def located_claims(self):
        yield "answer", self.answer
        for index, claim in enumerate(self.introduction):
            yield f"introduction[{index}]", claim
        for index, claim in enumerate(self.process):
            yield f"process[{index}]", claim
        for index, finding in enumerate(self.findings):
            yield f"findings[{index}].claim", finding.claim
        for index, claim in enumerate(self.limitations):
            yield f"limitations[{index}]", claim

    def located_parts(self):
        yield from self.located_claims()
        for index, finding in enumerate(self.findings):
            for field in ("figures", "artifacts", "visualizations"):
                for offset, selection in enumerate(getattr(finding, field)):
                    yield f"findings[{index}].{field}[{offset}]", selection

    def judgment_record_ids(self):
        return {
            ref.record_id for _, part in self.located_parts()
            for ref in (*part.comparison_refs, *part.judgment_uses)
        }


class ReportEvidence(Model):
    judgment_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_question_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    workbench_objects: list[RecordTarget] = Field(default_factory=list, exclude_if=lambda v: not v)
    quantity_readings: list[CitedQuantity] = Field(default_factory=list, exclude_if=lambda v: not v)
    reference: str
    source_reference: str | None = None
    reading_scope: str | None = None
    tool: str
    value: JsonValue = None
    binding: dict[str, JsonValue] = Field(default_factory=dict)
    research_id: str | None = None
    evidence: str | None = None


def cited_method_evidence(draft):
    """Freeze only sources chosen for specific paragraphs, alongside their supported step."""
    from research_methods.method_references import reference_by_url

    references = dict.fromkeys(url for claim in draft.claims() for url in claim.method_references)
    for url in references:
        if source := reference_by_url(url):
            if url.startswith("https://doi.org/"):
                source["doi"] = url.removeprefix("https://doi.org/")
            yield ReportEvidence(
                reference=url, tool="method.reference",
                value={"source": source},
            )


def report_evidence(reference, artifact, resolved, *, literature=()):
    """Preserve source identity and only values consumed by report prose rendering."""
    from grammosaic.app.research.discussions import artifact_binding

    from grammosaic.research.passages import span_location, split_span

    tool = artifact["tool"]
    base_path, span = split_span(reference.partition("#")[2])
    value = resolved if not isinstance(resolved, (dict, list)) else None
    reading_scope = None
    text_origins = {}
    if tool == "research.files":
        from grammosaic.app.evidence.references import upload_reading

        upload = upload_reading((artifact.get("data") or {}).get("value") or {}, base_path)
        value = ({"source": upload["source"], "location": upload["reading"]["location"]}
                 if upload else None)
    elif tool == "code.artifact":
        original = (artifact.get("data") or {}).get("value")
        if isinstance(original, dict):
            value = {key: original[key] for key in ("run_id", "name") if key in original}
    elif tool == "variables.read":
        from grammosaic.app.evidence.references import selected_public_definition

        source = selected_public_definition(artifact, reference.partition("#")[2])
        if source:
            value = {"source": source}
            reading_scope = "measurement_definition"
    elif tool == "variables.source":
        items = (artifact.get("data") or {}).get("items", [])
        pointer = reference.partition("#")[2]
        match = re.match(r"^/data/items/(0|[1-9][0-9]*)(?:/|$)", pointer)
        selected = {}
        if match:
            selected = items[int(match[1])]
        elif len(items) == 1 and pointer in {"", "/data", "/data/items"}:
            selected = items[0]
        details = selected.get("source_details", {})
        body = details.get("section") or details.get("document") or {}
        dataset = details.get("dataset") or {}
        if body.get("text"):
            from grammosaic.data.sources.foundation import parameter_bibliography

            database = (details.get("source") or {}).get("database")
            source = details.get("bibliography")
            if not source and database != "wals":
                source = parameter_bibliography(database, details.get("variable") or {})
            if not source:
                # A WALS chapter is addressed by its document rather than its measurement number.
                chapter = re.fullmatch(
                    r"wals:document:chapter_texts:(\d+):text", body.get("document_id", "")
                )
                if chapter:
                    source = {
                        "title": body.get("title") or f"WALS · Chapter {chapter[1]}",
                        "url": f"https://wals.info/chapter/{chapter[1]}",
                    }
            if source:
                value = {"source": source}
                if body.get("heading_path"):
                    value["location"] = {"section": body["heading_path"][-1]}
        elif dataset.get("citation") and details.get("variable"):
            value = {
                "source": {key: dataset[key] for key in ("citation", "doi") if dataset.get(key)}
            }
    elif tool == "web.fetch":
        from grammosaic.app.evidence.references import public_document_reading

        reading = public_document_reading(artifact, reference.partition("#")[2])
        value = None
        if reading:
            value = {"source": reading["source"]}
    elif tool.startswith("literature."):

        def bibliography(part):
            if isinstance(part, dict):
                projected = {}
                for key, child in part.items():
                    if key in BIBLIOGRAPHY_FIELDS or key == "work_id":
                        if isinstance(child, (str, int, float)):
                            projected[key] = child
                        elif isinstance(child, list):
                            scalars = [item for item in child if isinstance(item, (str, int))]
                            if scalars:
                                projected[key] = scalars
                    elif key == "chapter" and isinstance(child, dict):
                        projected[key] = {
                            field: entry
                            for field, entry in child.items()
                            if field in {*BIBLIOGRAPHY_FIELDS, "id", "anchor", "page_idx"}
                        }
                    elif isinstance(child, (dict, list)):
                        nested = bibliography(child)
                        if nested:
                            projected[key] = nested
                return projected
            if isinstance(part, list):
                return [
                    nested
                    for child in part
                    if isinstance(child, (dict, list))
                    if (nested := bibliography(child))
                ]
            return None

        # A whole receipt contains request URLs as well as actual source metadata.
        # Only the returned data describes bibliography; request inputs are not sources.
        returned = (
            resolved["data"]
            if isinstance(resolved, dict) and "tool" in resolved and "data" in resolved
            else resolved
        )
        # A passage pointer still cites its enclosing source, never neighboring hits.
        pointer = base_path
        ancestors = [artifact]
        current = artifact
        for token in pointer[1:].split("/") if pointer else []:
            token = token.replace("~1", "/").replace("~0", "~")
            current = current[int(token)] if isinstance(current, list) else current[token]
            ancestors.append(current)
        source = next(
            (
                part
                for part in reversed(ancestors)
                if isinstance(part, dict) and isinstance(part.get("source"), dict)
            ),
            None,
        )
        if source is None and isinstance(returned, dict):
            body = returned.get("value", returned)
            if isinstance(body, dict) and isinstance(body.get("source"), dict):
                source = body
                ancestors.append(body)
        if source is not None:
            location = {}
            native_chapter = source["source"].get("location_kind") == "chapter"
            source_index = next(index for index, part in enumerate(ancestors) if part is source)
            selected_chapter = None
            for part in ancestors[source_index:]:
                if isinstance(part, dict):
                    content = part.get("context") or part.get("content") or {}
                    selected_block = content.get("hit", content) if isinstance(content, dict) else {}
                    for position in (part.get("hit"), selected_block, part.get("location"), part):
                        if isinstance(position, dict):
                            # A selected neighboring block can use "page" where the
                            # search hit uses "pages". Its own locator supersedes the hit.
                            if not native_chapter:
                                pages = {
                                    key: position[key]
                                    for key in BIBLIOGRAPHY_FIELDS
                                    if key.startswith("page") and position.get(key) is not None
                                }
                                if pages:
                                    location = pages
                            if native_chapter and position.get("section_path"):
                                location["section"] = position["section_path"][-1]
                    if isinstance(part.get("chapter"), dict):
                        selected_chapter = bibliography({"chapter": part["chapter"]})["chapter"]
            value = {"source": bibliography(source["source"])}
            if selected_chapter:
                value["source"]["chapter"] = selected_chapter
            if location:
                value["location"] = location
        else:
            value = bibliography(returned)
    elif tool == "analysis.model_comparison" and reference.partition("#")[2] in {
        "", "/data", "/data/value", "/data/value/value"
    }:
        content = ((artifact.get("data") or {}).get("value") or {}).get("value")
        if isinstance(content, dict) and "elpd_new_minus_old" in content:
            value = {
                key: content[key]
                for key in (
                    "comparable", "elpd_new_minus_old", "paired_se",
                    "reasons", "limitations", "score_semantics",
                )
                if key in content
            }
            for side in ("old", "new"):
                original = ((content.get(side) or {}).get("input") or {}).get("specification")
                if original is None:
                    continue
                value[side] = {
                    "input": {
                        "specification": {
                            key: original[key]
                            for key in (
                                "parameters",
                                "family_heterogeneity",
                                "family_decomposition",
                            )
                            if key in original
                        }
                    }
                }
    if tool.startswith("literature.") or tool in {"web.fetch", "research.files", "variables.source"}:
        from grammosaic.app.evidence.references import selected_source_observation

        observation = selected_source_observation(artifact, reference.partition("#")[2]) or {}
        reading_scope = observation.get("scope")
        text_origins = observation.get("text_origins", {})
    if isinstance(value, dict) and value.get("source") and reading_scope:
        # Freeze the current attribution alongside the cited location. A later
        # correction changes future reports, never a published report's text.
        ref = artifact.get("object_ref") if tool == "literature.read" else None
        if tool in {"literature.read", "web.fetch"}:
            location = (reading.get("reading") or {}).get("location") if tool == "web.fetch" else (
                ((artifact.get("data") or {}).get("value") or {}).get("reading") or {}
            ).get("location")
            if location:
                value["location"] = {**location, **value.get("location", {})}
        if span:
            value["location"] = {**value.get("location", {}), **(span_location(artifact, base_path, span) or {})}
        work = attribution(literature, ref or reference,
                           source=value["source"], location=value.get("location"))
        if work:
            value["work"] = work
    if text_origins and isinstance(value, dict):
        value["text_origins"] = text_origins
    pointer = reference.partition("#")[2]
    objects = cited_objects(artifact, pointer)
    judgment_id, question_id = selected_judgment(artifact, pointer)
    return ReportEvidence(
        judgment_id=judgment_id,
        judgment_question_id=question_id,
        workbench_objects=objects,
        reference=reference,
        tool=tool,
        reading_scope=reading_scope,
        value=value,
        quantity_readings=cited_quantities(reference, artifact, reference.partition("#")[2]),
        binding=artifact_binding(artifact),
        research_id=artifact.get("research_id"),
        evidence=artifact.get("evidence"),
    )


def method_summary(spec):
    """Describe only components that were actually present in this result."""
    backgrounds = []
    if spec["parameters"]["phylogeny"] is not None:
        backgrounds.append("语言的谱系相似性")
    if spec["parameters"]["spatial"] is not None:
        backgrounds.append("社会所在地的空间相似性")
    family = spec.get("family_heterogeneity")
    if family:
        if family["intercept_prior"] is not None:
            backgrounds.append("不同语系的事件基线")
        if family["coefficient"] is not None:
            backgrounds.append("关注关系在语系之间的变化")
    description = (
        "分析同时考虑" + "、".join(backgrounds) + "。"
        if backgrounds
        else "此方案未加入谱系、空间或语系背景项。"
    )
    if spec.get("family_decomposition"):
        description += "关注变量的关系分为语系之间和语系内部两部分。"
    return description


def claim_html(claim, citations, *, workbench_links=()):
    source_refs = getattr(claim, "source_refs", [])
    methods = getattr(claim, "method_references", [])
    refs = list(dict.fromkeys([*claim.evidence_refs, *claim.analysis_fact_refs, *source_refs, *methods]))
    destinations = dict.fromkeys(
        destination
        for ref in refs
        if ref in citations
        for destination in (
            citations[ref] if isinstance(citations[ref], list) else [citations[ref]]
        )
        if not source_refs or ref in source_refs or ref in methods or not destination[0].startswith("report-source-")
    )
    links = " ".join(
        f'<a href="#{escape(anchor, quote=True)}" aria-label="{escape(label, quote=True)}">'
        + escape(label)
        + "</a>"
        for anchor, label in destinations
    )
    links = " ".join(filter(None, [links, *workbench_links]))
    body = PROSE.render(claim.text)
    if links:
        if body.endswith("</p>\n"):
            body = body[: -len("</p>\n")] + f' <span class="evidence-links">{links}</span></p>\n'
        else:
            body += f'<p class="evidence-links">{links}</p>'
    return (
        '<div class="report-claim">'
        + body
        + (
            '<p class="citation-unavailable">来源引用待核对。</p>'
            if claim.citation_status == "unresolved"
            and (claim.basis == "source" or source_refs or methods)
            else ""
        )
        + (
            '<p class="qualification">' + escape(claim.qualification) + "</p>"
            if claim.qualification
            else ""
        )
        + "</div>"
    )


def figure_source(materials, result):
    """Identify the saved analysis and actual fitted sample without interpretation."""
    analysis = next(
        (
            analysis
            for analysis in materials.analyses
            if any(job.result_handle == result["id"] for job in analysis.jobs)
        ),
        None,
    )
    title = analysis.plan.workspace_plan.title if analysis else "分析名称未保存"
    sample = result.get("value", {}).get("input", {}).get("sample", {})
    counts = (
        f"；实际样本：{sample['languages']}种语言、{sample['contributions']}条社会贡献记录"
        if "languages" in sample and "contributions" in sample
        else ""
    )
    return f"来源：{title}{counts}。"


def observed_limits(results, warnings=(), materials=None):
    """Preserve saved warnings in a clearly signposted computational disclosure."""
    limitations = list(warnings)
    incomplete_checks = []
    for analysis in getattr(materials, "analyses", []):
        for job in analysis.jobs:
            progress = getattr(job, "predictive", None)
            if progress is None:
                continue
            for kind, label in (("prior", "先验"), ("posterior", "后验")):
                state = getattr(progress, kind)
                if state == "available":
                    continue
                state_label = {
                    "failed": "失败",
                    "stopped": "已停止",
                    "running": "执行中",
                    "not_computed": "尚未计算",
                }[state]
                incomplete_checks.append(
                    f"{label}预测检查：{state_label}。" + progress.errors.get(kind, "")
                )
    limitations.extend(incomplete_checks)
    for result in results.values():
        value = result["value"]
        diagnostics = value["diagnostics"]
        if not diagnostics["ok"]:
            limitations.append("存在未通过数值检查的结果，不能仅凭保存成功确认估计可靠。")
        limitations.extend(diagnostics["warnings"])
        loo = value["loo"]
        if loo["status"] == "complete" and not loo["result"]["reliable"]:
            limitations.append(
                f"有一份分析包含 {loo['result']['bad_pareto_k_count']} 个影响预测评分近似的语言；"
                "相应预测比较需要保留这一限制，不能仅按评分选择结论。"
            )
    if not limitations:
        return ""
    return (
        '<details class="observed-limits"><summary>'
        + (
            "计算详情：存在未通过数值检查的结果，请核对后解释"
            if any(not result["value"]["diagnostics"]["ok"] for result in results.values())
            else "计算详情：存在失败或未完成的预测检查，请核对后解释"
            if incomplete_checks
            else "计算详情：保存结果中的提醒与未覆盖检查"
        )
        + "</summary><ul>"
        + "".join(f"<li>{escape(text)}</li>" for text in dict.fromkeys(limitations))
        + "</ul></details>"
    )


def research_limits(materials, *, has_authored_limits=False):
    """Render current scientific uncertainty, leaving judgment history in the records."""
    records = getattr(materials, "records", [])
    closure_id = getattr(materials, "closure_record_id", None)
    closure = next((entry for entry in records if entry.id == closure_id), None)
    parts = []
    uncertainties = []
    if closure is not None and closure.closure_review is not None:
        if closure.status != "active" or closure.action == "retire":
            parts.append("<p>原结束判断需要重新审视，尚不能据此确认研究已经完成。</p>")
        else:
            review = closure.closure_review
            if review.outcome == "incomplete":
                parts.append("<p>本次研究尚未完成；本报告为阶段性报告。</p>")
            uncertainties = review.remaining_uncertainties
    concerns = [
        entry.concern
        for entry in records
        if entry.status != "superseded"
        and entry.action != "retire"
        and entry.concern is not None
        and entry.concern.status in {"open", "unavailable"}
        and not challenge_handled(entry, records)
    ]
    count = len(uncertainties) + len(concerns)
    if count:
        heading = f"尚待处理的限制与问题（{count}条记录）"
        parts.append(
            '<details class="research-questions"><summary>' + heading + "</summary>"
            if has_authored_limits
            else "<h3>" + heading + "</h3>"
        )
        parts.append("<ul>")
        parts.extend("<li>" + escape(value) + "</li>" for value in uncertainties)
        for concern in concerns:
            state = {"open": "待处理", "unavailable": "暂无法解决"}[concern.status]
            parts.append(
                "<li><p>"
                + state
                + "："
                + escape(concern.question)
                + "</p>"
                + "<p>"
                + escape(concern.why_it_matters)
                + "</p>"
                + "<p>对结论的影响："
                + escape(concern.conclusion_impact)
                + "</p>"
                + "<p>"
                + escape(concern.next_step_or_reason)
                + "</p></li>"
            )
        parts.append("</ul>")
        if has_authored_limits:
            parts.append("</details>")
    return "".join(parts)


def challenge_handled(challenge, records):
    """Only suppress exact objections covered for every explicitly challenged judgment."""
    if not challenge.challenges_record_ids:
        return False
    handled = set()
    pending = set()
    for entry in records:
        if entry.status == "superseded":
            continue
        for check in entry.judgment_checks:
            review = check.judgment_review
            if challenge.id not in review.trigger_record_ids:
                continue
            identities = {entry.id, review.reviewed_record_id}
            if review.outcome == "pending":
                pending.update(identities)
            else:
                handled.update(identities)
    return set(challenge.challenges_record_ids) <= handled - pending


UPLOAD_PATH = r"(/api/researches/[^/?#]+/files/[^/?#]+)"
UPLOAD_URL = re.compile(UPLOAD_PATH + r"/(?:download|original)")
ORIGINAL_PAGE_URL = re.compile(UPLOAD_PATH + r"/original#page=([1-9][0-9]*)")


def source_entry(entry):
    from urllib.parse import urlsplit

    original_page = ORIGINAL_PAGE_URL.fullmatch(entry)
    if original_page:
        return (
            f'<a href="{escape(entry, quote=True)}" target="_blank" rel="noopener">'
            f'打开原文件第 {original_page[2]} 页</a>'
        )
    url = (
        entry
        if urlsplit(entry).scheme in {"http", "https"}
        or UPLOAD_URL.fullmatch(entry)
        else "https://doi.org/" + entry
        if entry.startswith("10.") and "/" in entry
        else None
    )
    if url:
        from grammosaic.research.bibliography import web_source

        if UPLOAD_URL.fullmatch(url) or web_source(url, None):
            return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(entry)}</a>'
    return escape(entry)


def _author_year(item):
    """Use recorded names, never infer a family name or date from an address."""
    value = item.value if isinstance(item.value, dict) else {}
    work = value.get("work") or value.get("source") or {}
    if not isinstance(work, dict):
        return ""
    # A library volume and its contribution have separate bylines. Never
    # attribute an unsigned chapter to the editors of the enclosing book.
    chapter = work.get("chapter") if not value.get("work") else None
    contribution = chapter if isinstance(chapter, dict) and chapter else work
    names = []
    authors = contribution.get("authors") or ()
    for author in authors if isinstance(authors, list) else [authors]:
        if isinstance(author, dict):
            author = author.get("family") or author.get("literal") or author.get("name")
        if isinstance(author, str) and author.strip():
            names.append(author.strip())
    if not names:
        return ""
    name = "、".join(names) if len(names) <= 2 else names[0] + " 等"
    if year := contribution.get("year") or work.get("year"):
        return f"{name}（{year}）"
    return name if value.get("work") or contribution is not work else ""


def _reading_label(item, ordinal):
    value = item.value if isinstance(item.value, dict) else {}
    location = value.get("location") or {}
    locator = (value.get("work") or {}).get("locator") or {}
    page = locator.get("page_label") or location.get("page") or location.get("page_start")
    section = locator.get("section") or location.get("section") or (location.get("section_path") or [None])[-1]
    line = location.get("line_start")
    details = []
    if page:
        details.append(f"第 {page} 页")
    if section and not page:
        number = re.match(r"^(\d+(?:\.\d+)*)(?:[. ]|$)", str(section))
        if number:
            details.append(f"第 {number[1]} 节")
    if line:
        details.append(f"第 {line} 行")
    if location.get("table") or locator.get("table"):
        details.append("表格")
    if not details:
        return f"引文 {ordinal}"
    return " ".join(details)


def _literature_sources(evidence):
    """Group bibliography by actual work/chapter, retaining each passage on its own link."""
    sources = {}

    def records(value):
        if isinstance(value, list):
            for child in value:
                yield from records(child)
        elif isinstance(value, dict):
            if isinstance(value.get("source"), dict):
                yield value["source"], value
            elif value.get("title") or value.get("doi") or value.get("work_id") or value.get("url"):
                yield value, value
            else:
                for child in value.values():
                    yield from records(child)

    def entries(value):
        if isinstance(value, dict):
            for key, part in value.items():
                if key in {"line_start", "line_end"}:
                    if key == "line_start" and part is not None:
                        end = value.get("line_end")
                        yield f"行号：{part}" + (
                            f"–{end}" if end is not None and end != part else ""
                        )
                    elif key == "line_end" and value.get("line_start") is None and part is not None:
                        yield f"行号：{part}"
                elif key in {"page_start", "page_end"}:
                    if key == "page_start" and part is not None:
                        end = value.get("page_end")
                        yield f"页码：{part}" + (
                            f"–{end}" if end is not None and end != part else ""
                        )
                    elif key == "page_end" and value.get("page_start") is None and part is not None:
                        yield f"页码：{part}"
                elif key in BIBLIOGRAPHY_FIELDS:
                    if isinstance(part, (str, int, float)):
                        prefix = "页码：" if key in {"page", "pages", "page_label"} else ""
                        yield prefix + str(part)
                    elif isinstance(part, list):
                        if key in {"page", "pages", "page_label"}:
                            yield from (
                                "页码：" + str(item)
                                for item in part
                                if isinstance(item, (str, int))
                            )
                        else:
                            yield from (str(item) for item in part if isinstance(item, (str, int)))
                elif key != "work_id":
                    yield from entries(part)
        elif isinstance(value, list):
            for child in value:
                yield from entries(child)

    for item in evidence:
        if item.tool == "research.files":
            source = (item.value or {}).get("source") if isinstance(item.value, dict) else None
            if not source or source.get("purpose") != "literature":
                continue
        elif (
            item.tool not in {"variables.read", "variables.source", "web.fetch", "method.reference"}
            and not item.tool.startswith("literature.")
        ):
            continue
        for source, context in records(item.value):
            work = context.get("work") or {}
            chapter = source.get("chapter") or {}
            identifier = (
                "upload:" + str(source["upload_id"]) + ":" + str(source.get("sha256", ""))
                if source.get("upload_id")
                else source.get("doi") or source.get("work_id")
            )
            # URLs are case-sensitive; distinct web pages must retain distinct identities.
            durable_identity = (
                str(identifier).strip().lower() if identifier else str(source.get("url") or "")
            )
            # The same published chapter may be read through a measurement or the library.
            public_chapter = chapter.get("url") or (source.get("url") if not identifier else None)
            identity = ("url", public_chapter) if public_chapter else (
                durable_identity,
                # Title metadata is the fallback when no durable work identifier was saved.
                "" if durable_identity else str(source.get("title", "")),
                "" if durable_identity else str(source.get("authors", "")),
                "" if durable_identity else str(source.get("year", "")),
                str(chapter.get("id") or chapter.get("title") or ""),
            )
            # A confirmed contribution takes precedence over a file, container
            # DOI or URL. Titles alone never establish an equivalence.
            if work:
                identity = ("doi", normalized_doi(work["doi"])) if normalized_doi(work.get("doi")) else (
                    "work", work["work_id"]
                )
            elif not chapter and not source.get("upload_id") and (
                durable := normalized_doi(source.get("doi")) or normalized_doi(source.get("url"))
            ):
                identity = ("doi", durable)
            elif not durable_identity and not chapter:
                identity = ("unidentified", item.reference)
            citation = chapter.get("citation") or source.get("citation")
            if work:
                authors = [
                    " ".join(str(author[k]) for k in ("given", "family") if author.get(k))
                    or author.get("name") or author.get("literal", "")
                    if isinstance(author, dict) else str(author)
                    for author in work.get("authors") or []
                ]
                text = list(dict.fromkeys(filter(None, [
                    *authors, str(work["year"]) if work.get("year") else None,
                    work.get("title"), work.get("venue"), work.get("chapter"), work.get("pages"),
                    work.get("doi"), chapter.get("url") or source.get("url"),
                    source.get("filename"), *entries(context.get("location")),
                ])))
            elif citation:
                locator = context.get("location") or {}
                url = chapter.get("url") or source.get("url")
                doi = source.get("doi")
                upload = []
                if source.get("upload_id"):
                    upload = list(entries({
                        key: source[key] for key in ("authors", "year", "title") if key in source
                    }))
                    upload.append(source.get("filename"))
                text = list(dict.fromkeys(filter(None, [
                    citation, *upload, url, doi if url != f"https://doi.org/{doi}" else None,
                    *entries(locator),
                ])))
            else:
                text = list(dict.fromkeys(entries(context)))
                # A PDF producer may put the local source filename in the title.
                # Keep the acquired copy intact and defer to verified work metadata above.
                title = source.get("title")
                if (
                    source.get("kind") == "web" and source.get("url")
                    and isinstance(title, str)
                    and re.fullmatch(r"Microsoft Word\s*[-–]\s*.+\.docx?", title.strip(), re.I)
                ):
                    text = [entry for entry in text if entry != title]
            if not text:
                continue
            refs, bibliography = sources.setdefault(identity, ({}, []))
            location = context.get("location") or context.get("hit")
            if not location and context is not source:
                content = context.get("content")
                if isinstance(content, dict):
                    location = content.get("location") or content.get("hit") or content
            locations = refs.setdefault(item.reference, [])
            for key, label in (("page_label", "印刷页"), ("section", "小节"), ("table", "表"), ("example", "例")):
                if position := (work.get("locator") or {}).get(key):
                    entry = f"{label}：{position}"
                    locations.append(entry)
                    text.append(entry)
            if isinstance(location, dict) and location.get("table"):
                table = "表：" + str(location["table"])
                if table not in locations:
                    locations.append(table)
            if isinstance(location, dict) and location.get("section_path"):
                if "小节：" + location["section_path"][-1] not in locations:
                    locations.append("小节：" + " / ".join(location["section_path"]))
            if isinstance(location, dict) and isinstance(location.get("section"), str):
                section = "小节：" + location["section"]
                if section not in locations:
                    locations.append(section)
            for field in dict.fromkeys(entries(location)):
                if field.startswith(("页码：", "行号：")) and field not in locations:
                    locations.append(field)
            if source.get("upload_id") and isinstance(location, dict):
                url = source.get("url")
                original = UPLOAD_URL.fullmatch(url) if isinstance(url, str) else None
                page = location.get("page_start")
                if original and type(page) is int and page > 0:
                    text.append(f"{original[1]}/original#page={page}")
            bibliography.extend(entry for entry in text if entry not in bibliography)
    return list(sources.values())


def literature_sources(evidence):
    return [(list(refs), bibliography) for refs, bibliography in _literature_sources(evidence)]


def report_source_reading(item):
    """A citation selects one saved source, rather than a search collection or write."""
    if item is None or item.reading_scope in {"title_only", "citation_only", "catalogue"}:
        return False
    pointer = (item.source_reference or item.reference).partition("#")[2]
    if pointer and pointer != "/data" and not pointer.startswith("/data/"):
        return False
    if item.tool in {"literature.keyword", "literature.hybrid", "literature.search"}:
        if not re.fullmatch(
            r"/data/items/(0|[1-9][0-9]*)(?:/(?:context|hit)(?:/.*)?)?", pointer
        ):
            return False
    elif item.tool not in {
        "literature.read", "literature.contents", "literature.quote", "literature.web",
        "variables.read", "variables.source", "web.fetch", "research.files",
    }:
        return False
    if item.tool == "variables.read" and item.reading_scope != "measurement_definition":
        return False
    return len(_literature_sources([item])) == 1


def _source_citation(item):
    """An explicit link to an observed work can be cited without asserting a text read."""
    if report_source_reading(item):
        return True
    if not item or item.tool not in {"literature.web", "web.fetch"}:
        return False
    pointer = (item.source_reference or item.reference).partition("#")[2]
    return (item.reading_scope in {"citation_only", "title_only"}
            and pointer in {"", "/data", "/data/value"}
            and isinstance(item.value, dict) and (item.value.get("source") or {}).get("url")
            and len(_literature_sources([item])) == 1)


def report_source_issues(draft, evidence, *, annotate=False):
    """Check explicitly sourced claims against the frozen source projections."""
    items = {item.reference: item for item in evidence}
    issues = []
    for path, claim in draft.located_claims():
        if claim.basis != "source" and not claim.source_refs and not claim.method_references:
            continue
        invalid = [
            reference for reference in dict.fromkeys(claim.source_refs)
            if not _source_citation(items.get(reference))
        ]
        reasons = [
            (reference, "Use an exact saved source reading or a selected search passage for this "
             "source_refs entry. Calculation, record, retention and search collection receipts "
             "do not identify a source reading.")
            for reference in invalid
        ]
        methods = {url for url in claim.method_references if url in items and items[url].tool == "method.reference"}
        reasons.extend(
            (url, "Select a canonical URL from method_references. For other works attach a "
             "saved source reading in source_refs.")
            for url in dict.fromkeys(claim.method_references) if url not in methods
        )
        method_attribution = methods and not (claim.evidence_refs or claim.analysis_fact_refs)
        if claim.basis == "source" and not claim.source_refs and not method_attribution and not any(
            report_source_reading(items.get(reference)) for reference in claim.evidence_refs
        ):
            reasons.append((None, "Attach the claimed source using source_refs. If the paragraph "
                            "only describes this study's calculations or interpretation, revise "
                            "its prose and basis to describe that support accurately."))
        issues.extend(
            {"claim_path": path, "excerpt": claim.text[:100], "reference": reference, "reason": reason}
            for reference, reason in reasons
        )
        if annotate:
            claim.citation_issues = [reason for _, reason in reasons]
            claim.citation_status = "unresolved" if reasons else "resolved"
    return issues


def render_narrative(
    materials, results, created, technical, *, warnings=(), predictive_figures=None
):
    from grammosaic.app.code_reports import (
        FIGURE_MEDIA_TYPES,
        render_saved_artifact,
        render_weighted_sources,
    )
    from grammosaic.app.report_figures import render_figure, render_predictive_figure

    draft = ReportDraft.model_validate(materials.narrative)
    citations = {}
    for item in materials.evidence:
        for index, result in enumerate(results.values(), start=1):
            if item.binding.get("analysis_result") == result["id"]:
                citations[item.reference] = (f"report-result-{index}", f"分析 {index}")
    comparisons = []
    from grammosaic.app.report_quantities import quantity_text
    for item in materials.evidence:
        if item.tool != "analysis.model_comparison":
            continue
        value = item.value
        if not isinstance(value, dict) or "elpd_new_minus_old" not in value:
            continue
        index = len(comparisons) + 1
        citations[item.reference] = (f"report-comparison-{index}", f"模型比较 {index}")
        comparisons.append((value, item.quantity_readings))
    evidence_by_ref = {item.reference: item for item in materials.evidence}
    cited_refs = {
        reference
        for claim in draft.claims()
        for reference in (claim.source_refs or claim.evidence_refs)
        if (
            claim.citation_status != "unresolved"
            or _source_citation(evidence_by_ref.get(reference))
        )
    }
    cited_refs.update(url for claim in draft.claims() for url in claim.method_references)
    quantity_notes = {}
    for claim in draft.claims():
        for ref in dict.fromkeys([*claim.evidence_refs, *claim.analysis_fact_refs]):
            item = evidence_by_ref.get(ref)
            if not item or not item.quantity_readings:
                continue
            if item.tool == "analysis.model_comparison" and isinstance(item.value, dict):
                continue  # The complete comparison already has a linked report section.
            identity = tuple(q.model_dump_json() for q in item.quantity_readings)
            index, _ = quantity_notes.setdefault(
                identity, (len(quantity_notes) + 1, item.quantity_readings)
            )
            citations[ref] = (f"report-quantity-{index}", f"数值依据 {index}")
    bibliography = _literature_sources(
        [item for item in materials.evidence if item.reference in cited_refs]
    )
    reading_links = {}
    for index, (references, _) in enumerate(bibliography, start=1):
        for ordinal, (reference, locations) in enumerate(references.items(), 1):
            label = f"文献 {index}"
            item = evidence_by_ref[reference]
            if item.tool == "method.reference":
                label = f"方法文献 {index}"
            elif author := _author_year(item):
                label = author
            if item.reading_scope in {"citation_only", "title_only"}:
                label += "（仅书目信息）"
            if item.reading_scope == "search_snippet":
                origins = (item.value or {}).get("text_origins", {}).values()
                label += (
                    "（检索服务概述）" if set(origins) == {"search_service_summary"}
                    else "（检索摘录）" if set(origins) == {"search_result_excerpt"}
                    else "（检索所得）"
                )
            passages = [t for t in item.workbench_objects if t.kind == "passage"]
            if passages and item.reading_scope not in {"citation_only", "title_only", "search_snippet"}:
                anchor = f"report-source-{index}-reading-{ordinal}"
                short = _reading_label(item, ordinal)
                reading_links[reference] = (index, anchor, short, locations, passages)
                citations.setdefault(reference, []).append((anchor, f"{label}　{short}"))
                continue
            if locations:
                positions = {}
                for location in locations:
                    unit, _, value = location.partition("：")
                    positions.setdefault(unit, []).append(value)
                position = "；".join(
                    unit + "：" + "、".join(values) for unit, values in positions.items()
                )
                label += f"（{position}）"
            citations.setdefault(reference, []).append((f"report-source-{index}", label))
    limitations = research_limits(materials, has_authored_limits=True)
    warnings_html = observed_limits(results, warnings, materials)
    show_limits = bool(draft.limitations or limitations or warnings_html or results)
    pieces = [
        '<header><p class="report-eyebrow">Grammosaic · 研究报告</p>',
        "<h1>" + escape(draft.title) + "</h1>",
        '<p class="report-meta">' + escape(created) + "</p></header>",
        '<nav aria-label="报告目录">'
        + ('<a href="#research-introduction">问题与背景</a>' if draft.introduction else "")
        + ('<a href="#research-process">材料与方法</a>' if draft.process else "")
        + ('<a href="#research-findings">发现</a>' if draft.findings else "")
        + '<a href="#research-answer">结论</a>'
        + ('<a href="#research-limitations">限制</a>' if show_limits else "")
        + ('<a href="#research-sources">文献</a>' if bibliography else "")
        + ('<a href="#research-methods">分析概览与细节</a>' if technical else "")
        + "</nav>",
    ]
    if getattr(materials, "delegations", []) and not results and not materials.code_artifacts:
        pieces.append(
            '<p class="qualification">本次尚无已完成的模型结果。'
            "这是部分进度报告，记录已完成工作与尚未解决的问题。</p>"
        )
    frozen_records = {record.id: record for record in getattr(materials, "records", ())}
    weighted_sources = {}
    attachment_positions = {}

    def comparison_captions(item):
        captions = []
        for ref in item.comparison_refs:
            record = frozen_records.get(ref.record_id)
            if record is None or ref.comparison_index >= len(record.key_comparisons):
                raise ReportContentError(
                    f"Comparison {ref.record_id}[{ref.comparison_index}] is unavailable in this study. "
                    "Read the saved record and use an index from its key_comparisons."
                )
            comparison = record.key_comparisons[ref.comparison_index]
            captions.append(comparison.caption)
            if getattr(comparison, "weighting", None):
                weighted_sources[comparison.model_dump_json()] = comparison
        return captions

    judgment_locations = {}
    for citation in getattr(materials, "judgment_citations", ()):
        judgment_locations.setdefault(citation.claim_path, []).append(citation)

    def judgment_markers(path):
        return "".join(
            f'<span data-cited-judgment="{escape(cite.record_id, quote=True)}" '
            f'data-citation-key="{escape(cite.key, quote=True)}"></span>'
            for cite in judgment_locations.get(path, ())
        )

    def history_label(path):
        historical = [
            frozen_records[cite.record_id] for cite in judgment_locations.get(path, ())
            if cite.use == "historical"
        ]
        if not historical:
            return ""
        titles = "、".join(f"《{escape(item.title or item.summary or item.text)}》"
                          for item in historical)
        return f'<p class="qualification past-judgment">回顾当时的判断　{titles}</p>'

    def workbench_link(target, label):
        address = escape(target.model_dump_json(exclude_none=True), quote=True)
        return f'<span hidden data-workbench-object="{address}">{escape(label)}</span>'

    run_titles, chart_titles = {}, {}
    for saved in getattr(materials, "code_artifacts", ()):
        run_id = saved.get("run_id")
        if not run_id:
            continue
        if title := (saved.get("execution") or {}).get("title"):
            run_titles[run_id] = title
        if title := (saved.get("view_manifest") or {}).get("title"):
            chart_titles[run_id, saved["name"]] = title

    def link_label(target):
        if target.kind == "common_sample":
            focus = target.sample_reading
            return "查看共同样本" + (
                "（每种语言等权）" if focus and focus.weighting == "equal_language" else ""
            )
        if target.kind in {"job", "input", "inquiry"}:
            return {"job": "查看冻结输入", "input": "查看运行时输入", "inquiry": "查看问题或概念"}[
                target.kind
            ]
        if target.kind == "record":
            if not target.pointer:
                return "查看原判断"
            index = target.pointer.removeprefix("/key_comparisons/")
            comparisons = getattr(frozen_records.get(target.id), "key_comparisons", ())
            if index.isdecimal() and int(index) < len(comparisons):
                scope = getattr(comparisons[int(index)], "scope", None)
                if scope:
                    return f"查看比较依据（{scope}）"
            return "查看比较依据"
        if target.kind in {"passage", "measurement", "message", "observation"}:
            return {
                "passage": "查看来源原文",
                "measurement": "查看测量定义",
                "message": "查看研究原话",
                "observation": "查看原始读件",
            }[target.kind]
        if target.kind == "result":
            return "打开原分析结果"
        if target.selection_ids:
            return f"查看图中选区（{len(target.selection_ids)} 项）"
        if target.row_indices:
            return f"查看原表选区（{len(target.row_indices)} 行）"
        if target.artifact_name:
            title = chart_titles.get((target.id, target.artifact_name))
            return f"查看图表《{title}》" if title else f"查看 {target.artifact_name}"
        title = run_titles.get(target.id)
        return f"查看分析《{title}》" if title else "查看代码运行"

    def render_claim(claim, path):
        objects = {}
        for ref in [
            *claim.evidence_refs,
            *claim.analysis_fact_refs,
            *getattr(claim, "source_refs", ()),
        ]:
            if item := evidence_by_ref.get(ref):
                for target in item.workbench_objects:
                    if target.kind == "passage" and ref in reading_links:
                        continue
                    if target.kind in {
                        "code",
                        "common_sample",
                        "result",
                        "passage",
                        "measurement",
                        "record",
                        "message",
                        "observation",
                        "inquiry",
                        "job",
                        "input",
                    }:
                        objects[target.model_dump_json(exclude_none=True)] = target
        for comparison in claim.comparison_refs:
            target = RecordTarget(
                kind="record",
                id=comparison.record_id,
                pointer=f"/key_comparisons/{comparison.comparison_index}",
            )
            objects[target.model_dump_json(exclude_none=True)] = target
        for choice in claim.judgment_uses:
            target = RecordTarget(kind="record", id=choice.record_id)
            objects[target.model_dump_json(exclude_none=True)] = target
        links = [workbench_link(target, link_label(target)) for target in objects.values()]
        body = history_label(path) + claim_html(claim, citations, workbench_links=links)
        return body + judgment_markers(path) + "".join(
            '<p class="comparison-reading">' + escape(text) + "</p>"
            for text in comparison_captions(claim)
        )

    def caption_links(selection, path):
        for choice in selection.judgment_uses:
            target = RecordTarget(kind="record", id=choice.record_id)
            pieces.append(workbench_link(target, link_label(target)))
        for comparison in selection.comparison_refs:
            target = RecordTarget(kind="record", id=comparison.record_id,
                                  pointer=f"/key_comparisons/{comparison.comparison_index}")
            pieces.append(workbench_link(target, link_label(target)))
        pieces.append(judgment_markers(path))

    def caption(selection):
        return " ".join(filter(None, [selection.caption, *comparison_captions(selection)]))

    if draft.introduction:
        pieces.append('<section id="research-introduction"><h2>研究问题与背景</h2>')
        pieces.extend(render_claim(claim, f"introduction[{i}]") for i, claim in enumerate(draft.introduction))
        pieces.append("</section>")
    if draft.process:
        pieces.append('<section id="research-process"><h2>研究材料与方法</h2>')
        pieces.extend(render_claim(claim, f"process[{i}]") for i, claim in enumerate(draft.process))
        pieces.append("</section>")
    if draft.findings:
        pieces.append('<section id="research-findings"><h2>主要发现</h2>')
    figures = {}
    chart_tables = {
        item["chart_data_key"]: item["chart_data"]
        for item in getattr(materials, "code_artifacts", [])
        if "chart_data" in item
    }
    rendered_chart_tables = set()

    def add_figure(key, render, *, source="", caption="", subsequent_caption=""):
        if key in figures:
            number = figures[key]
            pieces.append(f'<p>参见<a href="#report-figure-{number}">图 {number}</a>。</p>')
            if subsequent_caption:
                pieces.append(f'<p class="figure-caption">{escape(subsequent_caption)}</p>')
            return
        try:
            figure = render()
        except ValueError as error:
            raise ReportContentError(str(error)) from error
        number = len(figures) + 1
        figures[key] = number
        pieces.append(
            f'<div id="report-figure-{number}" class="report-figure">'
            f'<p class="figure-number">图 {number}</p>'
            + figure
            + (f'<p class="figure-caption">{escape(caption)}</p>' if caption else "")
            + (f'<p class="figure-source">{escape(source)}</p>' if source else "")
            + "</div>"
        )

    for n, finding in enumerate(draft.findings):
        pieces += [
            '<article class="finding"><h3>' + escape(finding.title) + "</h3>",
            render_claim(finding.claim, f"findings[{n}].claim"),
        ]
        for i, selection in enumerate(finding.figures):
            path = f"findings[{n}].figures[{i}]"
            pieces.append(history_label(path))
            if selection.result_handle not in results:
                raise ReportContentError("图表必须引用本次报告中已完成的原结果。")
            source = figure_source(materials, results[selection.result_handle])
            result_link = workbench_link(RecordTarget(kind="result", id=selection.result_handle), "打开原分析结果")
            if selection.kind == "predictive":
                saved_check = (
                    (predictive_figures or {})
                    .get(selection.result_handle, {})
                    .get(selection.predictive_kind)
                )
                if saved_check is None:
                    raise ReportContentError("图表必须引用本次报告已保存的预测检查。")
                add_figure(
                    (
                        "predictive",
                        selection.result_handle,
                        selection.predictive_kind,
                        selection.check_id,
                        selection.variable_id,
                    ),
                    partial(
                        render_predictive_figure,
                        saved_check,
                        check_id=selection.check_id,
                        variable_id=selection.variable_id,
                    ),
                    source=source,
                    caption=caption(selection),
                    subsequent_caption=caption(selection) if selection.comparison_refs else "",
                )
                pieces.append(result_link)
                caption_links(selection, path)
                continue
            add_figure(
                ("result", selection.model_dump_json(exclude={"caption", "comparison_refs", "judgment_uses"})),
                partial(
                    render_figure,
                    results[selection.result_handle],
                    selection.model_dump(mode="json"),
                ),
                source=source,
                caption=caption(selection),
                subsequent_caption=caption(selection) if selection.comparison_refs else "",
            )
            pieces.append(result_link)
            caption_links(selection, path)
        for i, selected in enumerate(finding.artifacts):
            path = f"findings[{n}].artifacts[{i}]"
            pieces.append(history_label(path))
            saved = next(
                (
                    item
                    for item in materials.code_artifacts
                    if item.get("run_id") == selected.run_id and item["name"] == selected.name
                ),
                None,
            )
            if saved is None:
                raise ReportContentError("代码图表必须引用本研究已保存的真实产物。")
            for value in saved.get("weighted_comparisons", []):
                comparison = ResolvedKeyComparison.model_validate(value)
                weighted_sources[comparison.model_dump_json()] = comparison
            render_artifact = partial(
                render_saved_artifact,
                saved,
                caption(selected),
                chart_tables=chart_tables,
                rendered_chart_tables=rendered_chart_tables,
            )

            if saved["media_type"] in FIGURE_MEDIA_TYPES:
                add_figure(("code", selected.model_dump_json()), render_artifact)
            else:
                attachment_positions.setdefault((selected.run_id, selected.name), len(pieces))
                pieces.append(render_artifact())
            pieces.append(workbench_link(
                RecordTarget(kind="code", id=selected.run_id, artifact_name=selected.name),
                "打开工作台原图" if saved["media_type"] in FIGURE_MEDIA_TYPES else "打开工作台原件",
            ))
            caption_links(selected, path)
        for i, selected in enumerate(finding.visualizations):
            path = f"findings[{n}].visualizations[{i}]"
            pieces.append(history_label(path))
            key = selected.saved_view_key()
            saved = next(
                (item for item in materials.code_artifacts if item.get("visualization_key") == key),
                None,
            )
            if saved is None:
                raise ReportContentError("领域图必须引用本研究已保存的原视图。")
            add_figure(
                ("visualization", selected.model_dump_json()),
                partial(render_saved_artifact, saved, caption(selected)),
            )
            pieces.append(workbench_link(VisualizationReference(
                visualization_id=selected.visualization_id, reading=selected.reading,
                object_keys=selected.object_keys or None,
            ), "打开原探索视图"))
            caption_links(selected, path)
        pieces.append("</article>")
    if draft.findings:
        pieces.append("</section>")
    pieces.extend(
        [
            '<section id="research-answer"><h2>结论</h2>',
            render_claim(draft.answer, "answer"),
            "</section>",
        ]
    )
    if show_limits:
        pieces.append('<section id="research-limitations"><h2>解释范围与限制</h2>')
        for i, claim in enumerate(draft.limitations):
            pieces.append(render_claim(claim, f"limitations[{i}]"))
        pieces.append(limitations)
        pieces.append(warnings_html)
        if results and not draft.limitations:
            pieces.append("<p>这些结果描述本次资料与所设条件下的关联，不能直接解释为因果关系。</p>")
        pieces.append("</section>")
    if weighted_sources:
        attachments = {}
        for key, index in attachment_positions.items():
            anchor = f"comparison-source-{len(attachments) + 1}"
            pieces[index] = f'<div id="{anchor}">{pieces[index]}</div>'
            attachments[key] = anchor
        pieces.extend(render_weighted_sources(item, attachments) for item in weighted_sources.values())
    if comparisons:
        pieces.append("<section><h2>同样本模型比较</h2>")
        for index, (value, readings) in enumerate(comparisons, start=1):
            pieces.append(f'<article id="report-comparison-{index}"><h3>模型比较 {index}</h3>')
            for side, label in (("old", "原方案"), ("new", "对照方案")):
                if side not in value:
                    continue
                original = value[side]["input"]
                pieces.append(
                    "<p>"
                    + label
                    + "："
                    + escape(method_summary(original["specification"]))
                    + "</p>"
                )
            for reading in readings:
                pieces.append("<p>" + escape(quantity_text(reading)) + "</p>")
            if value.get("comparable") is False:
                pieces.append("<p>两项分析缺少可直接比较的留出预测评分。</p>")
            pieces.append(
                "<ul>"
                + "".join(
                    "<li>" + escape(reason) + "</li>"
                    for reason in [*value["reasons"], *value["limitations"]]
                )
                + "</ul></article>"
            )
        pieces.append("</section>")
    if quantity_notes:
        pieces.append("<section><h2>数值依据</h2>")
        for index, readings in quantity_notes.values():
            body = "".join("<p>" + escape(quantity_text(q)) + "</p>" for q in readings)
            pieces.append(
                f'<article id="report-quantity-{index}"><h3>数值依据 {index}</h3>{body}</article>'
            )
        pieces.append("</section>")
    if bibliography:
        pieces.append('<section id="research-sources"><h2>文献与来源</h2><ol>')
        for index, (_, entries) in enumerate(bibliography, start=1):
            rows = []
            positioned = set()
            for number, anchor, short, locations, passages in reading_links.values():
                if number != index:
                    continue
                positioned.update(locations)
                titles = "；".join(dict.fromkeys(locations))
                links = " ".join(
                    workbench_link(target, "查看保存原文" if len(passages) == 1 else f"查看原文 {i}")
                    for i, target in enumerate(passages, 1)
                )
                rows.append(
                    f'<div class="source-position" id="{anchor}"><strong>{escape(short)}</strong>'
                    + links + (f"<small>{escape(titles)}</small>" if titles else "") + "</div>"
                )
            pieces.append(
                f'<li id="report-source-{index}">'
                + "；".join(source_entry(entry) for entry in entries if entry not in positioned)
                + "".join(rows)
                + "</li>"
            )
        pieces.append("</ol></section>")
    if technical:
        pieces.extend(
            [
                '<section id="research-methods"><h2>分析概览与细节</h2>',
                "<details><summary>展开原分析、完整设定与诊断读数</summary>",
                technical,
                "</details></section>",
            ]
        )
    return report_navigation("".join(pieces))


def report_navigation(html):
    """Give each citation an exact, CSS-selected return route at its destination."""
    targets = set(re.findall(r'<[^>]+\sid="([^"<>]+)"', html))
    origins = {}

    def link(match):
        anchor, attributes, label = match.groups()
        if anchor not in targets:
            return f'<span class="citation-unavailable">{label}（定位未收录）</span>'
        if not anchor.startswith("report-"):
            return match.group(0)
        number = sum(map(len, origins.values())) + 1
        origin = f"report-citation-{number}"
        while origin in targets or f"report-location-{number}" in targets:
            number += 1
            origin = f"report-citation-{number}"
        location = f"report-location-{number}"
        targets.update((origin, location))
        origins.setdefault(anchor, []).append((origin, location))
        return (
            f'<a id="{origin}" href="#{location}" data-report-target="{anchor}"'
            f"{attributes}>{label}</a>"
        )

    html = re.sub(r'<a href="#([^"<>]+)"([^>]*)>(.*?)</a>', link, html, flags=re.S)
    for anchor, links in origins.items():
        returns = "".join(
            f'<span id="{location}" class="citation-location" tabindex="-1"></span>'
            f'<a class="citation-return" href="#{origin}">返回正文</a>'
            for origin, location in links
        )
        html = re.sub(
            rf'(<[^>]+\sid="{re.escape(anchor)}"[^>]*>)',
            lambda match, returns=returns: match.group(0) + returns,
            html,
            count=1,
        )
    return html


NARRATIVE_STYLE = """
body{max-width:1020px;margin:0 auto;padding:44px 52px;background:#fff;
font:17px/1.8 system-ui,-apple-system,sans-serif;color:#333333;overflow-wrap:anywhere}
h1{font-size:2rem;line-height:1.35;max-width:28em;margin:.5rem 0 1rem}
h2{font-size:1.4rem;margin:0 0 1.1rem}h3{font-size:1.12rem;line-height:1.5}
nav{position:sticky;top:0;background:#fff;z-index:1;display:flex;gap:24px;flex-wrap:wrap;
border-block:1px solid #dddddd;
padding:14px 0;margin:24px 0}
nav a,a{color:#365d7b;text-underline-offset:3px}
section[id]{padding:24px 0;border-bottom:1px solid #e6e6e6;scroll-margin-top:16px}
.report-eyebrow,.report-meta{font-size:.8rem;color:#666666}
.report-eyebrow{letter-spacing:.1em}.research-question{font-size:1.1rem;font-weight:600}
[id]{scroll-margin-top:100px}
:target:not(.citation-location),[id]:has(>.citation-location:target){
outline:2px solid #c47a18;outline-offset:5px;
background:#fbf1df}
.citation-location{display:block;height:0;outline:none;background:none}
.citation-return{display:none;font-size:.75rem;font-weight:400;float:right;margin-left:1rem}
.citation-location:target+.citation-return{display:inline}
.source-position{border-left:2px solid #d6d1c8;padding:6px 12px;margin:12px 0;font-size:.92rem}
.source-position strong{margin-right:16px}.source-position small{display:block;color:#625c54}
.source-position:has(>.citation-location:target){border-color:#d99423;outline:0}
.citation-unavailable{font-size:.8rem;color:#666666}
@media print{nav,.citation-return{display:none}details{display:block}}
.report-claim p{margin:.6rem 0}.evidence-links{font-size:.8rem}
.qualification{border-left:3px solid #dddddd;padding-left:14px;color:#555555}
.finding{margin:24px 0 36px}.sample-card{border:1px solid #dddddd;
border-radius:10px;padding:16px 22px;margin:20px 0}
.sample-card h3{margin:0}.sample-counts{display:flex;flex-wrap:wrap;gap:40px;margin:16px 0}
.sample-counts dd{font-size:1.6rem;margin:0;font-variant-numeric:tabular-nums}
.sample-counts dt{font-size:.8rem;color:#666666}.sample-card p{font-size:.9rem;margin:.5rem 0}
figure{margin:24px 0;padding:16px;border:1px solid #dddddd;border-radius:10px}
svg{display:block;width:100%;height:auto}figcaption{font-size:.85rem;color:#555555}
table{border-collapse:collapse;width:100%;margin:1rem 0;font-size:.88rem}
th,td{border-bottom:1px solid #dddddd;padding:.65rem;text-align:left}
thead{background:#f5f5f5}details{margin:1rem 0}summary{cursor:pointer;color:#444444}
dd{margin-bottom:.6rem}
.observed-limits{background:#f5f5f5;padding:12px 20px;border-radius:8px}
@media(max-width:700px){body{padding:24px 18px;font-size:16px}h1{font-size:1.6rem}
nav{gap:14px}.sample-counts{gap:24px}figure{padding:8px}}
@media print{body{padding:0;max-width:none}nav{display:none}
figure,.sample-card{break-inside:avoid}a{color:inherit;text-decoration:none}}
"""
