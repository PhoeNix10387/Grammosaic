"""A new turn can use the sample made by the preceding turn without a material lookup."""

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from tests.fixtures.assistant.native import current_frame, response, tool_receipts, user_text
from tests.fixtures.assistant.tools import create, start
from tests.fixtures.assistant.tools import tools as tools


def test_followup_reads_identified_population_from_its_actual_opening(tools):
    measurements = ["grambank:GB079", "dplace:SCCS787"]
    research = create(tools)

    class Reader:
        def __init__(self):
            self.samples = []
            self.saw_cells = False
            self.lookups = []

        async def respond(self, **call):
            messages = call["input"]
            frame = current_frame(messages)
            question = user_text(messages)
            if "沿用上表" in question:
                [population] = [
                    s for t in frame["previous_turns"] for s in t.get("common_samples", [])
                ]
                [table] = population["tables"]
                assert table["weighting"] == "members" and table["axes"] == measurements
                assert sorted(c["members"] for c in table["cells"]) == [2, 5, 10, 11, 17, 29]
                assert population["source_coverage"][1]["source_observed_objects"] == 186
                return response({"step": {"kind": "answer", "text": "沿用已保存的六格。"}}), {}
            followup = "六个格子" in question
            name = "exploration.sample" if followup else "data.connections"
            read = next((r for r in tool_receipts(messages) if r.get("tool") == name), None)
            if read:
                assert read["status"] == "ok", read
                value = read["data"]["value"]
                if followup:
                    assert value["sample_ref"].startswith("sample.")
                    assert sorted(c["members"] for c in value["table"]["cells"]) == [
                        2,
                        5,
                        10,
                        11,
                        17,
                        29,
                    ]
                    self.saw_cells = True
                else:
                    sample_ref = value["summary"]["matched_sample"]["sample_ref"]
                    assert sample_ref.startswith("sample.")
                    self.samples.append(sample_ref)
                step = {
                    "kind": "answer",
                    "text": "六格均已核对。" if followup else "共同样本有 74 对。",
                }
            elif name.replace(".", "__") not in {t["name"] for t in call["tools"]}:
                assert not followup, "The attached population should open its reader directly."
                step = {"kind": "tools", "names": [name]}
            else:
                if followup:
                    [locator] = [
                        entry
                        for turn in frame["previous_turns"]
                        for entry in turn.get("common_samples", [])
                    ]
                    assert locator["count"] == 74 and locator["reader"] == name
                    assert locator["unit"] == "language_society_pair"
                    assert "Contact" in locator["column_names"][1]
                    col = locator["source_coverage"][1]
                    assert col["usable_objects"] == 87 and col["source_observed_objects"] == 186
                    args = {
                        "sample_ref": locator["sample_ref"],
                        "view": "table",
                        "column_ids": locator["column_ids"],
                    }
                else:
                    args = {"kind": "coverage", "measurement_ids": measurements}
                self.lookups.append(name)
                step = {"kind": "tool", "name": name, "arguments": args}
            scope = (
                dict(mode="research", target=question, products=["table"], forbid=[])
                if followup and not read else None
            )
            return response({"step": step}, scope=scope), {}

        async def close(self):
            pass

    reader = Reader()
    runtime = AssistantRuntime(tools.service, tools.config, lambda: reader)
    try:
        for question in [
            "核对两项测量的共同覆盖",
            "用刚才那 74 例看看六个格子。",
            "请沿用上表说明差异。",
        ]:
            task = start(runtime, research, question)
            runtime._execute("alice", research["id"], task)
            final = runtime.store.get("alice", research["id"], task["id"])
            assert final["status"] == "succeeded", final.get("error")
        assert (
            len(reader.samples) == 1
            and reader.saw_cells
            and reader.lookups == ["data.connections", "exploration.sample"]
        )
    finally:
        runtime.close()


