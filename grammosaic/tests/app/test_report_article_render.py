"""Article structure, linguistic examples and evidence remain addressable after reordering."""

import json
from types import SimpleNamespace

from bs4 import BeautifulSoup

from grammosaic.app.report_narrative import render_narrative, report_source_issues
from grammosaic.app.report_rendering import render_report
from grammosaic.research.report_content import (
    ReportClaim,
    ReportCodeArtifact,
    ReportDraft,
    ReportEvidence,
    ReportExample,
    ReportHeading,
    ReportParagraph,
    ReportQuotation,
    ReportTable,
    ReportVisualizationFigure,
)
from grammosaic.research.report_contracts import ReportMaterials
from grammosaic.research.report_judgments import ReportCitation


def _article(draft, **kwargs):
    materials = ReportMaterials(
        research=dict(id="study", title="标题", question="题目", notes="", version=1, bag=[]),
        narrative=draft,
        records=[],
        delegations=[],
        **kwargs,
    )
    saved = render_report(materials)
    assert saved.materials.narrative == draft.model_dump(mode="json")
    doc = BeautifulSoup(saved.html, "html.parser")
    ids = [node["id"] for node in doc.select("[id]")]
    assert len(ids) == len(set(ids))
    assert all(doc.find(id=link["href"][1:]) for link in doc.select('a[href^="#"]'))
    return doc


def _passage(number):
    pointer = f"/data/value/passages/{number}"
    return ReportEvidence(
        reference=f"reading#{pointer}",
        tool="literature.read",
        access="collection",
        reading_scope="passage",
        value={
            "source": {"work_id": "book", "title": "A grammar", "year": 1980, "authors": ["Li"]},
            "location": {"page": 42},
        },
        workbench_objects=[{"kind": "passage", "id": "reading", "pointer": pointer}],
    )


def test_literal_originals_alignment_and_repeated_page_have_distinct_return_routes():
    left, right = _passage(0), _passage(1)
    text = "*ka*   1.00000 [x](https://example.org)\n<script>2</script>"
    example = ReportExample(
        language="甲语",
        locator="例 14a，页 42",
        text=text,
        translation="他们**看见**了。",
        transcription_note="补出 <ŋ>，保留原拼写。",
        glosses=[dict(form="*ka*", gloss="3.PL"), dict(form="ŋ-ə", gloss="see-PST")],
        basis="source",
        source_refs=[left.reference],
    )
    quotation = ReportQuotation(
        locator="页 42，第二段",
        text=text,
        translation="译文二",
        basis="source",
        source_refs=[right.reference],
    )
    table = ReportTable(
        text="补充材料",
        columns=["原表", "记录"],
        rows=[["<img>", "1.00000"]],
        basis="source",
        source_refs=[right.reference],
    )
    draft = ReportDraft(
        title="例证 <1>",
        blocks=[
            ReportHeading(title="疑点"),
            example,
            ReportHeading(title="原文", level=2),
            quotation,
            ReportHeading(title="附表", level=3),
            table,
        ],
    )
    assert report_source_issues(draft, [left, right], annotate=True) == []
    doc = _article(draft, evidence=[left, right])
    assert doc.select_one("#title").text == draft.title
    assert [n["id"] for n in doc.select(".report-article > [id]")] == [
        block.id for block in draft.blocks
    ]
    headings = doc.select(".report-article > :is(h2,h3,h4)")
    assert [h.name for h in headings] == ["h2", "h3", "h4"]
    assert [a["href"] for a in doc.select("nav a")][:3] == ["#" + h["id"] for h in headings]
    assert not doc.select("script,img,.verbatim a,.verbatim em")
    assert [node.text for node in doc.select(".original")] == [text, text]
    assert [node.text for node in doc.select(".translation .verbatim")] == [
        example.translation,
        quotation.translation,
    ]
    assert [node.text for node in doc.select(".locator .verbatim")] == [
        example.locator,
        quotation.locator,
    ]
    assert doc.select_one(".transcription-note .verbatim").text == example.transcription_note
    assert [
        (pair.select_one(".form").text, pair.select_one(".gloss").text)
        for pair in doc.select(".gloss-pair")
    ] == [("*ka*", "3.PL"), ("ŋ-ə", "see-PST")]
    assert [cell.text for cell in doc.select(".report-table td")] == table.rows[0]
    for block, cited in [(example, left), (quotation, right), (table, right)]:
        origin = doc.find(id=block.id).select_one(".evidence-links a")
        destination = doc.find(id=origin["href"][1:])
        assert destination.find_next_sibling("a")["href"] == "#" + origin["id"]
        target = destination.parent.select_one("[data-workbench-object]")
        assert json.loads(target["data-workbench-object"])["pointer"] == (
            cited.workbench_objects[0].pointer
        )
    assert [issue["claim_path"] for issue in report_source_issues(draft, [left])] == [
        quotation.id,
        table.id,
    ]


