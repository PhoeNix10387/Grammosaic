"""Verify durable reading positions through real, isolated research stores."""

import csv
import json

import pytest

from grammosaic.app.research.discussions import freeze_reference
from grammosaic.assistant.tasks.discussion_scope import inquiry_readers, operation_targets
from grammosaic.assistant.tasks.memory import discussion_targets
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import receipt_inputs
from grammosaic.assistant.workflows.direction_repair import LinkRepair
from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research import code
from grammosaic.research.cited_objects import cited_objects, original_reader
from grammosaic.research.code_inputs import ArtifactInput, resolve_files
from grammosaic.research.code_views import ViewSource, save_chart
from grammosaic.research.discussion import DiscussionUpdate
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.inquiry import AnalysisReading, QuestionReading
from grammosaic.research.inquiry_withdrawal import _reapply, _remove_links
from grammosaic.research.objects import ChartMemberFocus, CodeReference
from grammosaic.research.path import read as read_path
from grammosaic.research.report_evidence import report_link_labels
from tests.fixtures.assistant.report_author import writing_task
from tests.fixtures.inquiry import (
    answers,
    comparison_analysis,
    decide,
    ok,
    question_with_tables,
    save,
    seed,
)
from tests.fixtures.saved_chart import add_csv, command
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def test_same_analysis_distinct_purposes_rows_and_runs(saved_csv, monkeypatch):
    client, service, owner, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    rerun = run.model_copy(update={"id": "rerun", "operation_id": "redo", "artifacts": []})
    name = "summary.csv"
    header = b"families,rate\n" + b"0,0\n" * 6
    add_csv(service, run, name, header + b"13,85.1\n9,80.3\n")
    add_csv(service, rerun, name, header + b"8,79.9\n")
    analysis = comparison_analysis(client, root, run.id, rerun.id)
    first = dict(run_id=run.id, artifact_name=name, row_indices=[6])
    second = dict(first, row_indices=[7])
    third = dict(first, run_id=rerun.id)
    content = question_with_tables(
        analysis,
        ("语系等权", "support", first),
        ("每组至少两种语言", "check", second),
        ("重算", "check", third),
        ("比较起点", "reference", first),
        ("总体分析", "subject", None),
        ("方法核查", "check", None),
    )
    with monkeypatch.context() as patch:
        original = code.read_table_selection
        reads = []

        def observe(path, rows, **kwargs):
            reads.append(rows)
            return original(path, rows, **kwargs)

        patch.setattr(code, "read_table_selection", observe)
        q = save(client, root, content)
        assert reads == [[6, 7], [6]]
        q = save(client, root, {**content, "text": "各语系的倾向一致吗？"}, q)
        assert reads == [[6, 7], [6]]
    (item,) = ok(client.get(root + "/history/work"))["inquiry"]["items"]
    assert item == q and item["content"]["uses"] == content["uses"]
    discussion = inquiry_readers({"analyses": item["content"]["uses"]})
    assert [u["table_read"]["arguments"] for u in discussion["analyses"][:3]] == [
        dict(run_id=r.id, name=name, row_indices=[i]) for r, i in ((run, 6), (run, 7), (rerun, 6))
    ]
    for use, expected in zip(
        item["content"]["uses"][:3], [["13", "85.1"], ["9", "80.3"], ["8", "79.9"]], strict=True
    ):
        target = AnalysisReading.model_validate(use["table"]).target()
        trace = read_trace(service, owner, rid, target)
        assert trace.original["table"]["rows"] == [expected]
        assert {link.label for link in trace.uses if link.target and link.target.id == q["id"]} == {
            u["purpose"] for u in content["uses"] if u["table"] == use["table"]
        }
        assert (
            original_reader(target.model_dump())["arguments"]["row_indices"] == target.row_indices
        )
        assert f"第 {target.row_indices[0] + 1} 条" in report_link_labels({})(target)

    for bad in (dict(first, row_indices=[8]), dict(third, row_indices=[7]), first):
        invalid = question_with_tables(
            analysis, ("位置一", "support", first), ("位置二", "support", bad)
        )
        assert client.post(root + "/inquiry", json=op(content=invalid)).status_code in (400, 422)
    assert ok(client.get(root + "/history/work"))["inquiry"]["items"] == [q]
    previous = QuestionReading(
        kind="question_use", question_id=q["id"], version=q["version"], use_index=0
    )
    uses = list(content["uses"])
    uses[0], uses[1] = uses[1], uses[0]
    edited = save(client, root, {**content, "uses": uses}, q)
    current = previous.model_copy(update={"version": edited["version"]})
    assert previous.target(service, owner, rid).row_indices == [6]
    assert current.target(service, owner, rid).row_indices == [7]


