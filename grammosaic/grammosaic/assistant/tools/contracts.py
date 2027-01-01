"""Product research assistance contracts; no executable model plan or host identity input."""

from typing import Annotated, Literal

from pydantic import Field, JsonValue, RootModel, field_validator, model_validator
from research_literature.catalog.curation import CATEGORIES

from grammosaic.platform.contracts import Model
from grammosaic.research import claims as research_claims
from grammosaic.research.evidence_trace import EvidenceTrace
from grammosaic.research.inquiry import InquiryOverview
from grammosaic.research.judgment_state import JudgmentReading
from grammosaic.research.objects import Measurement
from grammosaic.research.study_audit import AuditOriginal, AuditPage

QUESTION_SCOPE = (
    "Separate independently answerable comparisons even when they share an analysis. "
    "Keep checks of the same answer together. Clarify a corrected intent in place. "
    "A suggestion, plot explanation or technical step alone needs no question."
)


class Empty(Model):
    pass


class SourceDirectory(Model):
    include_leads: bool = Field(
        default=False,
        description="Also list native web links and search excerpts without saved original wording.",
    )


class Query(Model):
    query: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=100)


class LiteratureScope(Model):
    categories: list[str] | None = Field(
        default=None,
        description=(
            "Match any listed category; intersect with work_ids when supplied. "
            "Null includes all categories, including unclassified works; [] matches none. "
            "Category IDs: " + ", ".join(sorted(CATEGORIES))
        ),
    )
    work_ids: list[str] | None = Field(
        default=None,
        description=(
            "Restrict to these catalogue work IDs. Null means unrestricted; [] matches none."
        ),
    )

    @field_validator("categories")
    @classmethod
    def known_categories(cls, values):
        if values is not None and set(values) - CATEGORIES:
            raise ValueError("Unknown literature category; use a category ID from the tool schema")
        return values


class CatalogueQuery(LiteratureScope):
    query: str = ""
    priority: Literal["P1", "P2", "P3", "U"] | None = None
    include_study: bool = Field(
        default=False,
        description=(
            "Also locate this title or DOI in this study's literature uploads and saved web "
            "sources offline. Category, priority and work filters apply only to the library."
        ),
    )

    @model_validator(mode="after")
    def study_lookup_has_query(self):
        if self.include_study and not self.query.strip():
            raise ValueError("Provide a title or DOI to locate sources in this study.")
        return self


class LiteratureQuery(LiteratureScope):
    query: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=100)
    chapter_id: str | None = Field(
        default=None, description="Search inside this source chapter. Use with work_ids from a hit."
    )
    group_by: Literal["passage", "work", "chapter"] = Field(
        default="passage",
        description="Rank passages, or discover distinct works or chapters with a leading match and an expansion scope.",
    )
    prefer_p1: bool = Field(
        default=True,
        description="Use the P1 curation grade as a small preference for close matches across all works.",
    )


class LiteratureHybridQuery(LiteratureQuery):
    force_semantic: bool = Field(
        default=False,
        description="Also run semantic retrieval for a concept matching bibliographic fields. "
        "Explicit publication addresses always keep their exact scope.",
    )


class LiteratureKeywordQuery(LiteratureQuery):
    literal: bool = Field(
        default=False,
        description="Match an exact substring in an indexed paragraph "
        "or numbered example line. Preserve case, "
        "diacritics, punctuation and spacing. No title or address expansion.",
    )


class SemanticQuery(Query):
    keywords: str | None = Field(
        default=None,
        min_length=1,
        description="Source terms for BM25 recall. Null requests vector-only recall; "
        "the semantic query is never implicitly used as a keyword query.",
    )
    rerank_query: str | None = Field(
        default=None,
        min_length=1,
        description="Original complete research concept and qualifiers for final reranking. "
        "Null uses the semantic query.",
    )
    rerank: bool = True


class CardInput(Model):
    measurement: Measurement


class DocumentInput(Model):
    document_id: str = Field(description="Selected document_id from a library hit or catalogue entry.")


