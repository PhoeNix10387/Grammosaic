"""Metering is observational even when a completed step crosses the former threshold."""

# ruff: noqa: F401,F811
from grammosaic.assistant.tasks.usage import ResearchUsage
from tests.fixtures.assistant.actions import action_lab, start
from tests.fixtures.assistant.native import response
from tests.fixtures.workspace import clients


def test_large_missing_and_resumed_usage_do_not_suppress_delivery(action_lab):
    lab = action_lab
    replies = iter([
        {"codex_thread_usage": {
            "input_tokens": 11_000_000, "cached_input_tokens": 1_000_000, "output_tokens": 200,
        }},
        {"codex_usage_incomplete": True},
        {"codex_thread_usage": {
            "input_tokens": 11_000_600, "cached_input_tokens": 1_000_500, "output_tokens": 220,
        }},
        {"codex_thread_usage": {
            "input_tokens": 11_000_900, "cached_input_tokens": 1_000_700, "output_tokens": 230,
        }},
    ])
    sent = []

    class Client:
        metered = True

        async def close(self):
            pass

        async def respond(self, **kwargs):
            sent.append(kwargs["name"])
            return response({"step": {"kind": "answer", "text": f"第 {len(sent)} 次回答"}}), {
                "codex_thread_id": "a", "codex_resumed": len(sent) > 1, **next(replies),
            }

    lab.runtime.client_factory = Client
    rid = lab.research["id"]
    for i in range(1, 5):
        row = start(lab, f"第 {i} 个问题")
        lab.runtime._execute(lab.owner, rid, row)
        result = lab.runtime.store.get(lab.owner, rid, row["id"])
        assert result["status"] == "succeeded", result.get("error")
        assert result["result"]["text"] == f"第 {i} 次回答"
    assert len(sent) == 4
    report = ResearchUsage(lab.runtime.store.database)
    assert report.total(rid) == (10_001_120, True)
