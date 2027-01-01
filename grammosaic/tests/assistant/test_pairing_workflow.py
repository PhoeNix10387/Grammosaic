"""A researcher asks in words; the assistant must be able to obtain the identities itself."""

import json

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.research.code_inputs import PairingScenarioInput, resolve_files
from grammosaic.research.pairing_authority import dispositions
from grammosaic.research.pairing_scenarios import PairingScenarioEvaluate
from grammosaic.storage.workspace import PairingScenarioRow
from tests.fixtures.assistant.native import current_frame, response, tool_receipts, user_text
from tests.fixtures.assistant.tools import create, start
from tests.fixtures.assistant.tools import tools as tools


def test_agent_audits_pairs_without_requesting_identifiers(tools, tmp_path):
    research = create(tools)
    seen = {}
    calls = []
    question = "两份资料里的语言和社会能直接对上吗？看看只保留精确对应时，会少掉哪些。"

    class Reader:
        first = True

        async def respond(self, **request):
            if user_text(request["input"]) == "沿用刚才的对照，看看影响了哪些已有分析。":
                frame = current_frame(request["input"])
                (latest,) = [
                    r for t in frame["previous_turns"] for r in t.get("pairing_scenarios", [])
                ]
                checked = {
                    r.get("data", {}).get("value", {}).get("view")
                    for r in tool_receipts(request["input"])
                    if r.get("status") == "ok"
                }
                for view in ("impacts",):
                    if view not in checked:
                        assert "exploration__pairing" in {t["name"] for t in request["tools"]}
                        return response(
                            {
                                "step": {
                                    "kind": "tool",
                                    "name": "exploration.pairing",
                                    "arguments": {
                                        "view": view,
                                        "scenario_ref": latest["scenario_ref"],
                                    },
                                }
                            }
                        ), {}
                return response({"step": {"kind": "answer", "text": "已检查已有分析。"}}), {}
            for record in tool_receipts(request["input"]):
                if record.get("status") == "ok" and "data" in record:
                    value = record["data"].get("value", {})
                    seen[(record.get("tool"), value.get("view"))] = value

            def call(name, args):
                scope = dict(
                    mode="trial", target=question, products=[], forbid=["external"],
                ) if self.first else None
                self.first = False
                if name.replace(".", "__") not in {t["name"] for t in request["tools"]}:
                    return response({"step": {"kind": "tools", "names": [name]}}, scope=scope), {}
                calls.append((name, args))
                return response(
                    {"step": {"kind": "tool", "name": name, "arguments": args}}, scope=scope
                ), {}

            coverage = seen.get(("data.connections", None))
            if not coverage:
                return call(
                    "data.connections",
                    {"kind": "coverage", "measurement_ids": ["grambank:GB079", "dplace:SCCS787"]},
                )
            ref = coverage["summary"]["matched_sample"]["sample_ref"]
            quality = seen.get(("exploration.pairing", "quality"))
            if not quality:
                return call(
                    "exploration.pairing", {"sample_ref": ref, "view": "quality", "limit": 1}
                )
            if ("exploration.pairing", "evidence") not in seen:
                group = next(
                    g
                    for g in quality["groups"]
                    if g["group"] != "exact_glottocode" and g["example"]["actual_correspondence"]
                )
                return call(
                    "exploration.pairing",
                    {
                        "sample_ref": ref,
                        "view": "evidence",
                        "society_key": group["example"]["society_key"],
                        "limit": 1,
                    },
                )
            scenario = seen.get(("exploration.pairing_compare", None))
            if not scenario:
                return call("exploration.pairing_compare", {"sample_ref": ref, "exact_only": True})
            if ("exploration.pairing", "groups") not in seen:
                return call(
                    "exploration.pairing",
                    {"scenario_ref": scenario["scenario_ref"], "view": "groups", "limit": 2},
                )
            assert sum(g["jointly_usable_societies"] for g in quality["groups"]) == 74
            assert all(
                g["example"]["common_usable"] is True
                for g in quality["groups"]
                if g["jointly_usable_societies"]
            )
            assert quality["matched_societies"] == 180 and quality["usable_societies"] == 74
            assert scenario["baseline"]["count"] == 74 and scenario["scenario"]["count"] == 62
            return response(
                {
                    "step": {
                        "kind": "answer",
                        "text": "两项测量都有记录的有 74 对。"
                        "如果只保留语言代码精确对应的，有 62 对。"
                        "少掉的 12 对依赖其他对应依据，"
                        "是否适合排除，取决于研究要代表哪一层语言。",
                    }
                }
            ), {}

        async def close(self):
            pass

    runtime = AssistantRuntime(tools.service, tools.config, Reader)
    try:
        task = start(runtime, research, question)
        runtime._execute("alice", research["id"], task)
        final = runtime.store.get("alice", research["id"], task["id"])
        assert final["status"] == "succeeded", (final.get("error"), calls, list(seen))
        assert len(calls) == 5
        sc = seen[("exploration.pairing_compare", None)]
        assert dispositions(tools.service, "alice", research["id"], sc) == []
        for quote in (question, "未发送过的专家决定"):
            with pytest.raises(ValidationError):
                PairingScenarioEvaluate.model_validate(
                    dict(
                        sample_ref=sc["sample_ref"],
                        exact_only=True,
                        decision_ref=quote,
                    )
                )
        second = start(runtime, research, "沿用刚才的对照，看看影响了哪些已有分析。")
        runtime._execute("alice", research["id"], second)
        assert runtime.store.get("alice", research["id"], second["id"])["status"] == "succeeded"
        assert sc["scenario_ref"].startswith("pairing.")
        with tools.service.database.session() as session:
            row = session.execute(
                select(PairingScenarioRow.ref, PairingScenarioRow.sample_ref).where(
                    PairingScenarioRow.research_id == research["id"]
                )
            ).one()
        target = tmp_path / "frozen-files"
        (mounted,) = resolve_files(
            tools.service,
            "alice",
            research["id"],
            [
                PairingScenarioInput(
                    kind="pairing_scenario", name="pairings.json", scenario_ref=row.ref
                )
            ],
            target,
        )
        payload = json.loads((target / mounted.name).read_bytes())
        assert payload["overview"]["sample_ref"] == row.sample_ref
        assert (
            sum(bool(r["scenario"] and r["scenario"]["member"]) for r in payload["members"]) == 62
        )
    finally:
        runtime.close()


def test_pairing_impacts_summarize_nested_changes_and_keep_exact_row():
    from grammosaic.assistant.workflows.bulk_feedback import bulk_feedback, bulk_parent

    changes = [{"society_key": f"society-{i}", "prior_use": "included"} for i in range(12)]
    mount = {"name": "paired", "pair_changes": changes}
    run = {"run_id": "run-one", "mounts": [mount]}
    result = {
        "tool": "exploration.pairing",
        "result_ref": "result-1",
        "data": {"value": {"offset": 0, "runs": [run]}},
    }
    compact = bulk_feedback(result)["data"]["value"]["runs"][0]["mounts"][0]["pair_changes"]
    assert compact["count"] == 12
    base = "/data/value/runs/0/mounts/0/pair_changes"
    assert compact["row_ref_template"] == f"result-1#{base}/INDEX"
    assert bulk_parent(result["tool"], result, base, changes, "result-1#" + base) == compact
    last = base + "/11"
    assert bulk_parent(result["tool"], result, last, changes[-1], "result-1#" + last) == changes[-1]