class ContentsInput(DocumentInput):
    chapter_id: str | None = Field(
        default=None, description="Return only this chapter. In this view offsets are chapter-relative."
    )
    view: Literal["overview", "units"] = "overview"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=40, ge=1, le=100)


class ReadInput(Model):
    document_id: str | None = None
    identity: str | None = None
    source_ref: str | None = Field(
        default=None,
        description="Exact saved web, library or uploaded literature reading reference.",
    )
    kind: Literal["units", "chunks"] = "chunks"
    adjacent: bool = True

    @model_validator(mode="after")
    def reading_location(self):
        if self.source_ref:
            if self.document_id is not None or self.identity is not None:
                raise ValueError("Use source_ref or document_id and identity")
        elif not self.document_id or not self.identity:
            raise ValueError("An installed source read requires document_id and identity")
        if self.identity and self.identity.startswith("unit:"):
            self.kind = "units"
        return self


class QuoteInput(DocumentInput):
    unit_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class MeasurementAssessment(Model):
    concept: str
    unit: str
    measurement: Measurement
    mapping: Literal["direct", "narrower", "broader", "proxy", "unresolved"]
    definition_differences: list[research_claims.Claim]
    limitations: list[str]
    proposed_measurements: list[Measurement]


class LiteratureSynthesis(Model):
    question: str
    claims: list[research_claims.Claim]
    disagreements: list[research_claims.Claim]
    gaps: list[str]
    search_queries: list[str]
    suggested_queries: list[str] = Field(default_factory=list)


class ObjectOutput(Model):
    """Source-native fields are opaque JSON; they are not invented scientific schemas."""

    value: dict[str, JsonValue]


class ResearchOutput(ObjectOutput):
    reading: dict[str, JsonValue]


class WorkspaceDirectory(ResearchOutput):
    analyses: list[dict[str, JsonValue]]
    reports: list[dict[str, JsonValue]]
    visualizations: list[dict[str, JsonValue]] = Field(default_factory=list)


class InquiryOutput(Model):
    inquiry: InquiryOverview


class TraceOutput(Model):
    evidence: EvidenceTrace


QuestionLinks = Annotated[
    list[dict[str, JsonValue]], Field(default_factory=list, exclude_if=lambda v: not v)
]


class JudgmentPreview(JudgmentReading):
    """The selected question's current links, with host-issued original readers."""

    basis_read: dict[str, JsonValue] | None = Field(default=None, exclude_if=lambda v: v is None)
    analyses: QuestionLinks
    comparisons: QuestionLinks
    evidence_uses: QuestionLinks
    material_uses: QuestionLinks
    working_materials: QuestionLinks
    source_tables: QuestionLinks
    pairings: QuestionLinks
    sample_checks: QuestionLinks


class JudgmentOutput(Model):
    judgments: JudgmentPreview


class AuditOutput(Model):
    audit: AuditPage | AuditOriginal


class WorkspaceOutput(
    RootModel[WorkspaceDirectory | InquiryOutput | TraceOutput | JudgmentOutput | AuditOutput]
):
    pass


class EvidenceOutput(Model):
    """An exact JSON fragment may be an object, list, scalar or null."""

    value: JsonValue


class ListOutput(Model):
    items: list[dict[str, JsonValue]]


class LiteratureSearchOutput(ListOutput):
    retrieval: dict[str, JsonValue]