def test_paragraph_keeps_two_applications_of_one_judgment_separate_after_insertion():
    claims = [
        ReportClaim(
            text=text,
            basis="program_fact",
            judgment_uses=[dict(record_id="shared", question_id=question)],
        )
        for text, question in [("东部的**分布**。", "east"), ("西部的分布。", "west")]
    ]
    paragraph = ReportParagraph(claims=claims)
    draft = ReportDraft(title="地理分布", blocks=[paragraph])
    citations = [
        ReportCitation(
            claim_path=claim.id,
            record_id="shared",
            question_id=claim.judgment_uses[0].question_id,
            scope_limit=scope,
        )
        for claim, scope in zip(claims, ["只限东部", "只限西部"], strict=True)
    ]
    record = SimpleNamespace(
        id="shared",
        status="active",
        action="note",
        concern=None,
        question_uses=[],
        fact_checks=[],
        limitations=[],
        qualification="",
        title="两个子样本",
    )
    materials = SimpleNamespace(
        narrative=draft,
        evidence=[],
        records=[record],
        judgment_citations=citations,
    )
    for _ in range(2):
        doc = BeautifulSoup(render_narrative(materials, "today"), "html.parser")
        body = doc.find(id=paragraph.id)
        assert body.name == "p" and not body.select("div,p,table,aside")
        assert body.strong.text == "分布"
        for child, cite in zip(body.select(".report-claim"), citations, strict=True):
            assert child["id"] == cite.claim_path
            assert child.select_one("[data-citation-key]")["data-citation-key"] == cite.key
            assert (
                child.select_one("[data-evidence-passage]")["data-evidence-passage"] == child["id"]
            )
            reading = doc.find(id=child.select_one(".reading-call")["data-report-target"])
            assert [n.text for n in reading.select(".judgment-limit")] == [
                f"适用范围　{cite.scope_limit}"
            ]
        draft.blocks.insert(0, ReportHeading(title="新标题"))


def test_repeated_saved_images_and_attachments_keep_each_caption_and_anchor():
    def plot():
        return ReportCodeArtifact(run_id="run", name="a.png", caption="同一幅图")

    def view():
        return ReportVisualizationFigure(visualization_id="map", caption="原图")

    def attachment():
        return ReportCodeArtifact(run_id="run", name="b.csv", caption="附件")

    draft = ReportDraft(
        title="图表",
        blocks=[plot(), view(), attachment(), plot(), attachment(), view()],
    )
    saved = [
        dict(run_id="run", name="a.png", media_type="image/png", content_base64="YQ=="),
        dict(run_id="run", name="b.csv", media_type="text/csv", content_base64="YQ=="),
        dict(
            visualization_key=view().saved_view_key(),
            name="map.svg",
            media_type="image/svg+xml",
            content_base64="PHN2Zy8+",
        ),
    ]
    doc = _article(draft, code_artifacts=saved)
    assert [node.text for node in doc.select(".figure-number")] == [f"图 {n}" for n in range(1, 5)]
    for item in draft.blocks:
        block = doc.find(id=item.id)
        assert block.select_one("[data-evidence-passage]")["data-evidence-passage"] == item.id
        assert block.select_one("[data-workbench-object]")
        if block.figure:
            assert block.figcaption.text == item.caption
            assert doc.find(id=block.figure["aria-describedby"]) == block.select_one(
                ".figure-reading"
            )
        else:
            assert block.select_one("a[download]")["download"] == item.name


def test_paragraphs_never_make_images_or_blocks_from_authored_prose():
    draft = ReportDraft(
        title="正文",
        blocks=[
            ReportParagraph(
                claims=[
                    ReportClaim(text="First.", basis="unknown"),
                    ReportClaim(text="Second.", basis="unknown"),
                ]
            ),
            ReportParagraph(
                claims=[
                    ReportClaim(
                        text="# *Heading*\n\n![track](https://example.org/image) <iframe>",
                        basis="unknown",
                    ),
                ]
            ),
        ],
    )
    doc = _article(draft)
    assert doc.select_one(".report-paragraph").text == "First. Second."
    assert doc.select_one(".report-paragraph em").text == "Heading"
    assert not doc.select(".report-article :is(img,iframe,h1,h2)")
