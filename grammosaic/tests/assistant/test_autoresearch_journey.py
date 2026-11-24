"""Real application/native-loop transitions with synthetic sources and numerical workers."""

# ruff: noqa: F401,F811
import pytest


from grammosaic.research import delegations
from tests.fixtures.assistant.actions import artifact, step
from tests.fixtures.assistant.frozen_reviews import finish
from tests.fixtures.autoresearch import run_observed
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import native_journey as journey
from tests.fixtures.workspace import clients, op

pytestmark = pytest.mark.usefixtures("archived_multi_agent")


def run_script(f, row, decisions):
    try:
        result, frames, requests = run_observed(f, row, decisions, automatic=True)
        f.strategy_requests = requests
        f.strategy_frames = getattr(f, "strategy_frames", []) + frames
        return result
    except AssertionError as error:
        task = f.runtime.store.get(f.owner, f.research["id"], row["id"])
        events = [
            event
            for event in f.runtime.store.events(f.owner, f.research["id"], row["id"])
            if event["kind"] in {"decision", "error", "tool_completed"}
        ]
        raise AssertionError(
            {"task_error": task.get("error"), "events": events, "remaining": len(decisions)}
        ) from error


@pytest.mark.parametrize("repair_method,compare", [(False, False), (True, True)])
def test_selected_materials_prepare_fit_and_report_share_one_delegation(
    journey, monkeypatch, repair_method, compare
):
    f = journey
    f.runtime = f.a.app.state.assistant
    submitted = []
    reviews = []

    def submit(owner, research_id, task):
        review = (task.get("worker") or {}).get("review")
        if review:
            reviews.append(task)
            from grammosaic.assistant.tools.worker_scope import review_report_ids
            from tests.fixtures.assistant.actions import call

            for report_id in review_report_ids(task["worker"]):
                body = call(f, task, "workspace.report.read", report_id=report_id, reading="body")
                assert body.status == "ok", body.error
                assert body.data["value"]["body"]
            finish(f.runtime, task)
        else:
            submitted.append(task)

    monkeypatch.setattr(f.runtime, "submit", submit)

    def read_review(index):
        return step("research.worker.read", worker_id=reviews[index]["id"])

    response = f.a.post(
        f.root + "/bag",
        json={
            "variables": [
                {"id": key, "sha256": f.variables.cards[key]["sha256"]}
                for key in ("grambank:Y1", "dplace:X1")
            ]
        },
    )
    assert response.status_code == 200, response.text
    materials = [m for m in response.json()["materials"] if m["id"] in response.json()["bag"]]
    response = f.a.post(
        f.root + "/delegations",
        json=op(
            targets=[{"kind": "material", "id": m["id"]} for m in materials],
            request="Explain the relationship in these selected materials and save its report.",
        ),
    )
    assert response.status_code == 200, response.text
    work = response.json()["delegations"][-1]
    identity = work["id"]
    assert work["plan"] is None

    primary_plan_id = None

    def plan():
        if primary_plan_id is None:
            return current()["plan"]
        return f.service.research.plan(f.owner, f.research["id"], primary_plan_id)

    def current():
        return next(
            d
            for d in f.service.research.get(f.owner, f.research["id"])["delegations"]
            if d["id"] == identity
        )

    initial = submitted[0]
    result = run_script(
        f,
        initial,
        [
            lambda: step("variables.read", ids=["grambank:Y1", "dplace:X1"]),
            lambda: step("analysis.binary_defaults"),
            lambda: step(
                "workspace.plan.save",
                plan_id=None,
                expected_version=None,
                title="Selected relationship",
                reason="Primary relationship answers the delegated question.",
                evidence_refs=[],
                question=work["request"],
                variables=[m["id"] for m in materials],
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
                            "unit": None if repair_method else "units",
                            "scale": {"kind": "language_weighted_sd"},
                        }
                    ],
                },
                outputs={
                    "ess": False,
                    "prior_predictive": False,
                    "posterior_predictive": False,
                },
            ),
            lambda: step(
                "workspace.plan.prepare",
                plan_id=plan()["id"],
                expected_version=plan()["version"],
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_background",
                    "report": {"text": "The selected data is being prepared.", "gaps": []},
                }
            },
        ],
    )
    assert result["status"] == "succeeded", result.get("error")
    primary_plan_id = current()["plan"]["id"]
    assert current()["status"] == "waiting"
    preparation_id = plan()["preparation_job_id"]
    f.service.research.preparations._execute(preparation_id, 1, f.assets)
    assert len(submitted) == 2
    assert not reviews
    after_preparation = submitted[-1]
    assert after_preparation["delegation_id"] == identity
    assert not after_preparation["background_delivery"]
    assert current()["deliverable"] == "research"
    assert current()["preparation_job_id"] == preparation_id
    result = run_script(
        f,
        after_preparation,
        [
            lambda: step(
                "workspace.plan.start",
                plan_id=plan()["id"],
                expected_version=plan()["version"],
            ),
            *(
                [
                    lambda: step(
                        "workspace.plan.save",
                        plan_id=plan()["id"],
                        expected_version=plan()["version"],
                        title=plan()["title"],
                        question=plan()["question"],
                        variables=[m["id"] for m in plan()["variables"]],
                        outputs=plan()["outputs"],
                        definition={
                            **plan()["definition"],
                            "y_codes": [
                                {"code_id": code, "value": value}
                                for code, value in plan()["definition"]["y_codes"].items()
                            ],
                            "terms": [{**plan()["definition"]["terms"][0], "unit": "units"}],
                        },
                    ),
                    lambda: step(
                        "workspace.plan.start",
                        plan_id=plan()["id"],
                        expected_version=plan()["version"],
                    ),
                ]
                if repair_method
                else []
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "continue",
                    "report": {"text": "The saved method is ready for review.", "gaps": []},
                }
            },
            lambda: read_review(0),
            lambda: {
                "step": {
                    "kind": "finish",
                    "disposition": "wait_background",
                    "report": {"text": "The saved analysis is running.", "gaps": []},
                }
            },
        ],
    )
    assert result["status"] == "succeeded", result.get("error")
    assert current()["status"] == "waiting"
    prepared = f.a.get(f.root + "/preparations/" + preparation_id).json()
    assert not prepared["analysis_error"], prepared
    input_id = prepared["analysis_input_job_id"]
    f.service.work(input_id, 1)
    input_job = f.a.get(f.root + "/relationships/jobs/" + input_id).json()
    assert input_job["status"] == "ready", input_job
    f.service.work(input_job["run_job_id"], 1)
    run = f.a.get(f.root + "/relationships/jobs/" + input_job["run_job_id"]).json()
    assert run["status"] == "succeeded", run
    assert len(submitted) == 3
    after_fit = submitted[-1]
    assert after_fit["delegation_id"] == identity
    assert current()["result"]["result_handle"] == run["result_handle"]
    read_result = [
        lambda: step(
            "analysis.result",
            result_id=run["result_handle"],
        ),
    ]
    report_task = after_fit
    if compare:

        def alternative():
            return next(
                p
                for p in f.service.research.plans(f.owner, f.research["id"])
                if p["id"] != plan()["id"]
            )

        result = run_script(
            f,
            after_fit,
            [
                *read_result,
                lambda: step(
                    "workspace.plan.save",
                    title="Different intercept prior",
                    reason="One sensitivity control isolates the intercept prior assumption.",
                    evidence_refs=[artifact(f, after_fit, "analysis.result")["result_ref"]],
                    question=work["request"],
                    variables=[m["id"] for m in materials],
                    definition={
                        **plan()["definition"],
                        "y_codes": [
                            {"code_id": code, "value": value}
                            for code, value in plan()["definition"]["y_codes"].items()
                        ],
                        "intercept_prior": {"center": 0.5, "sd": 1.75},
                    },
                    outputs=plan()["outputs"],
                ),
                lambda: step(
                    "workspace.plan.compare_start",
                    left_plan_id=plan()["id"],
                    right_plan_id=alternative()["id"],
                    left_expected_version=plan()["version"],
                    right_expected_version=alternative()["version"],
                ),
                lambda: {
                    "step": {
                        "kind": "finish",
                        "disposition": "continue",
                        "report": {"text": "The comparison method is saved.", "gaps": []},
                    }
                },
                lambda: read_review(0),
                lambda: read_review(-1),
                lambda: {
                    "step": {
                        "kind": "finish",
                        "disposition": "wait_background",
                        "report": {"text": "The comparison is running.", "gaps": []},
                    }
                },
            ],
        )
        assert result["status"] == "succeeded", result.get("error")
        comparison_preparation = artifact(f, after_fit, "workspace.plan.compare_start")["data"][
            "value"
        ]["preparation"]
        f.service.research.preparations._execute(comparison_preparation["id"], 1, f.assets)
        prepared = f.a.get(f.root + "/preparations/" + comparison_preparation["id"]).json()
        assert prepared["status"] == "ready" and not prepared["analysis_error"], prepared
        runs = []
        for job_id in prepared["comparison_input_job_ids"]:
            f.service.work(job_id, 1)
            job = f.a.get(f.root + "/relationships/jobs/" + job_id).json()
            assert job["status"] == "ready", job
            f.service.work(job["run_job_id"], 1)
            saved_run = f.a.get(f.root + "/relationships/jobs/" + job["run_job_id"]).json()
            assert saved_run["status"] == "succeeded", saved_run
            runs.append(saved_run)
            if len(runs) == 1:
                assert len(submitted) == 4
                assert submitted[-1]["delegation_id"] == identity
        assert len(submitted) == 4
        report_task = submitted[-1]
        assert report_task["delegation_id"] == identity
        assert len(current()["comparison_results"]) == 2
        reasons = alternative()["choice_reasons"]
        assert any(
            "One sensitivity control" in item["reason"] and item["evidence_refs"]
            for item in reasons
        )

        def reference(result):
            return {
                "result_id": result["result_handle"],
            }

        read_result = [
            lambda: step(
                "analysis.model_comparison", left=reference(runs[0]), right=reference(runs[1])
            )
        ]
    figure_run = runs[0] if compare else run
    if compare:
        read_result.append(lambda: step("analysis.result", **reference(figure_run)))

    def report_claim(text):
        return {
            "text": text,
            "basis": "inference",
            "evidence_refs": [artifact(f, report_task, "analysis.result")["result_ref"]],
            "qualification": "Synthetic saved evidence; no scientific acceptance claimed.",
        }

    result = run_script(
        f,
        report_task,
        [
            *read_result,
            lambda: step(
                "workspace.report.generate",
                complete=True,
                report={
                    "title": "Closure review has not yet been saved",
                    "answer": report_claim("The saved relationship supports a bounded answer."),
                },
            ),
            lambda: step("research.memory"),
            lambda: step(
                "research.record.save",
                record_type="reason",
                title="Synthetic scientific closure",
                summary="The bounded synthetic question can stop here.",
                content="The saved results and explicit uncertainties support a bounded answer.",
                basis="inference",
                evidence_refs=[artifact(f, report_task, "analysis.result")["result_ref"]],
                closure_review={
                    "outcome": "evidence_limited",
                    "answer": "The saved relationship answers the bounded synthetic question.",
                    "stop_reason": "Further synthetic calculations are not justified.",
                    "remaining_uncertainties": ["Synthetic evidence is not scientific acceptance."],
                },
            ),
            lambda: step(
                "workspace.report.generate",
                complete=False,
                closure_record_id=artifact(f, report_task, "research.record.save")["data"]["value"][
                    "id"
                ],
                report={
                    "title": "Research answer",
                    "process": [report_claim("The selected main analysis addresses the question.")],
                    "findings": [
                        {
                            "title": "The saved relationship",
                            "claim": report_claim(
                                "The original saved relationship is shown below."
                            ),
                            "figures": [
                                {
                                    "result_handle": figure_run["result_handle"],
                                    "variable_id": "dplace:X1",
                                    "kind": "relationship",
                                }
                            ],
                        }
                    ],
                    "limitations": [
                        report_claim("Synthetic numerical evidence limits interpretation.")
                    ],
                    "answer": {
                        "text": "The necessary control is complete; further jobs are not justified."
                        if compare
                        else "This question is bounded; further jobs are not justified.",
                        "basis": "researcher_decision",
                        "evidence_refs": [
                            artifact(
                                f,
                                report_task,
                                "analysis.model_comparison" if compare else "analysis.result",
                            )["result_ref"]
                        ],
                        "qualification": "Synthetic decision; no LLM judgment acceptance.",
                    },
                },
            ),
        ],
    )
    assert result["result"]["disposition"] == "wait_background"
    assert f.a.get(f.root + "/reports").json() == []
    delivery_task = submitted[-1]
    assert delivery_task["parent_id"] == report_task["id"]
    draft_id = artifact(f, report_task, "workspace.report.generate")["data"]["value"]["id"]
    result = run_script(
        f,
        delivery_task,
        [
            lambda: step("workspace.report.read", report_id=draft_id, reading="body"),
            lambda: read_review(-1),
            lambda: step(
                "workspace.report.generate",
                complete=True,
                report_id=draft_id,
                closure_record_id=artifact(f, report_task, "research.record.save")["data"]["value"][
                    "id"
                ],
            ),
            lambda: {
                "step": {
                    "kind": "finish",
                    "report": {"text": "The research report has been saved.", "gaps": []},
                }
            },
        ],
    )
    assert result["status"] == "succeeded", result.get("error")
    assert current()["status"] == "completed", [
        item for item in f.strategy_requests[-1] if item.get("type") == "function_call_output"
    ]
    scopes = [task["worker"]["review"] for task in reviews]
    assert any(key.startswith("closure:") for scope in scopes for key in scope["nodes"])
    assert any(
        result["content_result_id"] == run["content_result_id"]
        for scope in scopes
        for node in scope["facts"]["nodes"].values()
        for result in node.get("execution", {}).get("results", [])
    )
    report_id = f.a.get(f.root + "/reports").json()[0]["id"]
    preview = f.a.get(f.root + "/reports/" + report_id).json()
    from grammosaic.app.reports import read_report

    report = read_report(f.service.research, f.owner, f.research["id"], report_id).model_dump(
        mode="json"
    )
    assert preview["id"] == report["id"]
    assert preview["html"] == report["html"]
    assert {p["id"] for p in report["materials"]["plans"]} == set(
        [t["id"] for t in current()["targets"] if t["kind"] == "plan"]
    )
    assert run["content_result_id"] in {
        result["content_result_id"] for result in report["materials"]["results"]
    }
    assert (
        artifact(f, after_fit, "analysis.result")["data"]["binding"]["analysis_input_id"]
        == run["input_id"]
    )
    closure = artifact(f, report_task, "research.record.save")["data"]["value"]
    assert report["materials"]["closure_record_id"] == closure["id"]
    saved_closure = next(
        record for record in report["materials"]["records"] if record["id"] == closure["id"]
    )
    assert saved_closure["closure_review"] == closure["closure_review"]
    assert "further jobs are not justified" in report["materials"]["narrative"]["answer"]["text"]
    result_frames = [frame for frame in f.strategy_frames if frame["delegation"].get("result")]
    assert result_frames
    for frame in result_frames:
        assert frame["delegation"]["result"]["input_id"] == run["input_id"]
        assert "analysis.result" in {item["name"] for item in frame["tools"]}
    assert "<svg" in report["html"]
    assert figure_run["result_handle"] in {
        figure["result_handle"]
        for finding in report["materials"]["narrative"]["findings"]
        for figure in finding["figures"]
    }
    assert "The saved relationship" in report["html"]
    for claim in (
        report["materials"]["narrative"]["process"]
        + report["materials"]["narrative"]["limitations"]
    ):
        assert claim["text"] in report["html"]
    assert artifact(f, report_task, "analysis.result")["result_ref"] in {
        evidence["reference"].partition("#")[0] for evidence in report["materials"]["evidence"]
    }
    receipt = artifact(f, delivery_task, "workspace.report.generate")["data"]["value"]
    assert receipt["id"] == report_id and "html" not in receipt
    rejected = [
        event["data"]
        for event in f.runtime.store.events(f.owner, f.research["id"], report_task["id"])
        if event["kind"] == "tool_completed"
        and event["data"]["tool"] == "workspace.report.generate"
        and event["data"]["status"] == "error"
    ]
    assert len(rejected) == 1 and rejected[0]["error"]["code"] == "invalid_input"
    # Replayed completion callbacks do not create another assistant turn or report.
    delegations.feedback(f.service.research, "run", run["id"], run["generation"])
    assert len(submitted) == (5 if compare else 4)
    assert len(f.a.get(f.root + "/reports").json()) == 1
    assert len([t["id"] for t in current()["targets"] if t["kind"] == "plan"]) == (
        2 if compare else 1
    )
    assert any(
        frame["delegation"]["plan"]["choice_reasons"]
        for frame in f.strategy_frames
        if frame["delegation"]["plan"] is not None
    )
    f.runtime.close()
