"""Question-led report content; prose cites observations, figures use saved numbers."""

import re
from collections import Counter
from functools import partial
from html import escape
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import Field, JsonValue, model_validator

from grammosaic.app.report_comparisons import render_comparisons
from grammosaic.platform.contracts import Model
from grammosaic.research.bibliography import attribution, selection_key
from grammosaic.research.bibliography import doi as normalized_doi
from grammosaic.research.cited_objects import cited_objects, selected_judgment
from grammosaic.research.claims import Claim
from grammosaic.research.judgment_state import JudgmentKind
from grammosaic.research.key_comparisons import ComparisonRef, ResolvedKeyComparison
from grammosaic.research.library_readings import library_reading, library_receipt
from grammosaic.research.objects import RecordTarget, VisualizationReference, VisualizationView
from grammosaic.research.quantity_readings import CitedQuantity, cited_quantities
from grammosaic.research.report_evidence import located_claims, located_parts, report_link_labels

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


class ReportJudgmentUse(Model):
    record_id: str = Field(
        min_length=1, description="Saved finding ID from the research context or a reading."
    )
    question_id: str | None = Field(default=None, description="Its application when shared.")
    use: Literal["current", "historical"] = "current"


class ComparisonSelection(Model):
    result_refs: list[str] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Named scientific readings for this caption or claim. Use the result_ref "
        "from code.artifact with result_keys. The edition prints the saved values, scope, "
        "applicable diagnostics and methods. In prose, evidence_refs also accept these readings.",
    )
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


SourceUse = Literal["lead", "bibliography", "method", "passage", "author_view", "empirical"]
_WORK_ONLY = {"lead", "bibliography"}


class ReportClaim(Claim, ComparisonSelection):
    judgment_kind: JudgmentKind | None = Field(default=None, exclude_if=lambda v: v is None)
    source_use: SourceUse | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="What this claim asks a citation to support. Use method for a method "
        "attribution alone, lead or bibliography for discovery and identification, passage "
        "for observed wording, author_view for an author's interpretation and empirical "
        "for a reported study result. A source claim defaults to passage. Report this study's "
        "own calculations as program_fact, even when citing a published method.",
    )
    method_references: list[str] = Field(
        default_factory=list,
        description="Canonical URLs from method_references for the published methods used in "
        "this paragraph. Use source_refs for other works read during this study.",
    )
    source_refs: list[str] = Field(
        default_factory=list,
        description="Cite exact readings of literature (including uploads marked literature), "
        "web pages or definitions. An observed URL supports bibliography only. Put uploaded "
        "data, its accompanying notes and this study's calculations in evidence_refs.",
    )

    @model_validator(mode="before")
    @classmethod
    def accept_shared_claim(cls, value):
        return value.model_dump() if isinstance(value, Claim) and not isinstance(value, cls) else value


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
        return self.model_dump_json(
            exclude={"caption", "comparison_refs", "judgment_uses", "result_refs"}
        )


class ReportFinding(Model):
    title: str = Field(min_length=1)
    claim: ReportClaim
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
        return located_claims(self)

    def located_parts(self):
        return located_parts(self)

    def judgment_record_ids(self):
        return {
            ref.record_id for _, part in self.located_parts()
            for ref in (*part.comparison_refs, *part.judgment_uses)
        }


class ReportEvidence(Model):
    quantities: list[CitedQuantity] = Field(default_factory=list, exclude_if=lambda v: not v)
    judgment_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    judgment_question_id: str | None = Field(default=None, exclude_if=lambda v: v is None)
    workbench_objects: list[RecordTarget] = Field(default_factory=list, exclude_if=lambda v: not v)
    reference: str
    source_reference: str | None = None
    reading_scope: str | None = None
    access: (
        Literal["owner_upload", "collection", "web", "public_data", "method_catalogue"] | None
    ) = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )
    tool: str
    value: JsonValue = None
    research_id: str | None = None


def cited_method_evidence(draft):
    """Freeze only sources chosen for specific paragraphs, alongside their supported step."""
    from research_methods.method_references import reference_by_url

    references = dict.fromkeys(url for claim in draft.claims() for url in claim.method_references)
    for url in references:
        if source := reference_by_url(url):
            if url.startswith("https://doi.org/"):
                source["doi"] = url.removeprefix("https://doi.org/")
            yield ReportEvidence(
                reference=url,
                tool="method.reference",
                access="method_catalogue",
                value={"source": source},
            )


