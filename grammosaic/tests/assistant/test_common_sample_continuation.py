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
            read = next(
                (r for r in tool_receipts(messages) if r.get("tool") == name), None
            )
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
            return response({"step": step}), {}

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
    history += turn("text", 4, [])
    assert supplied(history) == both
    assert supplied(history, [{"kind": "literature", "work_id": "paper"}]) == []
    assert supplied(history, [{"kind": "common_sample", "sample_ref": "sample.exact"}]) == [both[1]]
    # Sending a sample for discussion establishes the referent even without a new read.
    history += turn("discuss", 7, [], common_samples=[subset])
    assert supplied(history) == [both[1]]
    assert supplied(history, parent="pair") == both
    history += turn("later", 10, [{**sample, "tables": [weighted]}])
    assert supplied(history)[0]["tables"] == [weighted]
    assert supplied(history, parent="pair") == both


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
