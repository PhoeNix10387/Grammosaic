"""Question-local decisions and their originals stay usable after a change of subject."""

from contextlib import closing

from grammosaic.assistant.tasks.discussion_scope import DiscussionScope, inquiry_readers
from grammosaic.assistant.tasks.memory import current_memory
from grammosaic.assistant.tasks.store import TaskStore
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.native_bindings import direct_readers
from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.runner import ResearchAgent
from grammosaic.assistant.workflows.tool_feedback import compact
from grammosaic.research.discussion import discussion_frame
from grammosaic.research.evidence_trace import read_trace
from grammosaic.research.judgment_evolution import changes
from grammosaic.research.objects import RecordTarget
from grammosaic.research.pairing_scenarios import evaluate_scenario
from tests.fixtures.assistant.source_receipts import keep, task
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study
from tests.fixtures.inquiry import comparison_analysis, decide, ok, save, seed
from tests.fixtures.saved_chart import saved_csv as saved_csv
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import op


def read(tools, ctx, handles, reader, *, expect_readers=()):
    receipt = tools.call(ctx, reader["tool"], handles.decode_inputs(reader["arguments"]))
    assert receipt.status == "ok", receipt.error
    raw = receipt.model_dump(mode="json")
    handles.register(raw)
    shown = handles.encode_receipt(compact(raw))
    assert set(expect_readers).issubset(direct_readers(tools.tools, shown))
    return shown["data"]


def judgments(question):
    return {"tool": "workspace.read", "arguments": {"part": "judgments", "question_id": question}}


def test_argument_issues_one_scoped_reader_with_the_role_and_unchanged_selection(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    question = save(client, root, dict(kind="question", text="能把观察次数翻倍吗？"))["id"]
    target = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1])
    seed(service, study, "count", [target])
    objection = dict(
        source=target, role="challenge", reason="两处转引同一例句。",
        impact="影响独立观察数。", distinguish_by="另找一次独立记录。",
    )
    decide(client, root, "apply", question_id=question, record_id="count",
           evidence_roles=[objection])
    handles = EvidenceHandles()
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)
        shown = read(tools, ctx, handles, judgments(question), expect_readers=["code.artifact"])
        [answer] = shown["judgments"]["answers"]
        assert answer["status"] == "pending" and not answer.get("evidence_reads")
        [role] = answer["evidence_roles"]
        assert all(role[k] == v for k, v in objection.items() if k != "source")
        value = read(tools, ctx, handles, role["read"])["value"]
        assert [row[-1] for row in value["selection"]["rows"]] == ["g2"]


def test_record_level_objection_can_be_read_without_changing_the_use(saved_csv):
    client, service, owner, study, _, _ = saved_csv
    root = f"/api/researches/{study}"
    q = save(client, root, dict(kind="question", text="两个库的编码一致吗？"))["id"]
    seed(service, study, "agreement", [])
    decide(client, root, "apply", question_id=q, record_id="agreement")
    objection = ok(client.post(root + "/records", json=op(
        record_type="reason", basis="inference", title="独立性",
        summary="可能转引同一例句。", content="请核查语法书页码。",
        challenges_record_ids=["agreement"],
    )))
    handles = EvidenceHandles()
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)
        shown = read(tools, ctx, handles, judgments(q), expect_readers=["research.record.read"])
        [answer] = shown["judgments"]["answers"]
        assert answer["status"] == "current" and not answer.get("evidence_reads")
        [item] = answer["record_objections"]
        assert item["summary"] == objection["summary"]
        original = read(tools, ctx, handles, item["read"])["value"]
        assert original["id"] == objection["id"]
        assert original["challenges_record_ids"] == ["agreement"]
        trace = read_trace(service, owner, study, RecordTarget(kind="record", id="agreement"))
        assert [(link.role, link.target.id) for link in trace.inputs] == [
            ("challenge", objection["id"])
        ]


