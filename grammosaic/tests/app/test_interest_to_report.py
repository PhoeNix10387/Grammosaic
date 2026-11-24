"""Ordinary interest-to-report research through native tools and synthetic workers."""

# ruff: noqa: F401,F811
import asyncio
import json
from types import SimpleNamespace

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.research import delegations
from tests.fixtures.assistant.actions import artifact, step
from tests.fixtures.assistant.native import current_frame
from tests.fixtures.assistant.native import response as native_response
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
    reviewed = []
    closure_reviewers = []
    report_reviewers = []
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

    async def complete_reviews(frame):
        # Execute actual queued child tasks with native synthetic provider responses.
        for child in list(submitted):
            if not child.get("worker", {}).get("review") or child["id"] in reviewed:
                continue
            stages = []
            main_before = [row["id"] for row in submitted if not row.get("worker")]
            is_closure = any(
                key.startswith("closure:") for key in child["worker"]["review"]["nodes"]
            )

            from grammosaic.assistant.tools.worker_scope import review_report_ids

            report_ids = list(review_report_ids(child["worker"]))

            class Reviewer:
                client = None
                discovered_report_tools = False
                unread_reports = list(report_ids)

                async def respond(self, stages=stages, is_closure=is_closure, **args):
                    scope = current_frame(args["input"])
                    stages.append(scope["review_stage"])
                    assert ("coordinator_reasoning" in scope) == (
                        scope["review_stage"] == "informed"
                    )
                    if self.unread_reports and scope["review_stage"] == "informed":
                        if not self.discovered_report_tools:
                            self.discovered_report_tools = True
                            return native_response(
                                {"step": {"kind": "tools", "names": ["workspace.report.read"]}}
                            ), {"source": "synthetic_independent_review"}
                        return native_response(
                            step(
                                "workspace.report.read",
                                report_id=self.unread_reports.pop(0),
                                reading="body",
                            )
                        ), {"source": "synthetic_independent_review"}
                    return native_response(
                        {
                            "step": {
                                "kind": "finish",
                                "disposition": "answer",
                                "report": {
                                    "worker_output": {
                                        "summary": (
                                            "Only the original sample and measurement are "
                                            "supported."
                                        ),
                                        "actual_read_scope": [
                                            "Host-projected facts, then coordinator reasoning"
                                        ],
                                        "findings": ["The numerical backend is synthetic."],
                                        "contrary_evidence": [],
                                        "limitations": ["No empirical validation"],
                                        "evidence_refs": [],
                                        "requests": [],
                                        "review_concerns": [
                                            {
                                                "question": (
                                                    "Can the report imply empirical or causal "
                                                    "support?"
                                                ),
                                                "basis": (
                                                    "Only synthetic numerical evidence and no "
                                                    "original measurement validation are available."
                                                ),
                                                "possible_answer_change": (
                                                    "Limit the answer to the synthetic sample."
                                                ),
                                                "minimal_remedy": (
                                                    "Retain measurement uncertainty and a concrete "
                                                    "reopening condition."
                                                ),
                                            }
                                        ]
                                        if is_closure
                                        else [],
                                    }
                                },
                            }
                        }
                    ), {"source": "synthetic_independent_review"}

                async def close(self):
                    pass

            original = f.runtime.client_factory
            f.runtime.client_factory = Reviewer
            try:
                await asyncio.to_thread(f.runtime._execute, f.owner, f.research["id"], child)
            finally:
                f.runtime.client_factory = original
            saved = f.runtime.store.get(f.owner, f.research["id"], child["id"])
            assert saved["status"] == "succeeded", saved.get("error")
            assert stages[0] == "independent" and stages[-1] == "informed"
            assert set(stages) == {"independent", "informed"}
            if report_ids:
                report_reviewers.append(child["id"])
            main_after = [row["id"] for row in submitted if not row.get("worker")]
            if report_ids:
                assert main_after[:-1] == main_before
            else:
                assert main_after == main_before
            reviewed.append(child["id"])
            if any(key.startswith("closure:") for key in child["worker"]["review"]["nodes"]):
                closure_reviewers.append(child["id"])

    def drive(row, decisions):
        try:
            result, frames, requests = run_observed(
                f, row, decisions, automatic=False, before_response=complete_reviews
            )
        except AssertionError as error:
            events = [
                event
                for event in f.runtime.store.events(f.owner, f.research["id"], row["id"])
                if event["kind"] in {"error", "decision", "tool_completed"}
            ]
            states = [
                f.runtime.store.get(f.owner, f.research["id"], t["id"])
                for t in submitted
                if t.get("worker")
            ]
            raise AssertionError(
                json.dumps(
                    {
                        "reviews": [
                            {
                                "id": r["id"],
                                "status": r["status"],
                                "nodes": list(r["worker"]["review"]["nodes"]),
                                "resolution": r.get("review_resolution"),
                                "output": r.get("result"),
                            }
                            for r in states
                        ]
                    }
                )
            ) from error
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
    reviews_before_correction = len(reviewed)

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
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "continue",
                    "report": {"text": "The bounded closure is ready for review."},
                }
            },
            lambda: step("research.worker.read", worker_id=closure_reviewers[-1]),
            lambda: step(
                "research.review.resolve",
                worker_id=closure_reviewers[-1],
                responses=[
                    {
                        "concern_index": 0,
                        "disposition": "checked",
                        "reason": (
                            "Closure explicitly retains measurement and "
                            "causal uncertainty and names new evidence as the"
                            " reopening condition."
                        ),
                    }
                ],
                record_ids=[artifact(f, final, "research.record.save")["data"]["value"]["id"]],
                summary=(
                    "Retain the bounded answer and reopening "
                    "condition; no reviewer vote certifies the "
                    "synthetic evidence."
                ),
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
        ],
    )
    assert current()["status"] == "waiting"
    assert f.a.get(f.root + "/reports").json() == []
    asyncio.run(complete_reviews({}))
    delivery = next(row for row in reversed(submitted) if not row.get("worker"))
    assert delivery["parent_id"] == final["id"]
    draft_id = artifact(f, final, "workspace.report.generate")["data"]["value"]["id"]
    drive(
        delivery,
        [
            lambda: step("workspace.report.read", report_id=draft_id, reading="body"),
            lambda: step("research.worker.read", worker_id=report_reviewers[-1]),
            lambda: step(
                "workspace.report.generate",
                complete=True,
                report_id=draft_id,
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
    receipt = artifact(f, delivery, "workspace.report.generate")["data"]["value"]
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
    assert len(reviewed) > reviews_before_correction
    assert len(closure_reviewers) == 1
    closure_worker = f.runtime.store.get(f.owner, f.research["id"], closure_reviewers[0])
    assert closure_worker["result"]["worker_output"]["review_concerns"]
    assert closure_worker["review_resolution"]["responses"][0]["disposition"] == "checked"
    assert closure_worker["review_resolution"]["record_ids"] == [
        report["materials"]["closure_record_id"]
    ]
    assert correction.json()["requirements"][0]["origin"]["actor"] == "user"
    assert all(
        f.runtime.store.get(f.owner, f.research["id"], row["id"])["status"] == "succeeded"
        for row in submitted
        if row.get("worker")
    )
    assert [item["id"] for item in f.a.get(f.root + "/reports").json()] == [receipt["id"]]
    f.runtime.close()
