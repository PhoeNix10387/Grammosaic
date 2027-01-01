"""Ordinary interest-to-report research through native tools and one scripted assistant."""

# ruff: noqa: F401,F811
from threading import Event
from types import SimpleNamespace

from grammosaic.assistant.tools.dispatcher import ResearchTools
from tests.fixtures.assistant.actions import artifact, step
from tests.fixtures.autoresearch import run_observed
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.research_journey import journey
from tests.fixtures.workspace import ManualExecutor, op


def test_interest_discovers_explores_runs_and_delivers_one_ordinary_research(journey, monkeypatch):
    f = journey
    f.runtime = f.a.app.state.assistant
    submitted = []
    notified = Event()

    def submit(owner, study, task):
        submitted.append(task)
        if len(submitted) > 1:
            notified.set()

    monkeypatch.setattr(f.runtime, "submit", submit)
    assert "variables" not in f.runtime.store.resources()
    cards = [f.variables.card(key) for key in ("grambank:Y1", "dplace:X1")]
    monkeypatch.setattr(
        ResearchTools,
        "retrieval_service",
        lambda self: SimpleNamespace(
            lexical=lambda *args: [{"card": card, "score": 1.0} for card in cards],
            semantic=lambda *args, keywords=None, rerank_query=None: [
                {"card": card, "score": 1.0} for card in cards
            ],
            check=lambda: None,
        ),
    )
    interest = (
        "Find language and society measurements, investigate their relationship and save a report."
    )
    response = f.a.post(
        f.root + "/delegations", json=op(request=interest, requested_outputs=["report"]),
    )
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["materials"] == []
    identity = state["delegations"][0]["id"]

    def current():
        return next(
            d
            for d in f.service.get(f.owner, f.research["id"])["delegations"]
            if d["id"] == identity
        )

    f.service.numerical_executor = queue = ManualExecutor()

    def materials():
        return f.service.get(f.owner, f.research["id"])["materials"]

    def drive(row, decisions):
        result, frames, _ = run_observed(f, row, decisions, automatic=False)
        assert result["status"] == "succeeded", result
        events = f.runtime.store.events(f.owner, f.research["id"], row["id"])
        assert not [
            event
            for event in events
            if event["kind"] == "tool_completed" and event["data"].get("status") == "error"
        ]
        assert current()["request"] == interest
        assert current()["id"] == identity
        return frames

    initial = submitted[0]
    assert current()["status"] != "completed"
    drive(
        initial,
        [
            lambda: {
                "step": {
                    "kind": "search",
                    "question": "language and society measurements",
                    "queries": [
                        {
                            "concept": "relationship",
                            "natural_language": "language society",
                            "keywords": "language society",
                        }
                    ],
                }
            },
            lambda: step("variables.read", ids=["grambank:Y1", "dplace:X1"]),
            lambda: step(
                "publish_candidates",
                batch="discovery-1",
                text="Original synthetic candidates",
                groups=[
                    {
                        "group": 1,
                        "candidates": [
                            {"candidate": 1, "correspondence": "direct"},
                            {"candidate": 2, "correspondence": "direct"},
                        ],
                    }
                ],
            ),
            lambda: step(
                "workspace.bag.add",
                variables=[
                    item["measurement"]
                    for item in artifact(f, initial, "variables.read")["data"]["items"]
                ],
            ),
            lambda: {"step": {"kind": "skill", "name": "materials", "part": "entry"}},
            lambda: step("exploration.read", query={"variables": [m["id"] for m in materials()]}),
            lambda: step(
                "exploration.form",
                uses=[{"label": "Paired records", "material_ids": [m["id"] for m in materials()]}],
                mode="freeze",
            ),
            lambda: step(
                "code.execute",
                language="python",
                background=True,
                title="Paired coverage",
                files=[artifact(f, initial, "exploration.form")["data"]["value"]["joint"]["mount"]],
                code=(
                    "import json\nfrom pathlib import Path\n"
                    "files = json.loads(Path('files.json').read_text())\n"
                    "sample = json.loads(Path(files[0]['path']).read_text())\n"
                    "n = len(sample['members'])\n"
                    "Path('outputs/pairs.csv').write_text('scope,pairs\\nobserved,'+str(n)+'\\n')\n"
                ),
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_background",
                    "report": {"text": "Computing the size of the paired sample."},
                }
            },
        ],
    )
    assert len(submitted) == 1 and len(queue.jobs) == 1
    run = queue.run()
    assert run.status == "succeeded", run
    assert notified.wait(5) and len(submitted) == 2
    final = submitted[-1]
    correction = f.a.post(
        f.root + "/requirements",
        json=op(
            text=(
                "Expert correction: interpret association in the "
                "observed sample only; no causality."
            )
        ),
    )
    assert correction.status_code == 200, correction.text
    assert final["delegation_id"] == identity

    def draft_id():
        return artifact(f, final, "workspace.report.generate")["data"]["value"]["report_id"]

    def claim(text):
        return {
            "text": text,
            "basis": "inference",
            "evidence_refs": [
                artifact(f, final, "code.artifact")["result_ref"] + "#/data/value/content"
            ],
            "qualification": "Synthetic execution; no scientific conclusion.",
        }

    drive(
        final,
        [
            lambda: step("code.artifact", run_id=run.id, name="pairs.csv"),
            lambda: step(
                "research.record.save",
                record_type="reason",
                title="Bounded scientific closure",
                summary=(
                    "A pair count can be reported; causal interpretation remains unavailable."
                ),
                content=(
                    "The saved input and result were checked. "
                    "Repeating the same synthetic count would not "
                    "resolve measurement validity."
                ),
                basis="inference",
                evidence_refs=[
                    artifact(f, final, "code.artifact")["result_ref"] + "#/data/value/content"
                ],
                reconsider_when=(
                    "New original measurement evidence or expert guidance changes interpretation."
                ),
                closure_review={
                    "outcome": "evidence_limited",
                    "answer": "Only a synthetic pair count in the observed sample is available.",
                    "stop_reason": (
                        "Additional identical fits cannot resolve the "
                        "unavailable measurement evidence."
                    ),
                    "remaining_uncertainties": [
                        "Measurement validity and causality remain unknown."
                    ],
                },
            ),
            lambda: step(
                "workspace.report.generate",
                complete=False,
                closure_record_id=artifact(f, final, "research.record.save")["data"]["value"]["id"],
                report={
                    "title": "Discovered relationship report",
                    "blocks": [
                        {
                            "kind": "paragraph",
                            "claims": [
                                {
                                    **claim(
                                        "The bounded question has a saved result; "
                                        "further jobs are not justified."
                                    ),
                                    "basis": "researcher_decision",
                                }
                            ],
                        },
                        {
                            "kind": "paragraph",
                            "claims": [
                                claim(
                                    "Discovered and explored the original materials "
                                    "before counting."
                                )
                            ],
                        },
                        {"kind": "heading", "title": "Saved relationship"},
                        {
                            "kind": "paragraph",
                            "claims": [claim("The saved relationship is shown below.")],
                        },
                        {"kind": "artifact", "run_id": run.id, "name": "pairs.csv"},
                        {"kind": "paragraph", "claims": [claim("The study data are synthetic.")]},
                    ],
                },
            ),
            lambda: step("workspace.report.read", report_id=draft_id(), reading="body"),
            lambda: step(
                "workspace.report.generate",
                complete=True,
                report_id=draft_id(),
                closure_record_id=artifact(f, final, "research.record.save")["data"]["value"]["id"],
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "deliver",
                    "report": {"text": "The research report has been published."},
                }
            },
        ],
    )
    assert current()["status"] == "completed"
    receipt = next(
        a["data"]["value"]
        for a in f.runtime.store.artifacts(f.owner, f.research["id"], final["id"]).values()
        if a["tool"] == "workspace.report.generate" and a["data"]["value"]["complete"]
    )
    preview = f.a.get(f.root + "/reports/" + receipt["id"]).json()
    assert "materials" not in preview
    from grammosaic.app.reports import read_report

    report = read_report(f.service, f.owner, f.research["id"], receipt["id"]).model_dump(
        mode="json"
    )
    assert preview == {key: value for key, value in report.items() if key != "materials"}
    assert len(f.a.get(f.root).json()["delegations"]) == 1
    assert report["materials"]["delegations"][0]["id"] == identity
    assert report["materials"]["delegations"][0]["request"] == interest
    count = artifact(f, initial, "exploration.form")["data"]["value"]["joint"]["members"]
    assert count > 0
    assert f"observed,{count}" in artifact(f, final, "code.artifact")["data"]["value"]["content"]
    assert "observed" in report["html"] and "Saved relationship" in report["html"]
    assert report["materials"]["narrative"]["blocks"][4]["run_id"] == run.id
    assert (
        report["materials"]["closure_record_id"]
        == artifact(f, final, "research.record.save")["data"]["value"]["id"]
    )
    assert "Measurement validity and causality remain unknown." in report["html"]
    assert report["materials"]["narrative"]["blocks"][3]["claims"][0]["evidence_refs"]
    assert "Discovered and explored the original materials before counting." in report["html"]
    assert correction.json()["requirements"][0]["origin"]["actor"] == "user"
    assert submitted == [initial, final]
    assert [item["id"] for item in f.a.get(f.root + "/reports").json()] == [receipt["id"]]
    f.runtime.close()