def test_find_an_earlier_contrast_without_importing_its_claim_or_needing_an_analysis(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    overall = save(client, root, dict(kind="question", text="总体差别"))["id"]
    branch = save(
        client, root, dict(kind="question", text="细分后呢？", related_ids=[overall])
    )["id"]
    # Only the finding points to the data. There is no table on the question.
    target = dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1])
    seed(service, study, "earlier-subgroup", [target])
    decide(client, root, "apply", question_id=branch, record_id="earlier-subgroup")
    scope = DiscussionScope.resolve({}, {})
    memory = current_memory(service, owner, study, None, [], scope=scope)
    handles = EvidenceHandles()
    opening = handles.encode(inquiry_readers(memory["inquiry"]))
    assert not opening.get("focus") and not scope.record_ids
    assert "earlier-subgroup" not in str(opening) and "data.csv" not in str(opening)
    links = {q["id"]: q for q in opening["questions"]}
    assert "read" not in links[overall]
    assert links[branch]["finding_counts"] == {"current": 1}
    with closing(ResearchTools(service, service.config)) as tools:
        assert "workspace.read" in direct_readers(tools.tools, opening["questions"])
        ctx = tools.begin(owner, study)
        shown = read(tools, ctx, handles, links[branch]["read"], expect_readers=["code.artifact"])
        [answer] = shown["judgments"]["answers"]
        assert answer["record_id"] == "earlier-subgroup"
        [reader] = answer["evidence_reads"]
        value = read(tools, ctx, handles, reader)["value"]
        assert [row[-1] for row in value["selection"]["rows"]] == ["g2"]


def test_large_finding_selection_stays_exact_and_is_not_sent_as_an_entire_table(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    branch = save(client, root, dict(kind="question", text="明细所在分组"))["id"]
    rows = list(range(5, 79, 2))
    seed(service, study, "subset", [
        dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=rows),
    ])
    decide(client, root, "apply", question_id=branch, record_id="subset")
    handles = EvidenceHandles()
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)
        shown = read(tools, ctx, handles, judgments(branch), expect_readers=["evidence.result"])
        [answer] = shown["judgments"]["answers"]
        [reader] = answer["evidence_reads"]
        assert reader["tool"] == "evidence.result" and str(rows) not in str(answer)
        original = read(tools, ctx, handles, reader)["value"]
        assert original["row_indices"] == rows
        assert (original["id"], original["artifact_name"]) == (run.id, "data.csv")


def test_switch_questions_reopens_the_specified_row_and_adopted_basis(saved_csv):
    client, service, owner, study, run, _ = saved_csv
    root = f"/api/researches/{study}"
    analysis = comparison_analysis(client, root, run.id)
    questions = []
    for index, label in enumerate(("总体", "组内")):
        table = dict(run_id=run.id, artifact_name="data.csv", row_indices=[index])
        use = dict(analysis_id=analysis["id"], purpose=label, table=table)
        question = save(client, root, dict(kind="question", text=label, uses=[use]))
        questions.append(question["id"])
    choice = decide(
        client,
        root,
        "adopt",
        question_id=questions[1],
        analysis_id=analysis["id"],
        condition="仅根据第二行的组内比较",
        basis=dict(kind="code", id=run.id, artifact_name="data.csv", row_indices=[1]),
    )
    handles = EvidenceHandles()
    memory = current_memory(service, owner, study, None, [], scope=DiscussionScope.resolve({}, {}))
    index = handles.encode(inquiry_readers(memory["inquiry"]))["questions"]
    readers = {q["id"]: q["read"] for q in index}
    assert all(q["analysis_links"] == 1 and "finding_counts" not in q for q in index)
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)
        left, right = [
            read(tools, ctx, handles, readers[q], expect_readers=["code.artifact"])["judgments"]
            for q in questions
        ]
        assert "basis_read" not in left and left.get("adoption") is None
        assert right["adoption"]["id"] == choice["id"]
        assert right["basis_read"] == right["analyses"][0]["table_read"]
        for view, expected in ((left, "g1"), (right, "g2")):
            table = read(tools, ctx, handles, view["analyses"][0]["table_read"])["value"]
            assert [row[-1] for row in table["selection"]["rows"]] == [expected]


