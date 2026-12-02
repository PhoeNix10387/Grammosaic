"""Object references and on-demand procedural knowledge, without model decisions or scientific computation."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.assistant.workflows.runner import ResearchAgent
from tests.fixtures.assistant.actions import action_lab, start
from tests.fixtures.assistant.relationships import owned
from tests.fixtures.modeling.additive_saved import saved
from tests.fixtures.workspace import clients


@pytest.mark.parametrize(
    "kinds,expected",
    [
        (["input"], {("materials", "data")}),
        (["code", "research_path", "code"], {("workbench", "entry")}),
        (["result", "result"], {("analysis", "binary-results")}),
        (["activity"], {("workbench", "entry")}),
        ([], set()),
    ],
)
def test_object_kind_keeps_referent_and_makes_reader_guidance_available_on_demand(
    action_lab, monkeypatch, kinds, expected
):
    lab = action_lab
    row = start(lab, "Explain only the selected saved object; do not run anything.", references=[])
    captured = {}

    def discussion(_tools, ctx):
        # Frozen reference validity/ownership is covered by discussion contract
        # tests. This exercises routing after that boundary, independent of data
        # payload size and without preparing a new numerical input.
        ctx.references = [
            {"kind": "result", "request": {"result_handle": "saved-result"}} if kind == "result" else {"kind": kind}
            for kind in kinds
        ]
        return []

    async def inspect(agent, _client, frame, **_kwargs):
        captured["skills"] = [(item["id"], item["part"]) for item in agent.active_skills]
        captured["referents"] = [ref["kind"] for ref in agent.ctx.references]
        captured["available"] = {(entry["id"], part) for entry in agent.skills.catalogue()
                                 for part in entry["parts"]}
        captured["frame"] = frame
        return {"text": "Assembly inspected"}

    class Client:
        client = None

        async def close(self):
            pass

    monkeypatch.setattr("grammosaic.assistant.tasks.runtime.read_discussion", discussion)
    monkeypatch.setattr(ResearchAgent, "run", inspect)
    lab.runtime.client_factory = Client
    lab.runtime._execute(lab.owner, lab.research["id"], row)
    result = lab.runtime.store.get(lab.owner, lab.research["id"], row["id"])
    assert result["status"] == "succeeded", result.get("error")
    assert captured["skills"] == []
    assert captured["referents"] == kinds
    assert expected <= captured["available"]
    assert "autoresearch" not in captured["frame"]
    assert not lab.submitted
