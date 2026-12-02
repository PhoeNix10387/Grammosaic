"""Ordinary interest-to-report research through native tools and one scripted assistant."""

# ruff: noqa: F401,F811
from types import SimpleNamespace

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research import delegations
from tests.fixtures.assistant.actions import artifact, step
from tests.fixtures.autoresearch import run_observed
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, op


def test_interest_discovers_explores_runs_and_delivers_one_ordinary_research(journey, monkeypatch):
    f = journey
    f.runtime = f.a.app.state.assistant
    submitted = []
    monkeypatch.setattr(f.runtime, "submit", lambda *args: submitted.append(args[-1]))
    pointer = f.config.data_root / "databases/search/current.json"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text('{"manifest_sha256": "synthetic-search"}')
    cards = [f.variables.card(key) for key in ("grambank:Y1", "dplace:X1")]
    monkeypatch.setattr(
        ResearchTools,
        "retrieval_service",
        lambda self: SimpleNamespace(
            lexical=lambda *args: cards,
            semantic=lambda *args, keywords=None, rerank_query=None: [
                {"card": card, "score": 1.0} for card in cards
            ],
            check=lambda: None,
        ),
    )
    interest = (
        "Find language and society measurements, investigate their relationship and save a report."
    )
    response = f.a.post(f.root + "/delegations", json=op(request=interest))
    assert response.status_code == 200, response.text
    state = response.json()
    assert state["materials"] == [] and state["plans"] == []
    identity = state["delegations"][0]["id"]

    def current():
        return next(
            d
            for d in f.service.research.get(f.owner, f.research["id"])["delegations"]
            if d["id"] == identity
        )

    def plan():
        return f.service.research.plans(f.owner, f.research["id"])[0]

    def materials():
        return f.service.research.get(f.owner, f.research["id"])["materials"]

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
        assert current()["deliverable"] == "research"
        return frames

    initial = submitted[0]
    assert current()["plan"] is None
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
            lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-design"}},
            lambda: step("analysis.binary_defaults"),
            lambda: step(
                "workspace.plan.save",
                title="Discovered relationship",
                question=interest,
                variables=[material["id"] for material in materials()],
                definition={
                    "y_id": "grambank:Y1",
                    "y_codes": [{"code_id": "Y1-0", "value": 0}, {"code_id": "Y1-1", "value": 1}],
                    "parameters": artifact(f, initial, "analysis.binary_defaults")["data"]["value"][
                        "parameters"
                    ],
                    "terms": [
                        {
                            "variable_id": "dplace:X1",
                            "kind": "continuous",
                            "representation_reason": "Synthetic continuous measurement",
                            "unit": "units",
                            "scale": {"kind": "language_weighted_sd"},
                        }
                    ],
                },
                outputs={"ess": False, "prior_predictive": False, "posterior_predictive": False},
            ),
            lambda: step(
                "workspace.plan.prepare", plan_id=plan()["id"], expected_version=plan()["version"]
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_background",
                    "report": {"text": "The discovered materials are being prepared."},
                }
            },
        ],
    )
    assert artifact(f, initial, "exploration.read")["status"] == "ok"
    assert current()["status"] == "waiting"
    preparation_id = plan()["preparation_job_id"]
    f.service.research.preparations._execute(preparation_id, 1, f.assets)
    after_preparation = next(row for row in reversed(submitted) if not row.get("worker"))
    assert after_preparation["delegation_id"] == identity
    drive(
        after_preparation,
        [
            lambda: step(
                "workspace.plan.start", plan_id=plan()["id"], expected_version=plan()["version"]
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_background",
                    "report": {"text": "The analysis is running."},
                }
            },
        ],
    )
    prepared = f.a.get(f.root + "/preparations/" + preparation_id).json()
    assert not prepared["analysis_error"], prepared
    input_id = prepared["analysis_input_job_id"]
    f.service.work(input_id, 1)
    input_job = f.a.get(f.root + "/relationships/jobs/" + input_id).json()
    assert input_job["status"] == "ready", input_job
    f.service.work(input_job["run_job_id"], 1)
    run = f.a.get(f.root + "/relationships/jobs/" + input_job["run_job_id"]).json()
    assert run["status"] == "succeeded", run
    final = next(row for row in reversed(submitted) if not row.get("worker"))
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
            "evidence_refs": [artifact(f, final, "analysis.result")["result_ref"]],
            "qualification": "Synthetic execution; no scientific conclusion.",
        }

    drive(
        final,
        [
            lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-results"}},
            lambda: step(
                "analysis.result",
                result_id=run["result_handle"],
            ),
            lambda: step("analysis.input", input_job_id=input_id),
            lambda: step(
                "research.record.save",
                record_type="reason",
                title="Bounded scientific closure",
                summary=(
                    "A limited association can be reported; causal "
                    "interpretation remains unavailable."
                ),
                content=(
                    "The saved input and result were checked. "
                    "Repeating the same synthetic fit would not "
                    "resolve measurement validity."
                ),
                basis="inference",
                evidence_refs=[artifact(f, final, "analysis.result")["result_ref"]],
                reconsider_when=(
                    "New original measurement evidence or expert guidance changes interpretation."
                ),
                closure_review={
                    "outcome": "evidence_limited",
                    "answer": "Only a synthetic association in the observed sample is available.",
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
                    "process": [
                        claim("Discovered and explored the original materials before fitting.")
                    ],
                    "findings": [
                        {
                            "title": "Saved relationship",
                            "claim": claim("The saved relationship is shown below."),
                            "figures": [
                                {
                                    "result_handle": run["result_handle"],
                                    "variable_id": "dplace:X1",
                                    "kind": "relationship",
                                }
                            ],
                        }
                    ],
                    "limitations": [
                        claim("The numerical backend and model decisions were synthetic.")
                    ],
                    "answer": {
                        **claim(
                            "The bounded question has a saved result; "
                            "further jobs are not justified."
                        ),
                        "basis": "researcher_decision",
                    },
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
    receipt = artifact(f, final, "workspace.report.generate")["data"]["value"]
    preview = f.a.get(f.root + "/reports/" + receipt["id"]).json()
    assert "materials" not in preview
    from grammosaic.app.reports import read_report

    report = read_report(f.service.research, f.owner, f.research["id"], receipt["id"]).model_dump(
        mode="json"
    )
    assert preview == {key: value for key, value in report.items() if key != "materials"}
    assert len(f.a.get(f.root).json()["delegations"]) == 1
    assert report["materials"]["delegations"][0]["id"] == identity
    assert report["materials"]["delegations"][0]["request"] == interest
    assert {p["id"] for p in report["materials"]["plans"]} == {plan()["id"]}
    assert run["content_result_id"] in {
        r["content_result_id"] for r in report["materials"]["results"]
    }
    original_binding = artifact(f, final, "analysis.result")["data"]["binding"]
    assert original_binding["analysis_input_id"] == run["input_id"]
    assert "<svg" in report["html"] and "Saved relationship" in report["html"]

    assert (
        report["materials"]["closure_record_id"]
        == artifact(f, final, "research.record.save")["data"]["value"]["id"]
    )
    assert "Measurement validity and causality remain unknown." in report["html"]
    assert report["materials"]["narrative"]["findings"][0]["claim"]["evidence_refs"]
    assert "Discovered and explored the original materials before fitting." in report["html"]
    delegations.feedback(f.service.research, "run", run["id"], run["generation"])
    assert correction.json()["requirements"][0]["origin"]["actor"] == "user"
    assert all(not row.get("worker") for row in submitted)
    assert [item["id"] for item in f.a.get(f.root + "/reports").json()] == [receipt["id"]]
    f.runtime.close()