def test_question_materials_retain_version_and_role_after_working_copy_changes(foundation_app):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, ["grambank:GB020"])
    original = materials["grambank:GB020"]["adoption"]

    def narrow(code):
        result = ok(
            client.post(
                root + "/materials/categories",
                json=op(material_id=original["id"], included_codes=[code]),
            )
        )
        return result["materials"][0]["adoption"]

    alternative = narrow("GB020-0")
    question = save(
        client,
        root,
        dict(
            kind="question",
            text="哪些语言纳入？",
            material_uses=[
                dict(adoption=original, purpose="原编码", role="adopted"),
                dict(adoption=alternative, purpose="用于核查", role="candidate", reason="另行核对"),
            ],
        ),
    )["id"]
    current = narrow("GB020-1")
    assert current not in (original, alternative)
    handles = EvidenceHandles()
    scope = DiscussionScope.resolve({}, {})
    memory = current_memory(service, owner, study, None, [], scope=scope)
    opening = handles.encode(inquiry_readers(
        memory["inquiry"], materials=service.get(owner, study)["materials"]
    ))
    assert opening["focus"] == question
    assert not any(t.kind == "material" and t.id == original["id"] for t in scope.targets)
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)
        shown = read(tools, ctx, handles, opening["read"])["judgments"]
        assert "sample_checks" not in shown
        uses = shown["material_uses"]
        assert opening["material_uses"] == uses
        assert [item["role"] for item in uses] == ["adopted", "candidate"]
        assert uses[1]["reason"] == "另行核对"
        assert not any(item["is_working_version"] for item in uses)
        assert opening["working_materials"] == shown["working_materials"]
        [working] = shown["working_materials"]
        assert working["included_codes"] == ["GB020-1"]
        definitions = [
            read(tools, ctx, handles, use["read"])["value"] for use in uses
        ]
        definitions.append(read(tools, ctx, handles, working["current_read"])["value"])
        assert [v["material"]["adoption"] for v in definitions] == [original, alternative, current]
        assert all("adopted" not in value for value in definitions)
        store = TaskStore(service, service.config)
        task(tools, ctx, store)

        def reopen(ref, kind):
            keep(ctx, store, dict(ctx.results[ref]))
            target = RecordTarget(kind=kind, id=ref, pointer="/data")
            return read_trace(service, owner, study, target)

        decision_ref, adopted_ref, _, _ = handles.references
        judgment = reopen(decision_ref, "observation")
        definition = reopen(adopted_ref, "measurement")
        assert judgment.original["reading_tool"] == "workspace.read"
        assert judgment.original["value"]["judgments"]["material_uses"] == uses
        assert definition.original["reading_tool"] == "measurement.read"
        assert definition.original["value"]["value"]["material"]["adoption"] == original
        bare = {"tool": "measurement.read", "arguments": {"material_id": original["id"]}}
        assert read(tools, ctx, handles, bare)["value"]["material"] == definitions[2]["material"]
        # The same working copy can itself match a candidate. Do not promote that role.
        assert narrow("GB020-0") == alternative
        assert read(tools, ctx, handles, bare)["value"]["material"] == definitions[1]["material"]
        pinned = read(tools, ctx, handles, working["current_read"])["value"]
        assert pinned["material"] == definitions[2]["material"]
        again = read(tools, ctx, handles, opening["read"])["judgments"]
        assert [u["is_working_version"] for u in again["material_uses"]] == [False, True]
        assert again["material_uses"][1]["role"] == "candidate"
        assert again["working_materials"][0]["included_codes"] == ["GB020-0"]


