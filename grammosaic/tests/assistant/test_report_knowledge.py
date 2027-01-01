"""A report preserves the distinct roles of sources, expert choices and actual outputs."""

import re
from uuid import uuid4

from grammosaic.app.reports import read_report
from grammosaic.assistant.tasks.store import StartTask, TaskStore
from grammosaic.research.choices import SaveRequirement
from tests.fixtures.assistant.tools import begin, call
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_report_uses_local_and_web_sources_expert_guidance_and_saved_analysis(tools):
    ctx = begin(tools)
    store = TaskStore(tools.service, tools.config)
    task = store.command(
        ctx.owner,
        ctx.research_id,
        "start",
        StartTask(
            operation_id=uuid4().hex,
            expected_version=ctx.research["version"],
            question="Explain the saved analysis and its conceptual background.",
        ),
    )
    store.write(task["id"], 1, "started", {}, status="running")
    ctx.task_id, ctx.task_generation = task["id"], 1
    local = {
        "tool": "literature.read",
        "status": "ok",
        "result_ref": "source:local",
        "research_id": ctx.research_id,
        "resource_versions": {"literature": "saved-release"},
        "input": {"document_id": "book", "identity": "unit:definition"},
        "data": {
            "value": {
                "source": {
                    "work_id": "book",
                    "document_id": "book",
                    "file_sha256": "original",
                    "title": "Nominal plurality reference",
                    "authors": ["Source author"],
                    "year": 2013,
                },
                "content": {
                    "id": "unit:definition",
                    "page": 4,
                    "text": "The measure concerns plural marking on full nouns, "
                    "not personal pronouns.",
                },
            }
        },
    }
    web = {
        **local,
        "tool": "literature.web",
        "result_ref": "source:web",
        "input": {"url": "https://example.org/alternative"},
        "resource_versions": {},
        "data": {
            "value": {
                "source": {
                    "kind": "web",
                    "work_id": "web:alternative",
                    "title": "Contact hypothesis",
                    "url": "https://example.org/alternative",
                },
                "reading": {"scope": "search_snippet", "full_text_available": False},
                "content": {
                    "snippet": "Contact is discussed as a possible influence "
                    "on grammatical patterns."
                },
            }
        },
    }
    output = {
        **local,
        "tool": "exploration.read",
        "result_ref": "result:observed",
        "input": {},
        "data": {"value": {"candidate_languages": 20, "observed_languages": 12}},
    }
    for value in (local, web, output):
        assert store.write(
            ctx.task_id,
            1,
            "tool_completed",
            {
                "tool": value["tool"],
                "status": "ok",
                "result_ref": value["result_ref"],
            },
            artifact=value,
        )
    guidance = tools.service.save_requirement(
        ctx.owner,
        ctx.research_id,
        SaveRequirement(
            operation_id=uuid4().hex,
            text="本研究限于full nouns，不把personal pronouns混入。",
        ),
    )["requirements"][0]
    expert = call(
        tools,
        ctx,
        "research.record.read",
        record_id=f"requirement:{guidance['id']}:{guidance['version']}",
    )
    assert store.write(
        ctx.task_id,
        1,
        "tool_completed",
        {
            "tool": expert.tool,
            "status": "ok",
            "result_ref": expert.result_ref,
        },
        artifact=expert.model_dump(mode="json"),
    )
    local_ref = "source:local#/data/value/content/text"
    web_ref = "source:web#/data/value/content/snippet"
    numeric_ref = "result:observed#/data/value/observed_languages"

    def claim(text, basis, refs, qualification=""):
        return {"text": text, "basis": basis, "evidence_refs": refs, "qualification": qualification}

    draft = {
        "title": "名词复数与社会组织：已有资料能回答什么",
        "blocks": [
            {
                "kind": "paragraph",
                "claims": [
                    claim(
                        "本次观察涉及12种语言；这些观察尚不能区分社会组织与接触的作用。",
                        "inference",
                        [numeric_ref, web_ref],
                    )
                ],
            },
            {
                "kind": "paragraph",
                "claims": [
                    claim(
                        "研究关注full nouns的plural marking，测量定义将其与personal pronouns区分。",
                        "source",
                        [local_ref],
                    )
                ],
            },
            {
                "kind": "paragraph",
                "claims": [
                    claim(
                        "接触提供了一个值得考虑的解释方向，当前掌握的只是检索摘要。",
                        "source",
                        [web_ref],
                    )
                ],
            },
            {
                "kind": "paragraph",
                "claims": [
                    claim(
                        "根据专家指导，研究范围限于full nouns。",
                        "researcher_decision",
                        [expert.result_ref],
                    )
                ],
            },
            {"kind": "heading", "title": "观察范围与解释边界"},
            {
                "kind": "paragraph",
                "claims": [claim("保存的分析包含12种语言。", "program_fact", [numeric_ref])],
            },
            {
                "kind": "paragraph",
                "claims": [
                    claim(
                        "本次没有直接检验接触机制，因此将其保留为待检验解释。",
                        "inference",
                        [web_ref, numeric_ref],
                    )
                ],
            },
        ],
    }
    saved = call(tools, ctx, "workspace.report.generate", report=draft)
    report = read_report(tools.service, ctx.owner, ctx.research_id, saved.data["value"]["id"])
    narrative = report.materials.narrative
    assert narrative["blocks"][1]["claims"][0]["evidence_refs"] == [local_ref]
    assert narrative["blocks"][2]["claims"][0]["evidence_refs"] == [web_ref]
    assert narrative["blocks"][3]["claims"][0]["basis"] == "researcher_decision"
    assert narrative["blocks"][5]["claims"][0]["basis"] == "program_fact"
    assert narrative["blocks"][0]["claims"][0]["basis"] == "inference"
    assert narrative["blocks"][5]["claims"][0]["citation_status"] == "resolved"
    assert "Nominal plurality reference" in report.html
    assert "https://example.org/alternative" in report.html
    assert report.html.index("研究关注full nouns") < report.html.index("根据专家指导")
    for target in re.findall(r'href="#([^"]+)"', report.html):
        assert f'id="{target}"' in report.html
    body = call(tools, ctx, "workspace.report.read", report_id=report.id, reading="body")
    assert "本次没有直接检验接触机制" in body.data["value"]["body"]
    assert "本研究限于full nouns" in str(report.materials.research.requirements)
    # A body read supplies the delivered prose, not private source bodies or hidden guidance.
    assert "The measure concerns plural marking" not in body.data["value"]["body"]