def _library_citation(selection):
    """Keep the selected unit's address and coverage, never surrounding text or index rows."""
    source = selection["source"]
    fields = {
        k: v for k, v in source.items()
        if k in (*BIBLIOGRAPHY_FIELDS, "work_id", "canonical_work_id", "reading_id", "file_sha256")
        and v is not None
    }
    if source.get("doi_conflict"):
        # Keep the ambiguity in the source snapshot, without issuing a disputed link.
        fields.pop("doi", None)
        fields.pop("bibliographic_url", None)
        fields["doi_conflict"] = True
    if chapter := source.get("chapter"):
        fields["chapter"] = {
            key: val for key, val in chapter.items()
            if key in (*BIBLIOGRAPHY_FIELDS, "id", "anchor", "page_idx")
        }
    position = selection["reading"].get("location") or {}
    location = {
        k: v for k, v in position.items()
        if k not in {"chapter", "section_path"}
    }
    return {"source": fields, **({"location": location} if location else {})}


def report_evidence(reference, artifact, resolved, *, literature=()):
    """Preserve source identity and only values consumed by report prose rendering."""

    from grammosaic.research.evidence_readings import selected_source_observation
    from grammosaic.research.passages import span_location, split_span

    tool = artifact["tool"]
    pointer = reference.partition("#")[2]
    base_path, span = split_span(pointer)
    value = resolved if not isinstance(resolved, (dict, list)) else None
    reading_scope = None
    text_origins = {}
    if tool == "research.files":
        from grammosaic.research.evidence_readings import upload_reading

        upload = upload_reading((artifact.get("data") or {}).get("value") or {}, base_path)
        value = ({"source": upload["source"], "location": upload["reading"]["location"]}
                 if upload else None)
        if value and re.fullmatch(r"/data/value/rows/[0-9]+", base_path):
            from grammosaic.research.source_excerpts import selected_excerpt

            excerpt = selected_excerpt(artifact, base_path, resolved)
            if excerpt and excerpt.row:
                value["location"] = {**value["location"], "row": excerpt.row.number}
    elif tool == "code.artifact":
        original = (artifact.get("data") or {}).get("value")
        # The run and file are also located by workbench_objects. A selected
        # scalar is itself part of the quotation, not a file-level overview.
        if isinstance(original, dict) and not (base_path and value is not None):
            value = {
                key: original[key] for key in ("run_id", "name", "view_title") if key in original
            }
    elif tool == "variables.read":
        from grammosaic.research.evidence_readings import selected_public_definition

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
            from grammosaic.research.publication import publication_origin

            source = publication_origin(details) or details.get("bibliography")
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
        from grammosaic.research.evidence_readings import public_document_reading

        reading = public_document_reading(artifact, reference.partition("#")[2])
        value = None
        if reading:
            value = {"source": reading["source"]}
    elif library_receipt(artifact) and (selection := library_reading(artifact, pointer)):
        value = _library_citation(selection)
        reading_scope = selection["reading"]["scope"]
    elif library_receipt(artifact) and pointer and not selected_source_observation(artifact, pointer):
        # Only an existing field may supply a bibliography. Never fall back to
        # the parent hit when the selected unit or text range does not exist.
        reading_scope = "citation_only"
        value = None
    elif tool.startswith("literature."):

        def bibliography(part):
            if isinstance(part, dict):
                if part.get("doi_conflict"):
                    return _library_citation({"source": part, "reading": {}})["source"]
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
        ancestors = [artifact]
        current = artifact
        for token in base_path[1:].split("/") if base_path else []:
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
    if not reading_scope and (
        tool.startswith("literature.") or tool in {"web.fetch", "research.files", "variables.source"}
    ):
        observation = selected_source_observation(artifact, pointer) or {}
        reading_scope = observation.get("scope")
        text_origins = observation.get("text_origins", {})
    if isinstance(value, dict) and value.get("source") and reading_scope:
        # Freeze the current attribution alongside the cited location. A later
        # correction changes future reports, never a published report's text.
        ref = None
        if tool == "literature.read" and selection_key(reference) == reference.partition("#")[0]:
            ref = artifact.get("object_ref")
        if tool == "web.fetch" or (tool == "literature.read" and not library_receipt(artifact)):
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
    objects = cited_objects(artifact, pointer, for_write=True)
    # Two readings of this sample can identify different pre-selection observations.
    if (
        tool == "workspace.read" and value is None and any(t.source_record for t in objects)
        and (title := (artifact["data"].get("evidence") or {}).get("title"))
    ):
        value = {"observation_title": title}
    judgment_id, question_id = selected_judgment(artifact, pointer)
    access = None
    if reading_scope and isinstance(value, dict) and (source := value.get("source")):
        original_source = (artifact.get("data") or {}).get("value") or {}
        kind = (
            (original_source.get("source") or {}).get("kind")
            if isinstance(original_source, dict)
            else None
        )
        if source.get("upload_id") or kind == "upload" or tool == "research.files":
            access = "owner_upload"
        elif kind == "web" or tool in {"web.fetch", "literature.web"}:
            access = "web"
        elif tool in {"variables.source", "variables.read"}:
            access = "public_data"
        else:
            access = "collection"
    return ReportEvidence(
        access=access,
        judgment_id=judgment_id,
        judgment_question_id=question_id,
        workbench_objects=objects,
        quantities=[
            q for q in cited_quantities(reference, artifact, base_path)
            if q.kind in {
                "sample_rate",
                "plotted_value",
                "table_cell",
                "coding_contrast",
                "sample_contrast",
            }
        ],
        reference=reference,
        tool=tool,
        reading_scope=reading_scope,
        value=value,
        research_id=artifact.get("research_id"),
    )