def test_pairing_reply_opens_the_cited_scenario_and_keeps_partial_reads_exact(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB020", "dplace:SCCS1"]
    study, root, owner, _ = setup_study(client, service, columns)
    ref = ok(
        client.post(
            root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
        )
    )["summary"]["matched_sample"]["sample_ref"]
    society = "dplace:dplace-dataset-sccs:SCCS83"
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)

        def call(tool="exploration.pairing", **args):
            receipt = tools.call(ctx, tool, args)
            assert receipt.status == "ok", receipt.error
            return receipt.model_dump(mode="json")

        def compare(language):
            receipt = call(
                "exploration.pairing_compare", sample_ref=ref,
                changes=[dict(society_key=society, language_key=language, basis="核对调查对象")],
            )
            return receipt["data"]["value"]["scenario_ref"]

        named = compare("grambank:cire1240")
        change = call(view="changes", scenario_ref=named)
        history = ResearchAgent(tools, ctx).handles.thread_addresses()
        withheld = compare(None)
        call(view="overview", scenario_ref=withheld)
        call(view="differences", scenario_ref=withheld)
        members = call(view="members", scenario_ref=named, limit=1)
        empty = call(view="changes", scenario_ref=named, offset=1)
        agent = ResearchAgent(tools, ctx, thread_addresses=history)
        result = agent.bind_reply_links({"text": (
            "[改配](E1) [上一问的对应](E2) [另一方案](E3) [本问的计数](E4) "
            "[本问的变化](E5) [首页](E6) [空页](E7) [依据](E2#/data/value/items/0/basis) "
            "[不存在](E2#/data/value/items/1) [未发出](E8)"
        )})
        links = result["inline_links"]
        assert links["E1"] == links["E2"] == dict(kind="common_sample", id=ref, scenario_ref=named)
        assert links["E3"] == links["E4"] == links["E5"] == dict(
            kind="common_sample", id=ref, scenario_ref=withheld
        )
        for href, receipt in (
            ("E6", members), ("E7", empty), ("E2#/data/value/items/0/basis", change),
        ):
            assert links[href]["location"] == dict(
                kind="observation",
                id=receipt["result_ref"],
                pointer=href.partition("#")[2] or "/data",
            )
        assert len(links) == 8

        # Cross-question comparisons refer to the page as saved, not a single live trial.
        page = call(view="alternatives", sample_ref=ref)
        store = TaskStore(service, service.config)
        task(tools, ctx, store)
        keep(ctx, store, dict(ctx.results[page["result_ref"]]))
        target = RecordTarget(kind="observation", id=page["result_ref"], pointer="/data")
        details = read_trace(service, owner, study, target).original
        assert details["reading_tool"] == "exploration.pairing"
        rows = details["value"]["value"]["items"]
        assert {r["scenario_ref"]: r["scenario"] for r in rows} == {named: 164, withheld: 163}
        assert {r["baseline"] for r in rows} == {164}
        assert next(r for r in rows if r["scenario_ref"] == named)[
            "scenario_language_object_levels"
        ] == {"language": 163, "dialect": 1}

        # A saved selection may be an array, not an entire scenario. Preserve
        # the requested coordinates and label its reader without expanding it.
        quality = call(view="quality", sample_ref=ref, search="SCCS83")
        for receipt, key in ((quality, "rows"), (change, "items")):
            keep(ctx, store, dict(ctx.results[receipt["result_ref"]]))
            selected = RecordTarget(
                kind="observation", id=receipt["result_ref"], pointer=f"/data/value/{key}"
            )
            original = read_trace(service, owner, study, selected).original
            assert original["reading_tool"] == "exploration.pairing"
            assert original["value"] == receipt["data"]["value"][key]
            assert [r["society_key"] for r in original["value"]] == [society]


