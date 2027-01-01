"""Frozen scientific readings, the use of a source and exportable calculations."""

import pytest
from research_methods.method_references import method_references

from grammosaic.app.report_narrative import (
    cited_method_evidence,
    report_evidence,
    report_source_issues,
)
from grammosaic.app.reports import read_report
from grammosaic.research.report_content import ReportDraft
from tests.fixtures.assistant.report_author import draft, writing_task
from tests.fixtures.assistant.source_receipts import web_receipt
from tests.fixtures.workspace import clients, create  # noqa: F401


@pytest.mark.parametrize("use", [None, "empirical", "author_view", "method"])
def test_method_reference_does_not_attest_an_article_even_without_other_evidence(use):
    report = draft("discarded")
    report["blocks"][0]["claims"][0].update(
        basis="source",
        evidence_refs=[],
        source_use=use,
        method_references=[method_references("sampling-diversity")[0]["url"]],
    )
    parsed = ReportDraft.model_validate(report)
    issues = report_source_issues(parsed, cited_method_evidence(parsed), annotate=True)
    assert bool(issues) == (use != "method")
    assert parsed.blocks[0].claims[0].citation_status == (
        "resolved" if use == "method" else "unresolved"
    )


@pytest.mark.parametrize(
    ("scope", "body"),
    [
        ("citation_only", None),
        ("search_snippet", None),
        ("page_read", None),
        ("page_read", "Observed original passage."),
    ],
)
def test_original_wording_and_discovery_are_different_uses(scope, body):
    ref = "web#/data/value"
    receipt = web_receipt("https://example.org/field", scope=scope)
    if body:
        receipt["data"]["value"]["content"] = {"text": body}
    selected = report_evidence(ref, receipt, receipt["data"]["value"])
    report = draft(ref)
    report["blocks"][0]["claims"][0].update(
        basis="source", source_refs=[ref], source_use="empirical"
    )
    parsed = ReportDraft.model_validate(report)
    issues = report_source_issues(parsed, [selected])
    assert bool(issues) == (body is None)
    parsed.blocks[0].claims[0].source_use = "bibliography"
    assert not report_source_issues(parsed, [selected])


def test_exact_estimate_and_scope_reach_claim_and_caption_once_each(clients):  # noqa: F811
    client, _, config = clients
    tools, ctx, _ = writing_task(client, config, create(client))

    def call(name, /, **kw):
        result = tools.call(ctx, name, kw)
        assert result.status == "ok", result.error
        return result

    program = r"""
from research_methods.results import save_results
open("outputs/view.svg","w").write('<svg xmlns="http://www.w3.org/2000/svg"></svg>')
open("outputs/t.csv","w").write("x,n,d\n0.7532467532467533,58,77\n0.21641791044776118,58,268\n")
save_results("outputs/quantities.science.json",title="Two directions",
    items=[dict(key=key,kind="rate",label=label,scope="Installed snapshot",method="ratio",
                source=dict(file="t.csv",rows=[n]),
                fields=dict(point="x",numerator="n",denominator="d"),
                diagnostics=[dict(affects="membership",message=note)],
                interval_status="unavailable" if n else "not_requested",
                references=[dict(url="https://example.org/est",citation="Measure",supports="scope")])
           for n,(key,label,note) in enumerate([("a","Other direction","Unrelated issue"),
                                                ("b","Given moderate","Scope caveat")])])
"""
    run = call(
        "code.execute",
        title="A study",
        language="python",
        code=program,
        inputs=[{"name": "sealed", "value_json": '"Do not publish this text"'}],
    ).data["value"]
    assert run["status"] == "succeeded", run
    item = call(
        "code.artifact", run_id=run["id"], name="quantities.science.json", result_keys=["b"]
    )
    ref = item.result_ref + "#/data/value/results/items/0/values/point"
    assert item.data["value"]["results"]["items"][0]["record_target"]["pointer"] == "/items/1"
    reread = call("evidence.result", result_ref=ref)
    brief = draft(reread.result_ref)
    brief["blocks"][0]["claims"][0]["basis"] = "program_fact"
    brief["blocks"].extend(
        [
            {"kind": "heading", "title": "Explanation"},
            {
                "kind": "paragraph",
                "claims": [
                    dict(
                        brief["blocks"][0]["claims"][0],
                        text="A possible mechanism.",
                        evidence_refs=[],
                        basis="inference",
                        judgment_kind="hypothesis",
                    )
                ],
            },
            dict(
                kind="artifact",
                run_id=run["id"],
                name="view.svg",
                caption="One direction",
                result_refs=[item.result_ref],
            ),
        ]
    )
    generated = call("workspace.report.generate", report=brief)
    report = read_report(
        tools.service, ctx.owner, ctx.research_id, generated.data["value"]["report_id"]
    )
    (result,) = report.materials.science.results
    blocks = report.materials.narrative["blocks"]
    assert result.uses == [blocks[0]["claims"][0]["id"], blocks[3]["id"]]
    assert result.item.position == 1
    assert result.item.source.row_indices == [1]
    assert report.html.count("0.21641791044776118") == 2
    assert report.html.count("分母 268") == 2
    assert report.html.count("区间无法取得") == 2
    assert report.html.count("Scope caveat") == 2
    assert report.html.count('<details class="reading-check">') == 2
    for part in report.html.split('<aside class="result-reading">')[1:]:
        visible, checks = part.split("</aside>", 1)[0].split("<details", 1)
        assert "Installed snapshot" in visible and "Scope caveat" in visible
        assert "区间无法取得" in visible and "0.21641791044776118" in checks
        assert "查看计算原件" in checks and "分母 268" in checks
    assert "待检验的假设" in report.html
    assert "Unrelated issue" not in report.html and "分母 77" not in report.html
    assert "Do not publish this text" not in report.html
    assert report.html.count('href="https://example.org/est"') == 2
    assert report.materials.science.calculations[0].inputs[0]["name"] == "sealed"
    assert report.materials.science.calculations[0].script_sha256 in report.html
    assert "查看估计与诊断" in report.html and "查看计算原件" in report.html
    entry = call("workspace.report.read", report_id=report.id)
    assert "0.21641791044776118" in str(entry.data["value"]["body"])


def test_project_report_freezes_command_digest_and_scope_without_argv(clients):  # noqa: F811
    from grammosaic.app.report_science import _calculation, calculation_list
    from grammosaic.research import code
    from grammosaic.research.report_content import ReportScience
    from tests.fixtures.research_archives import packed, send
    from tests.fixtures.workspace import op

    client, _, _ = clients
    rid = create(client)["id"]
    ctx = (client.app.state.research, client.get("/api/auth/me").json()["id"], rid)
    project = send(client, rid, packed(("src/a.py", b"print(42)"))).json()["project"]
    request = op(
        title="Replication", language="python",
        project=dict(
            project_id=project["id"], revision=project["revision"], cwd="src",
            argv=["python", "a.py", "private argument"],
        ),
    )
    run = code.execute(*ctx, request)
    assert run.status == "succeeded", (run.error, run.stderr)
    item = _calculation(ctx, run.id, set())
    science = ReportScience(results=[], calculations=[item])
    html = calculation_list(science, lambda target, label: label)
    assert "核对项目命令" in html and "入口脚本" not in html
    assert "目录 src，可用文件 1 份" in html
    assert project["revision"] in html and item.script_sha256 in html
    assert "private argument" not in science.model_dump_json() + html