def test_one_reply_links_distinct_uses_and_repairs_only_the_failed_location(saved_csv):
    client, service, owner, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    analysis = comparison_analysis(client, root, run.id)
    first = dict(run_id=run.id, artifact_name="data.csv", row_indices=[0])
    second = dict(first, row_indices=[1])
    content = question_with_tables(
        analysis, ("甲组", "support", first), ("乙组", "support", second)
    )
    tools, ctx, store = writing_task(client, service.config, ok(client.get(root)))

    def finish(direction, repair=False):
        return store.write(
            ctx.task_id,
            ctx.task_generation,
            "result",
            {"text": "The groups differ.", "disposition": "answer"},
            status="succeeded",
            reply_direction=(direction, {}),
            offer_repair=repair,
        )

    try:
        update = DiscussionUpdate(action="open", text=content["text"], analysis=content["uses"])
        update.analysis[1].table.row_indices = [4]
        receipt = finish(update, repair=True)
        assert list(receipt.analysis_errors) == [2]
        assert not ok(client.get(root + "/history/work"))["inquiry"]["items"]
        # An attempted correction must not replace an accepted use or its explanation.
        pointer = dict(analysis_id=analysis["id"], index=2, table=first)
        assert LinkRepair(analysis=pointer).apply(update, receipt) == update
        repair = LinkRepair(
            analysis=[dict(pointer, index=1, table=second), dict(pointer, table=second)]
        )
        assert finish(repair.apply(update, receipt))
    finally:
        tools.close()
    (left,) = ok(client.get(root + "/history/work"))["inquiry"]["items"]
    assert left["content"]["uses"] == content["uses"]
    source = QuestionReading(kind="question_use", question_id=left["id"], version=1, use_index=0)
    edited = save(client, root, dict(content, uses=content["uses"][1:]), left)
    assert source.target(service, owner, rid).row_indices == [0]
    current = source.model_copy(update={"version": edited["version"]})
    assert current.target(service, owner, rid).row_indices == [1]


def test_direct_counterexamples_keep_independent_edits_and_unlink_without_erasing(saved_csv):
    client, service, owner, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    target = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[0])
    first = dict(target=target, role="challenge", purpose="反例")
    second = dict(first, target=dict(target, row_indices=[1]), purpose="另一条反例")
    question = dict(kind="question", text="能否推广？")
    saved = save(client, root, dict(question, evidence_uses=[first, second]))
    revised = save(client, root, dict(question, text="能否推广到组内？"), saved)
    links = revised["content"]["evidence_uses"]
    assert links == saved["content"]["evidence_uses"]
    edited = dict(links[1], purpose="组内反例")
    assert _reapply(links, [links[0], edited], [links[1]]) == [edited]
    assert not _remove_links(revised["content"], set(), {(run.id, "data.csv")})["evidence_uses"]
    removed = save(client, root, dict(question, evidence_uses=[]), revised)
    assert not removed["content"]["evidence_uses"]
    old = AnalysisReading(run_id=run.id, artifact_name="data.csv", row_indices=[0]).target()
    trace = read_trace(service, owner, rid, old)
    assert trace.original["table"]["rows"] == [["B", "2", "g1"]]