def test_decisions_bind_only_the_selected_question_and_revert_even_after_a_new_trial(
    foundation_app,
):
    client, service = foundation_app
    columns = ["grambank:GB020", "dplace:SCCS1"]
    study, root, owner, materials = setup_study(client, service, columns)
    ref = ok(
        client.post(
            root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
        )
    )["summary"]["matched_sample"]["sample_ref"]
    society = "dplace:dplace-dataset-sccs:SCCS83"
    named, withheld = [
        evaluate_scenario(
            service,
            owner,
            study,
            dict(
                sample_ref=ref,
                changes=[dict(society_key=society, language_key=lang, basis="核对调查对象")],
            ),
        )["scenario_ref"]
        for lang in ("grambank:cire1240", None)
    ]
    original = materials[columns[0]]["adoption"]
    left = save(
        client,
        root,
        dict(
            kind="question",
            text="按调查方言编码",
            material_uses=[dict(adoption=original, purpose="方言取值", role="adopted")],
            evidence_uses=[
                dict(
                    target=dict(kind="common_sample", id=ref + "/exact_glottocode"),
                    purpose="精确匹配对照",
                )
            ],
        ),
    )["id"]

    def choose(q, action, scenario, reason, previous=None):
        decision = dict(
            kind="pairing",
            question_id=q,
            expected_question_version=1,
            sample_ref=ref,
            scenario_ref=scenario,
            disposition=action,
            previous_id=previous,
        )
        return ok(
            client.post(
                root + "/samples/pairing/decision", json=op(reason=reason, decision=decision)
            )
        )["id"]

    adopted = choose(left, "adopt", named, "调查地点更合适")
    trial = choose(left, "compare", withheld, "暂不采用剔除方案", adopted)
    handles = EvidenceHandles()
    with service.database.session() as session:
        study_row = service.owned(session, owner, study)
        snapshot = changes(session, study)
        frame = discussion_frame(session, study_row, None, [], decisions=snapshot)
        assert frame == discussion_frame(session, study_row, None, [])
    current = handles.encode(inquiry_readers(frame, materials=materials.values()))
    assert current["material_uses"][0]["is_working_version"] is True
    assert "working_materials" not in current
    [effective] = current["pairings"]
    assert effective["decision_id"] == adopted
    assert effective["basis"] == "adopted_scenario"
    assert effective["reason"] == "调查地点更合适"
    assert handles.decode_inputs(effective["read"]["arguments"])["scenario_ref"] == named
    [checks] = current["sample_checks"]
    assert checks["basis"] == "original_sample"
    exact = current["evidence_uses"][0]["read"]
    assert handles.decode_inputs(exact["arguments"])["target"]["id"] == ref + "/exact_glottocode"
    assert handles.decode_inputs(checks["candidates_read"]["arguments"])["sample_ref"] == ref
    assert "rows" not in checks

    right = save(client, root, dict(kind="question", text="按调查语言编码"))["id"]
    compare = choose(right, "compare", named, "只比较")
    with closing(ResearchTools(service, service.config)) as tools:
        ctx = tools.begin(owner, study)

        def open_reader(reader):
            return read(tools, ctx, handles, reader)

        assert "pairings" not in open_reader(judgments(right))["judgments"]
        alternative = choose(right, "adopt", withheld, "地点有歧义", compare)
        other = open_reader(judgments(right))["judgments"]
        assert other["pairings"][0]["decision_id"] == alternative
        assert "material_uses" not in other
        reopened = read(
            tools,
            ctx,
            handles,
            current["read"],
            expect_readers=[
                "measurement.read",
                "exploration.sample",
                "exploration.pairing",
                "exploration.diagnose",
                "workspace.read",
            ],
        )["judgments"]
        assert reopened["pairings"] == current["pairings"]
        assert reopened["sample_checks"] == current["sample_checks"]
        assert reopened["material_uses"] == current["material_uses"]
        material = open_reader(reopened["material_uses"][0]["read"])["value"]["material"]
        assert material["adoption"] == original
        assert open_reader(exact)["evidence"]["original"]["match_filter"] == "exact_glottocode"
        # Even without a saved direct reading, a mounted subset keeps its precise identity.
        mounted = handles.encode(inquiry_readers({"sample_refs": [ref, ref + "/exact_glottocode"]}))
        assert "pairings" not in mounted and "selection_read" not in checks
        [from_run] = mounted["sample_checks"]
        assert from_run["formation_read"] == checks["formation_read"]
        subset = open_reader(from_run["selection_read"])["value"]
        assert subset["match_filter"] == "exact_glottocode"
        assert subset["sample_ref"] == exact["arguments"]["target"]["id"]
        [change] = open_reader(effective["changes_read"])["value"]["items"]
        assert change["society_key"] == society
        assert change["after_language_key"] == "grambank:cire1240"
        formation = open_reader(checks["formation_read"])["value"]["formation"]
        assert "candidate_pairs" in {stage["stage"] for stage in formation["stages"]}
        audit = open_reader(checks["candidates_read"])["value"]
        assert audit["selected"]["units"] > audit["selected"]["joint"]
        missing = next(
            p for p in audit["patterns"] if p["pattern"]["connection"] == "language_without_society"
        )
        original_rows = open_reader(
            {
                "tool": "exploration.diagnose",
                "arguments": dict(
                    sample_ref=audit["sample_ref"],
                    audit=dict(pattern=missing["pattern"]),
                    view="records",
                    limit=1,
                ),
            }
        )["value"]
        assert original_rows["total"] == missing["units"]
        [row] = original_rows["rows"]
        assert row["language_key"] and not row["society_key"]
        assert row["original"]["exclusions"]

        back = choose(left, "withdraw", named, "恢复原对应", trial)
        choose(left, "compare", withheld, "另看一个对照", back)
        [original_choice] = open_reader(current["read"])["judgments"]["pairings"]
        assert original_choice["basis"] == "original_sample"
        assert original_choice["reason"] == "恢复原对应"
        assert original_choice["decision_id"] == back
        assert "scenario_ref" not in original_choice
        assert (
            open_reader(original_choice["read"])["value"]["sample_ref"] == effective["sample_ref"]
        )
        history = open_reader(original_choice["history_read"])["judgments"]["changes"]
        assert history[0]["decision"]["previous_id"] is None
        assert [e["reason"] for e in history if e["id"] == adopted] == ["调查地点更合适"]
        assert all(e["decision"]["question_id"] == left for e in history)
        assert open_reader(judgments(right))["judgments"]["pairings"] == other["pairings"]