def test_object_focus_distinguishes_equal_counts_recovers_cells_and_excludes_siblings():
    from grammosaic.assistant.tasks.followup import conversation_index

    sample = dict(
        sample_ref="sample.old",
        count=3,
        unit="language_society_pair",
        source_coverage=[{"usable_objects": 7, "source_observed_objects": 9}],
    )
    subset = dict(
        sample_ref="sample.exact",
        count=3,
        unit="language_society_pair",
        match_filter="exact_glottocode",
    )
    table = {"weighting": "members", "cell_count": 1, "cells": [{"members": 3, "weight": 3}]}
    weighted = {**table, "weighting": "equal_language", "cells": [{"members": 3, "weight": 2}]}

    def turn(task, event, samples, **extra):
        return [
            dict(
                task_id=task,
                generation=1,
                event_id=event,
                kind="message",
                source="user_request",
                **extra,
            ),
            dict(
                task_id=task,
                generation=1,
                event_id=event + 1,
                kind="task_history_index",
                common_samples=samples,
            ),
            dict(task_id=task, generation=1, event_id=event + 2, kind="result", source="assistant"),
        ]

    def supplied(history, references=(), parent=None):
        _, turns, _ = conversation_index(history, parent, references)
        return [s for t in turns for s in t.get("common_samples", [])]

    history = turn(
        "pair", 1, [sample, subset, {**subset, "tables": [table]}, {**subset, "tables": [weighted]}]
    )
    both = supplied(history)
    assert len(both) == 2 and both[1]["tables"] == [table, weighted]
    axes = [["a","b"],["b","a"]]
    views = [
        {**sample, "tables": [dict(table, axes=order)], "sample_reading": {"axes": order}}
        for order in axes
    ]
    merged,=supplied(turn("two",1,[sample,*views]))
    assert [t["axes"] for t in merged["tables"]]==axes
    readings=[dict(sample_ref="sample.old",sample_reading={"estimate":{"part":side}})
              for side in ("reference","comparison")]
    assert supplied(turn("compare",1,readings))==readings
    history += turn("text", 4, [])
    assert supplied(history) == both
    assert supplied(history, [{"kind": "literature", "work_id": "paper"}]) == []
    assert supplied(history, [{"kind": "common_sample", "sample_ref": "sample.exact"}]) == [both[1]]
    # Sending a sample for discussion establishes the referent even without a new read.
    history += turn("discuss", 7, [], common_samples=[subset])
    assert supplied(history) == [both[1]]
    assert supplied(history, parent="pair") == both

    uses = [
        {
            **sample,
            "sample_reading": {
                "weighting": "members",
                "axes": ["a", "b"],
                "cell": ["one", "two"],
                "metric": m,
            },
        }
        for m in ("row_proportion", "column_proportion", "joint_proportion")
    ]
    readings = turn("rates", 20, [*uses, uses[1]])
    assert supplied(readings) == uses
    assert supplied(readings, references=[{"kind": "common_sample", **uses[1]}]) == [uses[1]]
    history += turn("later", 10, [{**sample, "tables": [weighted]}])
    assert supplied(history)[0]["tables"] == [weighted]
    assert supplied(history, parent="pair") == both


def test_sample_progress_distinguishes_the_joint_language_levels_from_the_parent():
    from grammosaic.assistant.workflows.object_facts import common_sample_locator

    value = {
        "sample_ref": "sample.one",
        "unit": "language_society_pair",
        "count": 5,
        "language_count": 3,
        "society_count": 4,
        "formation": {
            "stages": [
                {
                    "stage": "candidate_pairs",
                    "language_count": 4,
                    "language_object_levels": {"language": 4},
                },
                {
                    "stage": "joint_usable",
                    "language_count": 3,
                    "language_object_levels": {"language": 2, "dialect": 1},
                },
            ]
        },
    }
    assert common_sample_locator("exploration.sample", value)["language_object_levels"] == {
        "language": 2,
        "dialect": 1,
    }
    for restriction in (
        {"match_filter": "exact_glottocode"},
        {"estimate": {"unit_count": 4}},
        {"diagnosis": {"sample_ref": "sample.one", "audit": {}}},
    ):
        scoped = {**value, **restriction}
        assert "language_object_levels" not in common_sample_locator("exploration.sample", scoped)
    value["language_count"] = 2
    assert "language_object_levels" not in common_sample_locator("exploration.sample", value)


