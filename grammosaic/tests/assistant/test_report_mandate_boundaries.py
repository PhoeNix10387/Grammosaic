"""A report can be the only authorized action or a product of broader research."""

from contextlib import closing

import pytest

from grammosaic.assistant.tools.types import ToolFailure
from tests.fixtures.assistant.actions import action_lab as action_lab
from tests.fixtures.assistant.actions import clients as clients
from tests.fixtures.assistant.actions import no_runs, start, tools
from tests.fixtures.assistant.report_author import draft
from tests.fixtures.assistant.tools import call
from tests.fixtures.inquiry import ok, save
from tests.fixtures.knowledge import upload
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import op


def writing(lab, text, **options):
    row = start(lab, text, **options)
    assert lab.runtime.store.write(row["id"], 1, "progress", {}, status="running")
    return tools(lab, row)


def upload_project(lab):
    archive = packed(("check.py", b"print(len(set(['SOV', 'SVO'])))"))
    ok(send(lab.a, lab.research["id"], archive))


def project_run(host, ctx):
    [project] = call(host, ctx, "research.files").data["value"]["projects"]
    address = project["read"]["arguments"]
    found = call(host, ctx, "project.inspect", **address, action="search", query="SOV")
    [entry] = found.data["value"]["results"]
    return dict(
        title="核对不同语序的种数", language="python", return_stdout=True,
        project={**address, "argv": ["python", entry["path"]]},
    )


@pytest.mark.parametrize("dedicated", [False, True])
def test_writer_can_follow_uncited_branch_to_exact_row_without_starting_work(action_lab, dedicated):
    lab = action_lab
    upload_project(lab)
    original = upload(lab, "language,order\nA,SOV\nB,SVO\n")
    main = save(lab.a, lab.root, dict(kind="question", text="这些语言都是 SOV 吗？"))
    target = dict(kind="upload", id=original["id"], version=original["sha256"], row_indices=[1])
    branch = save(lab.a, lab.root, dict(
        kind="question", text="第二组也成立吗？", related_ids=[main["id"]],
        evidence_uses=[dict(target=target, role="challenge", purpose="检查第二组的语序")],
    ))
    host, ctx = writing(
        lab, "只根据已有材料写报告。", inquiry_id=main["id"],
        requested_output="report" if dedicated else None,
    )
    with closing(host):
        # A dedicated writing action must also withstand an overly broad interpretation.
        mode = "delegate" if dedicated else "report"
        host.bind_scope(ctx, dict(mode=mode, target="语序", products=["report"], forbid=[]))
        graph = call(host, ctx, "workspace.read", part="inquiry").data["inquiry"]
        [other] = [item for item in graph["items"] if item["id"] != main["id"]]
        assert other["id"] == branch["id"]
        view = call(host, ctx, "workspace.read", part="judgments", question_id=other["id"])
        [use] = view.data["judgments"]["evidence_uses"]
        read = use["read"]
        evidence = call(host, ctx, read["tool"], **read["arguments"])
        assert evidence.data["evidence"]["original"]["table"]["rows"] == [["B", "SVO"]]

        for name, args in [
            ("workspace.inquiry.save", op(content=dict(kind="question", text="语系内呢？"))),
            ("code.execute", project_run(host, ctx)),
            ("workspace.delegation.start", op(authorization_excerpt="写报告")),
        ]:
            with pytest.raises(ToolFailure) as denied:
                host.call(ctx, name, args)
            assert denied.value.code == "invalid_authorization"
        assert no_runs(lab)
        text = "B 的语序为 SVO，不能将 SOV 概括到全部语言。"
        report = draft(evidence.result_ref)
        report["blocks"][0]["claims"][0]["text"] = text
        saved = call(host, ctx, "workspace.report.generate", report=report)
        body = call(host, ctx, "workspace.report.read", report_id=saved.data["value"]["report_id"])
        assert text in body.data["value"]["body"]


@pytest.mark.parametrize("mode", ["research", "delegate"])
def test_report_product_preserves_authorized_project_calculation(action_lab, mode):
    lab = action_lab
    upload_project(lab)
    request = "委托你独立研究并交付报告。" if mode == "delegate" else "核对程序并写报告。"
    host, ctx = writing(lab, request)
    with closing(host):
        host.bind_scope(ctx, dict(mode=mode, target="语序", products=["report"], forbid=[]))
        if mode == "delegate":
            call(host, ctx, "workspace.delegation.start", **op(
                authorization_excerpt=request, requested_outputs=["report"],
            ))
        # Saving a draft is not the end of the research mandate.
        source = call(host, ctx, "workspace.read")
        saved = call(host, ctx, "workspace.report.generate", report=draft(source.result_ref))
        report_id = saved.data["value"]["report_id"]
        run = call(host, ctx, "code.execute", **project_run(host, ctx)).data["value"]
        assert run["status"] == "succeeded" and run["stdout"].strip() == "2"
        call(host, ctx, "workspace.report.read", report_id=report_id)