class CatalogueOutput(ListOutput):
    holdings: dict[str, JsonValue] | None = None
    library_status: Literal["unavailable"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    study_matches: list[dict[str, JsonValue]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class VariableReadOutput(ListOutput):
    source_tables: list[dict[str, JsonValue]] = Field(default_factory=list)


class ToolError(Model):
    code: Literal[
        "not_found",
        "page_unavailable",
        "invalid_input",
        "invalid_reference",
        "invalid_authorization",
        "conflict",
        "stale_version",
        "no_progress",
        "cancelled",
        "service_unavailable",
        "unknown_tool",
        "insufficient_evidence",
        "review_pending",
        "internal_error",
    ]
    message: str

    user_message: str = ""
    web_failure: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def localize(self):
        """Stable Chinese presentation; message remains an internal diagnostic."""
        self.user_message = {
            "not_found": "未找到该对象。",
            "page_unavailable": "该链接未能取得网页，可尝试其他来源。",
            "invalid_input": "输入不符合工具要求，请检查后重试。",
            "invalid_reference": "证据引用无效，请重新读取来源。",
            "invalid_authorization": "当前请求未授权此操作。",
            "conflict": "当前条件不满足此操作，请检查实际对象和状态。",
            "stale_version": "研究或证据版本已变化，请重新检查。",
            "no_progress": "本次工具调用重复，未产生新进展；请按该调用的实际返回继续当前请求。",
            "cancelled": "操作已取消。",
            "service_unavailable": "所需服务暂不可用。",
            "unknown_tool": "该工具不可用。",
            "insufficient_evidence": "现有证据不足以回答该问题。",
            "review_pending": "助手需先核读这版稿件的正文才能交付。",
            "internal_error": "操作未完成，请稍后重试。",
        }[self.code]
        if self.code == "page_unavailable" and (reason := self.web_failure):
            if reason in {"http_401", "http_403", "http_451", "locked_pdf", "browser_challenge"}:
                self.user_message = "该来源限制访问，未取得原文。可核对有权读取的副本。"
            elif reason in {"http_404", "http_410"}:
                self.user_message = "这个地址没有找到原件，可按题名或 DOI 核对其他来源。"
            elif reason == "transfer_limit":
                self.user_message = "文件超过单次下载上限，可查找单独的章节或馆藏副本。"
            elif reason == "identity_conflict":
                self.user_message = "原件与题录的 DOI 不一致，尚未确认作品和版本。"
            elif reason == "http_429" or reason.startswith("http_5"):
                self.user_message = "网站暂未提供原文，可稍后重试。"
            elif reason in {"timeout", "connection", "proxy", "site_tls", "site_certificate"}:
                self.user_message = "本次连接未能取得原文，尚不能判断资料是否可用。"
        return self


class ToolResult(Model):
    input: dict[str, JsonValue] = Field(default_factory=dict)
    tool: str
    status: Literal["ok", "no_matches", "error"]
    research_id: str
    resource_versions: dict[str, str] = Field(default_factory=dict)
    result_ref: str | None = None
    object_ref: str | None = Field(default=None, exclude_if=lambda value: value is None)
    data: dict[str, JsonValue] | None = None
    error: ToolError | None = None


class ResultInput(Model):
    result_ref: str = Field(
        description="Previously issued tool-evidence result_ref, optionally with a #/ JSON "
        "pointer. For a calculation artifact, read it with code.artifact first and use its result_ref.",
    )


class PassageLookup(Model):
    result_ref: str = Field(
        description="Saved source receipt root, returned item reference, or text range."
    )
    outline: bool = Field(default=False, description="List headings and tables with offset and limit, without reading bodies.")
    text: str | None = Field(default=None, min_length=1, description="Literal phrase, ignoring case and line wrapping.")
    ignore_spacing: bool = Field(
        default=False,
        description="Find OCR-split words or example numbers by ignoring all whitespace in text. "
        "Check the original spelling and word boundaries in the returned passage.",
    )
    include_text: bool = Field(default=False, description="Return exact source ranges with their citable references.")
    page: int | None = Field(default=None, ge=1, description="Physical PDF page as recorded in this reading.")
    section: str | None = Field(default=None, min_length=1, description="Heading text or part thereof.")
    table: str | None = Field(default=None, min_length=1, description="Table label from the document index.")
    start_line: int | None = Field(default=None, ge=1, description="First reading line, one-based, inclusive.")
    end_line: int | None = Field(default=None, ge=1, description="Last reading line, inclusive.")
    before: int = Field(default=0, ge=0, description="Extra reading lines preceding each hit.")
    after: int = Field(default=0, ge=0, description="Extra reading lines following each hit.")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, description="Matches or selected lines per page. Continue with next_offset.")