def test_large_scope_keeps_full_overview_available_and_does_not_repeat_member_ids():
    from grammosaic.assistant.workflows.object_facts import common_sample_locator

    identifiers = [str(i) for i in range(200)]
    value = {
        "sample_ref": "sample.one",
        "count": 100,
        "unit": "original_language",
        "selection": {"glottocodes": identifiers, "family_roots": ["root"]},
        "columns": {"measure": {"name": "Measure", "included_codes": []}},
    }
    locator = common_sample_locator("exploration.sample", value)
    assert locator["selection"] == {
        "glottocodes": {"item_count": 200, "detail_view": "overview"},
        "family_roots": ["root"],
    }
    assert locator["column_conditions"]["measure"]["included_codes"] == []
    assert value["selection"]["glottocodes"] == identifiers


def test_sample_directory_preserves_empty_inclusions_and_unfrozen_counts():
    from grammosaic.assistant.workflows.object_facts import common_sample_locator, connection_facts

    value = {
        "sample_ref": "sample:filtered",
        "count": 0,
        "unit": "original_language",
        "selection": {"family_roots": [], "excluded_family_roots": [], "glottocodes": None},
        "columns": {"var": {"name": "V", "scope": {"glottocodes": []}}},
    }
    locator = common_sample_locator("exploration.sample", value)
    assert locator["selection"] == {"family_roots": []}
    assert locator["column_conditions"]["var"]["scope"] == {"glottocodes": []}
    count = {"common_units": 0, "not_frozen": "excluded_measurement"}
    data = {"kind": "coverage", "summary": {"columns": [], "matched_sample": count}}
    assert connection_facts(data)["joint_sample"] == count
    assert common_sample_locator("data.connections", data) is None


def test_selected_cell_reaches_save_receipt_with_json_coordinates(tools):
    """A successful write must not come back as an invalid-parameters retry."""
    research = create(tools)
    columns = ["grambank:GB079", "dplace:SCCS787"]
    cell = ["GB079-0", "SCCS787-2"]
    metric = "row_proportion"
    calls = []

    class Reader:
        async def respond(self, **call):
            receipts = {r.get("tool"): r for r in tool_receipts(call["input"])}
            if calls:
                last = receipts[calls[-1]]
                assert last["status"] == "ok", last
            match len(calls):
                case 0:
                    name = "data.connections"
                    args = {"kind": "coverage", "measurement_ids": columns}
                case 1:
                    name = "exploration.sample"
                    source = last["data"]["value"]["summary"]["matched_sample"]
                    args = dict(
                        sample_ref=source["sample_ref"],
                        column_ids=columns,
                        cell=cell,
                        metric=metric,
                        view="table",
                    )
                case 2:
                    name = "research.record.save"
                    value = last["data"]["value"]
                    assert last["denominator_read"]["arguments"]["cell"] == cell
                    assert value["selected_cell"]["row_members"] == 17
                    args = dict(
                        record_type="finding",
                        basis="program_fact",
                        title="行内占比",
                        summary="在这 17 对中有 10 对。",
                        content="描述配对，不推断因果。",
                        scope_basis="frozen",
                        evidence_refs=[last["selected_ref"]],
                        targets=[
                            dict(
                                kind="common_sample",
                                id=value["sample_ref"],
                                sample_reading=value["sample_reading"],
                            )
                        ],
                    )
                case _:
                    [target] = last["data"]["value"]["targets"]
                    assert target["sample_reading"]["cell"] == cell
                    assert target["sample_reading"]["metric"] == metric
                    calls.append("done")
                    return response({"step": {"kind": "answer", "text": "已记录该格。"}}), {}
            scope = None if receipts else dict(
                mode="research", target="计算并记录所选格的比例", products=[], forbid=[],
            )
            if name.replace(".", "__") not in {t["name"] for t in call["tools"]}:
                return response({"step": {"kind": "tools", "names": [name]}}, scope=scope), {}
            calls.append(name)
            return response(
                {"step": {"kind": "tool", "name": name, "arguments": args}}, scope=scope,
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, Reader)
    try:
        task = start(runtime, research, "请把我选中的格子按行计算，保存为研究判断。")
        runtime._execute("alice", research["id"], task)
        final = runtime.store.get("alice", research["id"], task["id"])
        assert final["status"] == "succeeded", final.get("error")
        assert calls == ["data.connections", "exploration.sample", "research.record.save", "done"]
    finally:
        runtime.close()
