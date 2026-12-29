"""Object references and on-demand procedural knowledge, without model decisions or scientific computation."""

# ruff: noqa: F401,F811
import pytest

from grammosaic.assistant.workflows.runner import ResearchAgent
from tests.fixtures.assistant.actions import action_lab, start
from tests.fixtures.workspace import clients


def test_method_sources_travel_with_only_the_loaded_skill_part():
    from grammosaic.assistant.skills.registry import SkillRegistry
    from grammosaic.assistant.tasks.session import SessionPrompt
    from tests.fixtures.assistant.native import current_frame

    registry = SkillRegistry()
    question = {"current_request": {"source": "actual_user_message", "text": "Compare samples."}}
    skill = registry.load("materials", "sample-sensitivity")
    urls = {item["url"] for item in skill["method_references"]}
    assert "https://doi.org/10.1515/lingty-2016-0006" in urls
    prediction = registry.load("materials", "prediction-checks")
    prediction_urls = {item["url"] for item in prediction["method_references"]}
    assert "https://doi.org/10.1111/ecog.02881" in prediction_urls - urls
    assert "https://doi.org/10.1515/lingty-2016-0006" not in prediction_urls
    assert "run_worker" not in prediction["content"]
    assert "run_worker" in registry.load("materials", "assessment-code")["content"]
    assert "https://doi.org/10.1002/9780470316696" not in urls
    assert all(r["citation"] and r["supports"] for r in skill["method_references"])
    prompt = SessionPrompt(question, [], registry)
    opening = prompt.messages("Guidance", [], [])
    assert not any(url in str(opening) for url in urls | prediction_urls)
    projection = current_frame(SessionPrompt(question, [], registry).messages("Guidance", [skill], []))
    assert projection["active_skills"][0]["method_references"] == skill["method_references"]



@pytest.mark.parametrize(
    "kinds,expected",
    [
        (["common_sample"], {("materials", "data")}),
        (["code", "research_path", "code"], {("workbench", "entry")}),
        (["code", "code"], {("analysis", "interpretation")}),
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
            {"kind": kind}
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
