"""A selected subset or an older figure keeps its membership on the shared workbench."""

import json
from uuid import uuid4

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.store import StartTask
from grammosaic.research.common_samples import CommonSampleRead, read_sample
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.assistant.tools import create
from tests.fixtures.assistant.tools import tools as tools


def test_connection_reading_keeps_queried_scope_and_exact_original_selection():
    from grammosaic.app.evidence.references import resolve
    from grammosaic.assistant.workflows.object_facts import scientific_facts
    from grammosaic.research.data_connections import ConnectionQuery

    def observation(**query):
        args = ConnectionQuery.model_validate(query).model_dump(mode="json")
        return {"tool": "data.connections", "result_ref": "result:connections", "status": "ok",
                "input": args, "data": {"value": {"kind": args["kind"]}}}

    position = observation(kind="classification", glottocode="sini1245", classification_view="position")
    topology = observation(kind="classification", glottocode="sini1245", classification_view="topology")
    assert scientific_facts(position) != scientific_facts(topology)
    language = observation(kind="objects", source="wals", glottolog_iso639_3="eng")
    assert scientific_facts(language)["connection_reading"]["glottolog_iso639_3"] == "eng"
    refs = [f"tip-{i}" for i in range(150)]
    tree = observation(kind="phylogeny", reference_ids=refs)
    selection = scientific_facts(tree)["connection_reading"]["reference_ids"]
    assert selection["item_count"] == len(refs)
    assert resolve({tree["result_ref"]: tree}, selection["detail_ref"]) == refs


def test_cross_domain_detour_keeps_selected_scope_and_its_source_coverage(tools):
    study = create(tools)
    study_id = study["id"]
    measurements = ["wals:81A", "dplace:EA012"]
    calls = []

    class Researcher:
        async def respond(self, **request):
            inputs = request["input"]
            frame = current_frame(inputs)
            previous = [
                json.loads(m["output"]) for m in inputs if m.get("type") == "function_call_output"
            ]
            question = next(m["content"] for m in inputs if m.get("role") == "user")

            def ask(tool, arguments):
                assert tool.replace(".", "__") in {t["name"] for t in request["tools"]}
                calls.append((question, tool))
                return response(
                    {"step": {"kind": "tool", "name": tool, "arguments": arguments}}
                ), {}

            if question == "查一下这两项测量能配到多少。":
                if not previous:
                    return response({"step": {"kind": "tools", "names": ["data.connections"]}}), {}
                if not any(r.get("tool") == "data.connections" for r in previous):
                    return ask(
                        "data.connections", {"kind": "coverage", "measurement_ids": measurements}
                    )
                assert previous[-1]["status"] == "ok"
            elif question == "沿用这些配对，查看精确匹配。":
                [s] = [
                    s for turn in frame["previous_turns"] for s in turn.get("common_samples", [])
                ]
                assert s["column_ids"] == measurements and s["unit"] == "language_society_pair"
                assert s["source_coverage"][1]["unit"] == "original_society_record"
                if not previous:
                    return ask(
                        "exploration.sample",
                        {
                            "sample_ref": s["sample_ref"],
                            "exact_only": True,
                            "view": "members",
                            "limit": 1,
                        },
                    )
                assert (
                    previous[-1]["data"]["value"]["members"][0]["qualification"]
                    == "exact_glottocode"
                )
            elif question == "这项术语怎么理解？":
                pass
            elif question == "回到刚才专门核查的那一组。":
                known = [s for t in frame["previous_turns"] for s in t.get("common_samples", [])]
                (exact,) = [s for s in known if s.get("match_filter") == "exact_glottocode"]
                assert exact["count"] == self.n_exact
                assert "exploration__sample" in {t["name"] for t in request["tools"]}
            else:
                (attachment,) = frame["requested_reads"]
                s = attachment["data"]["value"]
                assert s["count"] == self.n_all and s.get("match_filter") is None
                historical = [
                    p for t in frame["previous_turns"] for p in t.get("common_samples", [])
                ]
                assert len(historical) == 1 and historical[0]["sample_ref"] == s["sample_ref"]
                assert "source_coverage" in historical[0] and "column_names" not in historical[0]
                assert not any("members" in c for c in s.get("columns", {}).values())
            return response({"step": {"kind": "answer", "text": "已按当前选中的范围核对。"}}), {}

        async def close(self):
            pass

    researcher = Researcher()
    runtime = AssistantRuntime(tools.service, tools.config, lambda: researcher)

    def turn(question, references=()):
        task = runtime.store.command(
            "alice",
            study_id,
            "start",
            StartTask(
                operation_id=uuid4().hex,
                expected_version=study["version"],
                question=question,
                references=list(references),
            ),
        )
        runtime._execute("alice", study_id, task)
        final = runtime.store.get("alice", study_id, task["id"])
        assert final["status"] == "succeeded", final.get("error")
        return task

    try:
        from sqlalchemy import select

        from grammosaic.app.storage import CommonSampleRow

        turn("查一下这两项测量能配到多少。")
        with tools.service.database.session() as session:
            (ref,) = session.scalars(
                select(CommonSampleRow.ref).where(CommonSampleRow.research_id == study_id)
            ).all()

        def members(exact):
            return read_sample(
                tools.service,
                "alice",
                study_id,
                CommonSampleRead(sample_ref=ref, exact_only=exact, view="members", limit=1000),
            )["members"]

        all_rows, exact_rows = members(False), members(True)
        assert exact_rows == [r for r in all_rows if r["qualification"] == "exact_glottocode"]
        researcher.n_all, researcher.n_exact = len(all_rows), len(exact_rows)
        assert 0 < researcher.n_exact < researcher.n_all < 1000
        turn("沿用这些配对，查看精确匹配。")
        turn("这项术语怎么理解？")
        turn("回到刚才专门核查的那一组。")
        turn("看这份原先的配对。", [{"kind": "common_sample", "sample_ref": ref}])
        assert [tool for _, tool in calls] == ["data.connections", "exploration.sample"]
    finally:
        runtime.close()