def test_same_mark_same_members_different_reference_sets(saved_csv, tmp_path):
    client, service, owner, rid, run, _ = saved_csv
    root = "/api/researches/" + rid
    name = "members.csv"
    add_csv(service, run, name, ("id\n" + "".join(f"l{i}\n" for i in range(510))).encode())
    spec = command()
    chosen, reference = list(range(58)), list(range(510))
    for role, rows in (("numerator", chosen), ("denominator", reference)):
        spec.selections[0].sources.append(
            ViewSource(
                artifact_name=name,
                row_indices=rows,
                sample_members=True,
                member_unit="language",
                member_group="observations",
                member_role=role,
            )
        )
    chart = save_chart(service, owner, rid, run.id, spec)
    analysis = comparison_analysis(client, root, run.id)
    locations, targets = [], []
    for size in (93, 510):
        ref = CodeReference(
            run_id=run.id,
            artifact_name=chart.name,
            selection_ids=["row-0"],
            member_focus=ChartMemberFocus(
                run_id=run.id,
                artifact_name=name,
                role="records",
                row_indices=chosen,
                reference_rows=reference[:size],
            ),
        )
        frozen = freeze_reference(service, owner, rid, ref)
        receipt = dict(
            tool="workspace.reference",
            status="ok",
            data={"value": frozen},
            input={"reference": ref.model_dump(mode="json")},
            result_ref=f"result:{size}",
        )
        (target,) = cited_objects(receipt, for_write=True)
        assert target == ref.target()
        related, _ = discussion_targets([frozen])
        assert target in related
        assert [
            item.row_indices
            for item in related
            if item.artifact_name == target.member_focus.artifact_name
        ] == [reference[:size]]
        assert original_reader(target.model_dump())["arguments"]["target"] == target.model_dump()
        assert f"参照 {size} 条" in report_link_labels({})(target)
        locations.append(ref.model_dump(mode="json", exclude_none=True, exclude={"kind"}))
        targets.append(target)
    assert not targets[0].overlaps(targets[1])
    assert not targets[0].covers(targets[1])
    assert not targets[0].model_copy(update={"member_focus": None}).covers(targets[0])
    q = save(
        client,
        root,
        question_with_tables(
            analysis, ("同组内", "support", locations[0]), ("全部语言", "support", locations[1])
        ),
    )
    for size, target, purpose in zip((93, 510), targets, ("同组内", "全部语言"), strict=True):
        trace = read_trace(service, owner, rid, target)
        assert {x.label for x in trace.uses if x.target and x.target.id == q["id"]} == {purpose}
        (denominator,) = [x.target for x in trace.inputs if x.label == "本次比较的分母"]
        assert denominator.row_indices == reference[:size] and denominator.artifact_name == name
    _verify_mounts(service, owner, rid, q, targets, tmp_path)
    _verify_review(client, service, owner, rid, q, targets)
    for error in (
        {"role": "numerator"},
        {"reference_rows": [*chosen, 510]},
        {"row_indices": [95]},
    ):
        broken = {**locations[0], "member_focus": {**locations[0]["member_focus"], **error}}
        invalid = question_with_tables(analysis, ("错误参照", "support", broken))
        assert client.post(root + "/inquiry", json=op(content=invalid)).status_code == 400
    assert not _remove_links(q["content"], set(), {(run.id, name)})["uses"]