def claim_html(claim, citations, *, workbench_links=()):
    source_refs = getattr(claim, "source_refs", [])
    methods = getattr(claim, "method_references", [])
    refs = list(dict.fromkeys([*claim.evidence_refs, *source_refs, *methods]))
    destinations = dict.fromkeys(
        destination
        for ref in refs
        if ref in citations
        for destination in (
            citations[ref] if isinstance(citations[ref], list) else [citations[ref]]
        )
        if not source_refs or ref in source_refs or ref in methods or not destination[0].startswith("report-source-")
    )
    # Chapters of one atlas can have identical author, year and section.
    labels = Counter(label for _, label in destinations)

    def citation_link(anchor, label):
        if labels[label] > 1 and (source := re.match(r"report-source-(\d+)\b", anchor)):
            label += f"（文献 {source[1]}）"
        visible = escape(label, quote=True)
        return f'<a href="#{escape(anchor, quote=True)}" aria-label="{visible}">{visible}</a>'

    links = " ".join(citation_link(*destination) for destination in destinations)
    links = " ".join(filter(None, [links, *workbench_links]))
    body = PROSE.render(claim.text)
    use_label = {
        "lead": "检索线索",
        "bibliography": "书目定位",
        "author_view": "原作者的解释",
        "empirical": "原研究报告的结果",
    }.get(getattr(claim, "source_use", None)) or {
        "researcher_decision": "研究者判断",
        "inference": "本研究的解释",
    }.get(claim.basis)
    if getattr(claim, "judgment_kind", None) == "hypothesis":
        use_label = "待检验的假设"
    if links:
        if body.endswith("</p>\n"):
            body = body[: -len("</p>\n")] + f' <span class="evidence-links">{links}</span></p>\n'
        else:
            body += f'<p class="evidence-links">{links}</p>'
    return (
        '<div class="report-claim">'
        + (f'<span class="claim-purpose">{use_label}</span>' if use_label else "")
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


def research_limits(materials):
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
        parts.append("<h3>" + heading + "</h3>")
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
    return "".join(parts)


def _citation_scope(cite):
    # One edition freezes the underlying record. A different application of
    # that record is still a different argument, even with identical wording.
    return cite.record_id, cite.question_id, cite.decision_id, cite.scope_limit, cite.use


def _finding_credit(cite, record):
    """Use the edition's own finding and application, even after a later correction."""
    origin = getattr(record, "origin", None)
    if not origin:
        return None
    author = "Astra " if origin.actor == "assistant" else "研究者"
    use = next((u for u in record.question_uses if u.question_id == cite.question_id), None)
    if record.judgment_kind == "hypothesis":
        label = f"{author}提出的假设"
    elif record.basis == "program_fact":
        label = "计算结果"
    elif record.basis == "source":
        label = "原资料记载"
    elif record.basis == "inference" or record.judgment_kind == "interpretation":
        label = f"{author}提出的解释"
    else:
        label = f"{author}记录的判断"
    parts = [label]
    if use and use.question:
        parts.append(f"用于「{use.question}」")
    if use and use.researcher_confirmed:
        parts.append("研究者在本题采纳")
    if record.evidence_scope:
        parts.append(record.evidence_scope)
    elif (use.scope_basis if use else record.scope_basis) == "frozen":
        parts.append("仅限所引版本")
    return "　".join(parts)


def _local_limits(cite, record, records):
    if cite.use == "historical":
        return
    if cite.scope_limit:
        yield "适用范围", cite.scope_limit
    use = next((v for v in record.question_uses if v.question_id == cite.question_id), None)
    for cause in use.causes if use else record.fact_checks:
        yield "待复核", cause.reason
    for other in records.values():
        concern = other.concern
        if (
            not concern
            or concern.status not in {"open", "unavailable"}
            or other.status == "superseded"
            or other.action == "retire"
            or record.id not in other.challenges_record_ids
            or challenge_handled(other, records.values(), identity=record.id)
        ):
            continue
        yield "尚有异议", f"{concern.question}　{concern.conclusion_impact}"


class _JudgmentNotes:
    """Number recurring conditions in reading order, within this edition only."""

    def __init__(self, citations, records):
        self.records = records
        self.uses = Counter(map(_citation_scope, citations))
        self.numbers = {}

    def render(self, citations):
        paragraphs, references = [], []
        for cite in citations:
            if not (record := self.records.get(cite.record_id)):
                continue
            # An open objection or a narrowed scope must remain at this use,
            # even if its wording happens to match an ordinary condition.
            local = dict.fromkeys(_local_limits(cite, record, self.records))
            paragraphs.extend(
                f'<p class="qualification judgment-limit">{label}　{escape(text)}</p>'
                for label, text in local
            )
            excluded = {text for _, text in local}
            notes = [
                text for text in dict.fromkeys([
                    _finding_credit(cite, record), record.qualification, *record.limitations
                ])
                if text and text not in excluded
            ]
            if not notes:
                continue
            key = _citation_scope(cite)
            if number := self.numbers.get(key):
                references.append(f'<a href="#report-basis-{number}">说明 {number}</a>')
                continue
            label = ""
            if self.uses[key] > 1:
                number = self.numbers[key] = len(self.numbers) + 1
                label = f'<span class="basis-number">说明 {number}</span>　'
                paragraphs.append(f'<div id="report-basis-{number}" class="judgment-basis">')
            for text in notes:
                paragraphs.append(
                    f'<p class="qualification judgment-limit">{label}{escape(text)}</p>'
                )
                label = ""
            if key in self.numbers:
                paragraphs.append("</div>")
        if references:
            paragraphs.append('<p class="basis-links">参见' + "、".join(references) + "</p>")
        return "".join(paragraphs)


def challenge_handled(challenge, records, *, identity=None):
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
    relevant = {identity} if identity is not None else set(challenge.challenges_record_ids)
    return relevant <= handled - pending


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
        from grammosaic.research.source_locations import web_source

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
    original = value.get("source") or {}
    chapter = original.get("chapter") if (
        not value.get("work") or (original.get("work_id") and original.get("work_id") == work.get("work_id"))
    ) else None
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
    if year := contribution.get("year") or work.get("year") or original.get("year"):
        return f"{name}（{year}）"
    return name if value.get("work") or contribution is not work else ""


def access_label(access):
    label = {
        "owner_upload": "上传件，原件限本研究",
        "collection": "馆藏读件",
        "web": "网页读件",
        "public_data": "公开数据说明",
    }.get(access)
    return f"<small>　{label}</small>" if label else ""


def _whole_web_reading(item):
    return (
        item.tool in {"web.fetch", "literature.web"}
        and item.reading_scope == "page_read"
        and (item.source_reference or item.reference).partition("#")[2]
        in {"", "/data", "/data/value", "/data/value/passages", "/data/value/content"}
    )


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
        if _whole_web_reading(item):
            return "网页记录"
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
            # A retained container never replaces the contribution byline. A
            # corrected attribution on the chapter itself remains authoritative.
            if chapter and source.get("work_id") and work.get("work_id") == source["work_id"]:
                work = {}
            identifier = (
                "upload:" + str(source["upload_id"]) + ":" + str(source.get("sha256", ""))
                if source.get("upload_id")
                else source.get("work_id") or source.get("doi")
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
            # A plain web URL may serve many works. Only an explicit chapter URL
            # can link a database passage to the same contribution in the library.
            if work and not chapter.get("url"):
                identity = ("work", work["work_id"])
            elif not chapter and (library_id := source.get("canonical_work_id") or source.get("work_id")):
                identity = ("work", library_id)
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


def _source_use_issue(claim, items, methods):
    """A located citation establishes access at a scope, never entailment or independence."""
    use = claim.source_use or ("passage" if claim.basis == "source" else None)
    if not use:
        return
    readings = [items.get(r) for r in (claim.source_refs or claim.evidence_refs)]
    if use in _WORK_ONLY:
        if any(_source_citation(item) for item in readings):
            return
        return "Attach the observed bibliographic location or search lead in source_refs."
    if use == "method" and methods:
        return
    for item in readings:
        if not report_source_reading(item) or item.reading_scope == "search_snippet":
            continue
        if use in {"empirical", "author_view"} and item.reading_scope == "measurement_definition":
            continue
        return
    if use == "method":
        return "Attach the method's canonical URL in method_references or the method passage."
    return (
        "Attach the claimed source using source_refs. A method citation, catalogue entry or "
        "search snippet alone cannot establish the passage, author's position or empirical "
        "result. Attribute only the method with source_use=method or state the actual "
        "reading scope. Use program_fact for this study's own calculation."
    )


def _invalid_source_reason(item):
    if item and item.tool == "research.files" and isinstance(item.value, dict):
        source = item.value.get("source")
        if isinstance(source, dict) and source.get("purpose") == "data":
            return (
                "This upload is data. Move its reference to evidence_refs, preserving existing "
                "evidence. If this claim only reports a data record or calculation, use "
                "citation_edits with basis=program_fact, source_refs=[] and source_use=null. "
                "Keep researcher decisions distinct and retain any literature citations."
            )
    return (
        "Use an exact saved source reading or a selected search passage for this "
        "source_refs entry. Calculation, record, retention and search collection receipts "
        "do not identify a source reading."
    )


def report_source_issues(draft, evidence, *, annotate=False):
    """Check explicitly sourced claims against the frozen source projections."""
    items = {item.reference: item for item in evidence}
    issues = []
    for path, claim in draft.located_claims():
        if (
            claim.basis != "source"
            and not claim.source_use
            and not claim.source_refs
            and not claim.method_references
        ):
            continue
        invalid = [
            reference for reference in dict.fromkeys(claim.source_refs)
            if not _source_citation(items.get(reference))
        ]
        reasons = [(ref, _invalid_source_reason(items.get(ref))) for ref in invalid]
        methods = {url for url in claim.method_references if url in items and items[url].tool == "method.reference"}
        reasons.extend(
            (url, "Select a canonical URL from method_references. For other works attach a "
             "saved source reading in source_refs.")
            for url in dict.fromkeys(claim.method_references) if url not in methods
        )
        if not reasons and (issue := _source_use_issue(claim, items, methods)):
            reasons.append((None, issue))
        issues.extend(
            {"claim_path": path, "excerpt": claim.text[:100], "reference": reference, "reason": reason}
            for reference, reason in reasons
        )
        if annotate:
            claim.citation_issues = [reason for _, reason in reasons]
            claim.citation_status = "unresolved" if reasons else "resolved"
    return issues


def render_narrative(materials, created):
    from grammosaic.app.code_reports import (
        FIGURE_MEDIA_TYPES,
        render_saved_artifact,
    )

    draft = ReportDraft.model_validate(materials.narrative)
    citations = {}
    work_citations = {}
    evidence_by_ref = {item.reference: item for item in materials.evidence}
    # A single receipt can identify a work in one paragraph and supply
    # a quoted passage in another. The use belongs to the claim.
    cited_refs = set()
    reading_refs = set()
    for claim in draft.claims():
        cited_refs.update(claim.method_references)
        for ref in claim.source_refs or claim.evidence_refs:
            if claim.citation_status == "unresolved" and not _source_citation(
                evidence_by_ref.get(ref)
            ):
                continue
            cited_refs.add(ref)
            if claim.source_use not in _WORK_ONLY:
                reading_refs.add(ref)
    bibliography = _literature_sources(
        [item for item in materials.evidence if item.reference in cited_refs]
    )
    reading_links = {}
    for index, (references, _) in enumerate(bibliography, start=1):
        # The same locator can cover different passages. Keep the work-local
        # ordinal stable across paragraphs, the bibliography and backlinks.
        positions = {
            ref: _reading_label(evidence_by_ref[ref], ordinal)
            for ordinal, ref in enumerate(references, 1)
            if ref in reading_refs
            and any(target.kind == "passage" for target in evidence_by_ref[ref].workbench_objects)
        }
        occurrences = Counter(positions.values())
        for ordinal, (reference, locations) in enumerate(references.items(), 1):
            label = f"文献 {index}"
            item = evidence_by_ref[reference]
            if item.tool == "method.reference":
                label = f"方法文献 {index}"
            elif author := _author_year(item):
                label = author
            if item.reading_scope in {"citation_only", "title_only"}:
                label += "（仅书目信息）"
            if item.reading_scope == "abstract_only":
                label += "（仅核读摘要）"
            if item.reading_scope == "search_snippet":
                origins = (item.value or {}).get("text_origins", {}).values()
                label += (
                    "（检索服务概述）" if set(origins) == {"search_service_summary"}
                    else "（检索摘录）" if set(origins) == {"search_result_excerpt"}
                    else "（检索所得）"
                )
            passages = [t for t in item.workbench_objects if t.kind == "passage"]
            work_citations.setdefault(reference, []).append((f"report-source-{index}", label))
            if reference in positions and item.reading_scope not in {
                "citation_only", "title_only", "search_snippet",
            }:
                anchor = f"report-source-{index}-reading-{ordinal}"
                short = positions[reference]
                if occurrences[short] > 1:
                    short += f"（{ordinal}）" if _whole_web_reading(item) else f"（引文 {ordinal}）"
                reading_links[reference] = (index, anchor, short, locations, passages)
                citations.setdefault(reference, []).append((anchor, f"{label}　{short}"))
                continue
            if locations:
                units = {}
                for location in locations:
                    unit, _, value = location.partition("：")
                    units.setdefault(unit, []).append(value)
                position = "；".join(
                    unit + "：" + "、".join(values) for unit, values in units.items()
                )
                label += f"（{position}）"
            citations.setdefault(reference, []).append((f"report-source-{index}", label))
    limitations = research_limits(materials)
    show_limits = bool(draft.limitations or limitations)
    pieces = [
        '<header><p class="report-eyebrow">Grammosaic 研究报告</p>',
        "<h1>" + escape(draft.title) + "</h1>",
        '<p class="report-meta">' + escape(created) + "</p></header>",
        '<nav aria-label="报告目录">'
        + ('<a href="#research-introduction">问题与背景</a>' if draft.introduction else "")
        + ('<a href="#research-process">材料与方法</a>' if draft.process else "")
        + ('<a href="#research-findings">发现</a>' if draft.findings else "")
        + '<a href="#research-answer">结论</a>'
        + ('<a href="#research-limitations">限制</a>' if show_limits else "")
        + (
            '<a href="#calculation-sources">计算清单</a>'
            if getattr(materials, "science", None) and materials.science.calculations
            else ""
        )
        + ('<a href="#research-sources">文献</a>' if bibliography else "")
        + "</nav>",
    ]
    frozen_records = {record.id: record for record in getattr(materials, "records", ())}
    saved_files = getattr(materials, "code_artifacts", ())
    charts = [item for item in saved_files if "chart_marks" in item]
    attachments = {}
    for saved in saved_files:
        if saved.get("media_type") and saved["media_type"] not in FIGURE_MEDIA_TYPES:
            key = (saved["run_id"], saved["name"])
            attachments[key] = f"comparison-source-{len(attachments) + 1}"

    def selected_comparisons(item):
        for ref in item.comparison_refs:
            record = frozen_records.get(ref.record_id)
            if record is None or ref.comparison_index >= len(record.key_comparisons):
                raise ReportContentError(
                    f"Comparison {ref.record_id}[{ref.comparison_index}] is unavailable in this study. "
                    "Read the saved record and use an index from its key_comparisons."
                )
            comparison = record.key_comparisons[ref.comparison_index]
            yield comparison, RecordTarget(
                kind="record", id=ref.record_id, pointer=f"/key_comparisons/{ref.comparison_index}"
            )

    claim_comparisons = {}
    comparison_number = 0
    cell_downloads = set()

    def comparisons_at(item, *, chart=None, is_claim=False):
        selected = list(selected_comparisons(item))
        references = {}

        def identity(comparison):
            # All source cells, scope, weighting, membership and group roles
            # matter. Only the derived caption may vary.
            return comparison.model_dump_json(exclude={"caption"})

        def identify(items):
            nonlocal comparison_number
            comparison_number += 1
            anchor = f"report-comparison-{comparison_number}"
            # A link to a combined table brings every row into a standalone
            # figure reading. Use it only when the plot covers the whole set.
            members = frozenset(identity(comparison) for comparison, _ in items)
            for key in members:
                claim_comparisons[key] = (anchor, members)
            return anchor

        if is_claim:
            # Only the claim beside this plot can already account for it.
            claim_comparisons.clear()
        if chart and chart.get("chart_comparisons"):
            shown = {identity(c) for c, _ in selected}
            plotted = {}
            for value in chart["chart_comparisons"]:
                comparison = ResolvedKeyComparison.model_validate(value)
                key = identity(comparison)
                if key not in shown:
                    plotted.setdefault(key, comparison)
            for key, comparison in plotted.items():
                shared = claim_comparisons.get(key)
                if shared and shared[1] <= plotted.keys():
                    references.setdefault(shared[0], []).append(escape(comparison.outcome))
                else:
                    selected.append((comparison, None))
        html = render_comparisons(
            selected, charts=charts, link=workbench_link, attachments=attachments,
            identify=identify if is_claim else None, downloads=cell_downloads,
        )
        if references:
            links = "、".join(
                f'<a href="#{anchor}">{"、".join(names)}</a>'
                for anchor, names in references.items()
            )
            html += f'<p class="basis-links">参见上文的比较　{links}</p>'
        return html

    judgment_locations = {}
    uses = getattr(materials, "judgment_citations", ())
    notes = _JudgmentNotes(uses, frozen_records)
    for citation in uses:
        judgment_locations.setdefault(citation.claim_path, []).append(citation)

    def passage_markers(path, direct=True):
        position = (
            f'<span hidden data-evidence-passage="{escape(path, quote=True)}"></span>'
            if direct else ""
        )
        return position + "".join(
            f'<span data-cited-judgment="{escape(cite.record_id, quote=True)}" '
            f'data-citation-key="{escape(cite.key, quote=True)}"></span>'
            for cite in judgment_locations.get(path, ())
        ) + notes.render(judgment_locations.get(path, ()))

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

    def workbench_link(target, label, *, reading=None):
        address = escape(target.model_dump_json(exclude_none=True), quote=True)
        if reading is not None:
            return (
                f'<span data-workbench-object="{address}" '
                f'data-reading-label="{escape(label, quote=True)}">'
                f"{escape(reading)}</span>"
            )
        return f'<span hidden data-workbench-object="{address}">{escape(label)}</span>'

    link_label = report_link_labels(materials)

    from grammosaic.app.report_science import at_use, calculation_list, cited_values

    scientific = getattr(materials, "science", None)

    def render_claim(claim, path):
        objects = {}
        work_only = claim.source_use in _WORK_ONLY
        for ref in [
            *claim.evidence_refs,
            *getattr(claim, "source_refs", ()),
        ]:
            if item := evidence_by_ref.get(ref):
                for target in item.workbench_objects:
                    if (
                        target.kind == "code"
                        and target.pointer
                        and (target.artifact_name or "").endswith(".science.json")
                        and scientific
                        and any(path in v.uses for v in scientific.results)
                    ):
                        continue
                    if target.kind == "passage" and (
                        ref in reading_links or (work_only and ref in work_citations)
                    ):
                        continue
                    if target.kind in {
                        "code",
                        "upload",
                        "common_sample",
                        "passage",
                        "measurement",
                        "record",
                        "message",
                        "observation",
                        "inquiry",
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
        body = history_label(path) + claim_html(
            claim, work_citations if work_only else citations, workbench_links=links
        )
        return (
            body
            + comparisons_at(claim, is_claim=True)
            + passage_markers(path, claim.evidence_refs or claim.source_refs or claim.result_refs)
            + cited_values(claim, evidence_by_ref, frozen_records, workbench_link, objects)
            + at_use(scientific, path, workbench_link)
        )

    def caption_reading(selection, path, origin, chart=None):
        links = [origin]
        for choice in selection.judgment_uses:
            target = RecordTarget(kind="record", id=choice.record_id)
            links.append(workbench_link(target, link_label(target)))
        for comparison in selection.comparison_refs:
            target = RecordTarget(
                kind="record", id=comparison.record_id,
                pointer=f"/key_comparisons/{comparison.comparison_index}",
            )
            links.append(workbench_link(target, link_label(target)))
        return (
            "".join(links)
            + comparisons_at(selection, chart=chart)
            + passage_markers(path)
            + at_use(scientific, path, workbench_link)
        )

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
    attached = set()

    def add_figure(key, render, reading, history):
        if key in figures:
            number = figures[key]
            pieces.append(
                history + f'<p>参见<a href="#report-figure-{number}">图 {number}</a>。</p>'
            )
            pieces.append(reading)
            return
        number = len(figures) + 1
        description = f"figure-reading-{number}"
        try:
            figure = render(described_by=description)
        except ValueError as error:
            raise ReportContentError(str(error)) from error
        figures[key] = number
        pieces.append(
            f'<div id="report-figure-{number}" class="report-figure">'
            f'<p class="figure-number">图 {number}</p>'
            + history
            + figure
            + f'<div id="{description}" class="figure-reading">{reading}</div></div>'
        )

    for n, finding in enumerate(draft.findings):
        pieces += [
            '<article class="finding"><h3>' + escape(finding.title) + "</h3>",
            render_claim(finding.claim, f"findings[{n}].claim"),
        ]
        for i, selected in enumerate(finding.artifacts):
            path = f"findings[{n}].artifacts[{i}]"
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
            render_artifact = partial(
                render_saved_artifact,
                saved,
                selected.caption,
                chart_tables=chart_tables,
                rendered_chart_tables=rendered_chart_tables,
            )

            is_figure = saved["media_type"] in FIGURE_MEDIA_TYPES
            origin = workbench_link(
                RecordTarget(kind="code", id=selected.run_id, artifact_name=selected.name),
                "打开工作台原图" if is_figure else "打开工作台原件",
            )
            reading = caption_reading(selected, path, origin, saved)
            if is_figure:
                add_figure(
                    ("code", selected.model_dump_json()),
                    render_artifact, reading, history_label(path)
                )
            else:
                key = (selected.run_id, selected.name)
                anchor = attachments[key] if key not in attached else None
                attached.add(key)
                pieces.append(history_label(path))
                pieces.append(render_artifact(anchor=anchor))
                pieces.append(reading)
        for i, selected in enumerate(finding.visualizations):
            path = f"findings[{n}].visualizations[{i}]"
            key = selected.saved_view_key()
            saved = next(
                (item for item in materials.code_artifacts if item.get("visualization_key") == key),
                None,
            )
            if saved is None:
                raise ReportContentError("领域图必须引用本研究已保存的原视图。")
            origin = workbench_link(VisualizationReference(
                visualization_id=selected.visualization_id, reading=selected.reading,
                object_keys=selected.object_keys or None,
            ), "打开原探索视图")
            add_figure(
                ("visualization", selected.model_dump_json()),
                partial(render_saved_artifact, saved, selected.caption),
                caption_reading(selected, path, origin),
                history_label(path),
            )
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
        pieces.append("</section>")
    pieces.append(calculation_list(scientific, workbench_link))
    from grammosaic.research.knowledge.report import notes as edition_notes
    pieces.append(edition_notes(scientific, workbench_link))
    if bibliography:
        pieces.append('<section id="research-sources"><h2>文献与来源</h2><ol>')
        for index, (_, entries) in enumerate(bibliography, start=1):
            rows = []
            positioned = set()
            for reference, (number, anchor, short, locations, passages) in reading_links.items():
                if number != index:
                    continue
                positioned.update(locations)
                titles = "；".join(dict.fromkeys(locations))
                item = evidence_by_ref[reference]
                link = "查看保存的网页内容" if _whole_web_reading(item) else "查看保存原文"
                links = " ".join(
                    workbench_link(target, link if len(passages) == 1 else f"{link} {i}")
                    for i, target in enumerate(passages, 1)
                )
                rows.append(
                    f'<div class="source-position" id="{anchor}"><strong>{escape(short)}</strong>'
                    + access_label(item.access)
                    + links
                    + (f"<small>{escape(titles)}</small>" if titles else "")
                    + "</div>"
                )
            pieces.append(
                f'<li id="report-source-{index}">'
                + "；".join(source_entry(entry) for entry in entries if entry not in positioned)
                + "".join(rows)
                + "</li>"
            )
        pieces.append("</ol></section>")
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
.claim-purpose{display:block;color:#685a50;font-size:.85em;margin-top:1rem}
.result-reading{margin:.75em 0;font-size:.9rem;line-height:1.7}
.result-reading p{margin:.3em 0}
.result-reading .result-scope{color:#475c57}
.result-reading .reading-check{margin:.4rem 0}
.result-reading .reading-check>summary{color:#156355;padding:.23rem 0;cursor:pointer;
width:fit-content}
.reading-check>summary:hover{text-decoration:underline;text-underline-offset:.24em}
.reading-check>summary:focus-visible{outline:2px solid #e69821;outline-offset:2px}
.reading-entry{padding:.6rem 0 .75rem;border-bottom:1px solid #dce2de}
.reading-values{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr));
gap:.28rem 1.6rem;list-style:none;margin:.6rem 0;padding:0;font-variant-numeric:tabular-nums}
.reading-values li{margin:0;color:#2b4842}
.reading-check .method-heading{font-weight:600;margin-top:1rem}
.reading-check ol{margin:.5rem 0;padding-left:1.25rem}
.reading-check ol span{display:block;color:#53615d}
@media print{.reading-check::details-content{display:block;content-visibility:visible}
.reading-check>summary{display:none}.reading-values{display:block}}
#calculation-sources summary{cursor:pointer}
#calculation-sources code{overflow-wrap:anywhere;font-size:.85em}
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