def _verify_mounts(service, owner, rid, q, targets, tmp_path):
    discussion = inquiry_readers(
        {
            "analyses": q["content"]["uses"],
            "focus": q["id"],
            "questions": [{"id": q["id"], "version": q["version"]}],
        }
    )
    assert str(targets[0].member_focus.row_indices) not in json.dumps(discussion)
    tools = ResearchTools(service, service.config)
    try:
        ctx = tools.begin(owner, rid)
        agent = ResearchAgent(
            tools,
            ctx,
            TaskRequirements(allowed_tools=["workspace.read", "code.artifact", "code.execute"]),
        )
        full = tools.call(ctx, "workspace.read", {"part": "inquiry"})
        assert full.status == "ok", full.error
        view = compact(full.model_dump(mode="json"))
        assert str(targets[0].member_focus.row_indices) not in json.dumps(view)
        current = next(x for x in view["data"]["inquiry"]["items"] if x["id"] == q["id"])
        assert current["uses_read"]["tool"] == "evidence.result"
        assert (
            current["content"]["uses"][0]["table_read"] == discussion["analyses"][0]["table_read"]
        )
        for use, target in zip(discussion["analyses"], targets, strict=True):
            read = use["table_read"]
            assert read["arguments"]["target"]["kind"] == "question_use"
            trace = tools.call(ctx, read["tool"], read["arguments"])
            assert trace.status == "ok", trace.error
            payload = trace.model_dump(mode="json")
            assert cited_objects(payload) == [target]
            assert list(operation_targets(ctx.trace[-1:])) == [target]
            agent.handles.register(payload)
            view = agent.handles.encode(compact(payload))
            assert receipt_inputs(view) == {"artifact"}
            assert str(target.member_focus.row_indices) not in json.dumps(view)
            marks = view["data"]["evidence"]["original"]["selected_marks"]
            full = marks["focus"]["denominator"]
            mounts = [marks["member_input"], full["member_input"]]
            files = agent.trusted_arguments(
                "code.execute", agent.handles.decode_inputs({"files": mounts})
            )["files"]
            selected, compared = files
            assert selected["row_indices"] == target.member_focus.row_indices
            assert compared["row_indices"] == target.member_focus.reference_rows
            folder = tmp_path / use["purpose"]
            resolve_files(service, owner, rid, [ArtifactInput(**f) for f in files], folder)
            for f in files:
                with (folder / f["name"]).open(encoding="utf-8-sig") as fp:
                    assert list(csv.reader(fp))[1:] == [[f"l{i}"] for i in f["row_indices"]]
            args = agent.handles.decode_inputs(full["read"]["arguments"])
            assert (
                agent.trusted_arguments("code.artifact", args)["row_indices"]
                == compared["row_indices"]
            )
            with pytest.raises(ValueError, match="different table or run"):
                agent.trusted_arguments("code.artifact", {**args, "name": "other.csv"})
            assert payload == trace.model_dump(mode="json")
        mark = targets[0].model_dump(mode="json", exclude={"member_focus"})
        bare = tools.call(ctx, "workspace.read", {"part": "evidence", "target": mark})
        assert bare.status == "ok", bare.error
        payload = bare.model_dump(mode="json")
        agent.handles.register(payload)
        view = agent.handles.encode(compact(payload))
        assert receipt_inputs(view) == {"artifact"}
        assert str(targets[0].member_focus.row_indices) not in json.dumps(view)
        by_role = {link["label"]: link for link in view["data"]["evidence"]["inputs"]}
        for label, rows in [
            ("分子", targets[0].member_focus.row_indices),
            ("完整分母", targets[1].member_focus.reference_rows),
        ]:
            link = by_role[label]
            args = agent.handles.decode_inputs(link["read"]["arguments"])
            assert agent.trusted_arguments("code.artifact", args)["row_indices"] == rows
            inputs = agent.handles.decode_inputs({"files": [link["selected_file"]]})
            assert (
                agent.trusted_arguments("code.execute", inputs)["files"][0]["row_indices"] == rows
            )
        issued = discussion["analyses"][0]["table_read"]["arguments"]["target"]
        for bad in ({"version": q["version"] + 1}, {"use_index": 5}, {"question_id": "missing"}):
            failed = tools.call(
                ctx, "workspace.read", {"part": "evidence", "target": {**issued, **bad}}
            )
            assert failed.status == "error"
    finally:
        tools.close()


def _verify_review(client, service, owner, rid, q, targets):
    root = "/api/researches/" + rid
    expected = {}
    for key, target in zip(("within", "overall"), targets, strict=True):
        expected[key] = [target.model_dump(mode="json")]
        seed(service, rid, key, expected[key])
        decide(client, root, "apply", question_id=q["id"], record_id=key)
    graph = ok(client.get(root + "/history/work"))["inquiry"]
    assert {item["id"]: item["readings"] for item in graph["findings"]} == expected
    path = read_path(service, owner, rid)
    assert {
        node.record_id: node.target.member_focus
        for node in path.nodes
        if node.record_id in expected
    } == {"within": targets[0].member_focus, "overall": targets[1].member_focus}
    member = targets[0].member_focus
    source = dict(kind="code", id=member.run_id, artifact_name=member.artifact_name)
    # An event shared by both readings, a row in the smaller denominator and a
    # row in the full denominator have three distinct roles in the same chart.
    decide(client, root, "correct_fact", source={**source, "row_indices": [100]})
    uses = answers(client, root, q["id"])
    assert uses["within"]["status"] == "current"
    assert uses["overall"]["status"] == "pending"
    decide(client, root, "correct_fact", source={**source, "row_indices": [89]})
    uses = answers(client, root, q["id"])
    assert uses["within"]["status"] == "pending"
    assert len(uses["overall"]["causes"]) == 2


def test_withdraw_only_the_exact_usage_while_preserving_an_independent_edit():
    table = dict(run_id="run", artifact_name="table.csv", row_indices=[6, 7])
    previous = question_with_tables(
        {"id": "analysis"},
        ("原结果", "support", table),
        ("分组检查", "check", dict(table, row_indices=[8])),
    )
    (kept, removed) = previous["uses"]
    edited = {**kept, "table": dict(table, row_indices=[7, 6]), "purpose": "组内结果"}
    assert _reapply(previous["uses"], [edited, removed], [kept]) == [edited]
