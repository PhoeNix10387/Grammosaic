"""Assistant recommendations across a new synthetic study, using actual shared services."""

# ruff: noqa: F401,F811
import json
import math
from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.workflows.result_reading import located_facts
from tests.fixtures.assistant.actions import artifact, start, step
from tests.fixtures.assistant.native import current_frame, response
from tests.fixtures.data.code_foundation import code_foundation
from tests.fixtures.data.derived_preparation import derived_preparation
from tests.fixtures.data.preparation import sources
from tests.fixtures.research_journey import native_journey
from tests.fixtures.workspace import clients


def task_events(f, row):
    events = []
    while True:
        page = f.runtime.store.events(
            f.owner, f.research["id"], row["id"], after=events[-1]["id"] if events else 0
        )
        events.extend(page)
        if len(page) < 100:
            return events


def drive(f, row, decisions):
    class Client:
        client = None
        discovered = False

        async def respond(self, **kwargs):
            if not self.discovered:
                self.discovered = True
                frame = current_frame(kwargs["input"])
                needed = {
                    "workspace.read",
                    "materials.scope",
                    "materials.transform",
                    "workspace.transform.read",
                    "workspace.proposal.create",
                    "workspace.proposals.read",
                    "workspace.proposal.resolve",
                    "workspace.plan.read",
                    "analysis.result",
                    "analysis.model_comparison",
                    "workspace.plan.save",
                    "workspace.plan.compare_start",
                    "analysis.binary_defaults",
                    "workspace.bag.add",
                    "exploration.read",
                    "variables.read",
                }
                assert frame["capabilities"]["domains"]
                names = sorted(needed)
                return response({"step": {"kind": "tools", "names": names}}), {
                    "source": "synthetic_tool_discovery",
                }
            for item in kwargs["input"]:
                if (
                    item.get("call_id") == "publication"
                    and item.get("type") == "function_call_output"
                ):
                    f.publication = json.loads(item["output"])
            value = decisions.pop(0)()
            if value.get("publish"):
                feedback = next(
                    output
                    for item in reversed(kwargs["input"])
                    if item.get("type") == "function_call_output"
                    and "batch" in (output := json.loads(item["output"]))
                    and "candidates" in output
                )
                value = {
                    "output": [
                        {
                            "type": "function_call",
                            "call_id": "publication",
                            "name": "publish_candidates",
                            "arguments": json.dumps(
                                {
                                    "batch": feedback["batch"],
                                    "text": "Synthetic original candidates",
                                    "groups": [
                                        {
                                            "group": 1,
                                            "candidates": [
                                                {"candidate": i, "correspondence": "direct"}
                                                for i in [
                                                    item["candidate"]
                                                    for item in feedback["candidates"]
                                                ]
                                            ],
                                        }
                                    ],
                                }
                            ),
                        }
                    ]
                }
            else:
                value = response(value)
            return value, {"source": "deterministic_native_journey"}

        async def close(self):
            pass

    f.runtime.client_factory = Client
    f.runtime._execute(f.owner, f.research["id"], row)
    final = f.runtime.store.get(f.owner, f.research["id"], row["id"])
    errors = [
        e for e in task_events(f, row) if e["kind"] in {"error", "tool_completed", "decision"}
    ]
    assert not decisions, json.dumps(errors)
    assert final["status"] != "failed", json.dumps(errors)
    assert all(e["data"].get("status") != "error" for e in errors), json.dumps(errors)
    rejected = [e["data"] for e in task_events(f, row) if e["kind"] == "decision"]
    assert not any("invalid_parameters" in json.dumps(v) for v in rejected), json.dumps(rejected)
    return final


@pytest.mark.parametrize(
    "adoption,decomposition,varying,kind",
    [
        ("proposal", False, False, "continuous"),
        ("direct", False, False, "continuous"),
        ("direct", True, False, "continuous"),
        ("direct", True, True, "continuous"),
        *[
            ("direct", True, varying, kind)
            for kind in ("nominal", "ordinal")
            for varying in (False, True)
        ],
    ],
)
def test_accept_recommended_transform_and_scope_in_native_worker(
    native_journey, monkeypatch, adoption, decomposition, varying, kind
):
    f = native_journey
    if decomposition:
        from research_methods import execution as storage

        synthetic_run = storage.run_r

        def run_with_family(action, source, directory, **kwargs):
            synthetic_run(action, source, directory, **kwargs)
            if action != "fit":
                return
            meta = json.loads((directory / "input-summary.json").read_text())
            rows = json.loads((source / "contributions.json").read_text())
            roots = sorted({item["family_root"] for item in rows})
            posterior = dict(mean=0.5, sd=0.1, q025=0.3, median=0.5, q975=0.7)
            focal = meta["specification"]["family_decomposition"]["focal_variable_id"]
            result_path = directory / "result.json"
            value = json.loads(result_path.read_text())
            value["family_heterogeneity"] = dict(
                focal_variable_id=focal if varying else None,
                kind=("continuous" if kind == "continuous" else "categorical") if varying else None,
                codes=["1", "2", "3"] if varying and kind != "continuous" else [],
                intercept_sigma=posterior,
                coefficient_sigma=posterior if varying else None,
                support=[
                    dict(
                        family_root=root,
                        languages=len(
                            {r["language_object_key"] for r in rows if r["family_root"] == root}
                        ),
                        contributions=sum(r["family_root"] == root for r in rows),
                        category_languages={
                            code: len(
                                {
                                    r["language_object_key"]
                                    for r in rows
                                    if r["family_root"] == root and r["values"][focal] == code
                                }
                            )
                            for code in ("1", "2", "3")
                        }
                        if varying and kind != "continuous"
                        else None,
                        category_support={
                            code: sum(
                                r["weight"]
                                for r in rows
                                if r["family_root"] == root and r["values"][focal] == code
                            )
                            for code in ("1", "2", "3")
                        }
                        if varying and kind != "continuous"
                        else None,
                        continuous_min=min(
                            r["values"][focal] for r in rows if r["family_root"] == root
                        )
                        if varying and kind == "continuous"
                        else None,
                        continuous_max=max(
                            r["values"][focal] for r in rows if r["family_root"] == root
                        )
                        if varying and kind == "continuous"
                        else None,
                    )
                    for root in roots
                ],
            )
            if varying:
                joint_path = directory / "joint-posterior.json"
                joint = json.loads(joint_path.read_text())
                joint["family_coefficients"] = {
                    "coefficient": [
                        [0.0] * len(roots) * (1 if kind == "continuous" else 2)
                        for _ in range(joint["draws"])
                    ]
                }
                storage.save(joint_path, joint)
                value["joint_posterior"]["sha256"] = storage.digest(joint_path)
            storage.save(result_path, value)

        monkeypatch.setattr(storage, "run_r", run_with_family)
    f.runtime = f.a.app.state.assistant
    submitted = []

    def record_delivery(_owner, _research_id, task):
        if task.get("background_delivery"):
            submitted.append(task)

    monkeypatch.setattr(f.runtime, "submit", record_delivery)
    pointer = f.config.data_root / "databases/search/current.json"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(json.dumps({"manifest_sha256": "synthetic-search"}))
    cards = [f.variables.card(i) for i in ("grambank:Y1", "dplace:X1")]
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
    assert f.research["plans"] == [] and f.research["bag"] == []
    transform_name = "log transform" if kind == "continuous" else "three-bin categorical transform"
    row = start(
        f,
        f"Find language Y and society X; suggest a {transform_name} and language scope. Do not run."
        + (
            " Distinguish between-family and within-family relations"
            + (
                " with varying within-family coefficients."
                if varying
                else " with common within-family coefficients."
            )
            if decomposition
            else ""
        ),
    )

    def measurements():
        assert "candidate_groups" in f.publication, f.publication
        return [
            v["measurement"] for g in f.publication["candidate_groups"] for v in g["candidates"]
        ]

    def plan():
        return artifact(f, row, "workspace.plan.save")["data"]["value"]

    def transformed():
        return artifact(f, row, "materials.transform")["data"]["value"]

    def scoped_language():
        return artifact(f, row, "materials.scope")["data"]["value"]["materials"][0]

    def society_input():
        return next(item for item in shelf_materials() if item["measurement"]["id"] == "dplace:X1")

    def selected_materials():
        return [scoped_language(), transformed()["material"]]

    def shelf_materials():
        state = f.service.research.get(f.owner, f.research["id"])
        return [item for item in state["materials"] if item["id"] in state["bag"]]

    def representation(derived):
        common = {
            "kind": kind,
            "variable_id": derived["id"],
            "representation_reason": "Read the saved transformed measurement",
        }
        if kind != "continuous":
            return {
                **common,
                "code_ids": ["1", "2", "3"],
                "ordered_code_ids": ["1", "2", "3"] if kind == "ordinal" else None,
                "prior": {"pairwise_log_odds_sd": 1},
            }
        return {
            **common,
            "unit": artifact(f, row, "workspace.transform.read")["data"]["value"]["definition"][
                "value_domain"
            ]["unit"],
            "scale": {"kind": "language_weighted_sd"},
            "prior": {"center": 0, "sd": 1},
        }

    def suggest():
        value = transformed()
        saved_product = artifact(f, row, "workspace.transform.read")["data"]["value"]
        assert saved_product["input_variable_ids"] == ["dplace:X1"]
        assert saved_product["command"]["method"] == transform_request["method"]
        product = value["product"]
        assert product["measurement"]["id"] != "dplace:X1"
        assert f.service.research.get(f.owner, f.research["id"])["plans"][0] == plan()
        return step(
            "workspace.proposal.create",
            target=dict(
                kind="plan",
                plan_id=plan()["id"],
                expected_version=plan()["version"],
                updates=[
                    {"field": "variables", "value": [item["id"] for item in selected_materials()]},
                    {
                        "field": "definition.terms",
                        "variable_id": product["measurement"]["id"],
                        "value": representation(product["measurement"]),
                    },
                ],
            ),
            rationale="Explore the transformed measurement within the selected languages.",
        )

    def initial_definition():
        defaults = artifact(f, row, "analysis.binary_defaults")["data"]["value"]
        return {
            "y_id": "grambank:Y1",
            "society_collection_id": "sample",
            "y_codes": [{"code_id": "Y1-0", "value": 0}, {"code_id": "Y1-1", "value": 1}],
            "intercept_prior": defaults["intercept_prior"],
            "parameters": defaults["parameters"],
        }

    transform_request = {
        "estimation_basis": "variable",
        "method": (
            {"kind": "numeric", "function": "ln"}
            if kind == "continuous"
            else {"kind": "bin", "cutpoints": [4, 6]}
        ),
    }
    decisions = [
        lambda: {
            "step": {
                "kind": "search",
                "question": "Synthetic Y and X",
                "queries": [
                    {"concept": "Y and X", "natural_language": "Y and X", "keywords": "Y X"}
                ],
            }
        },
        lambda: step("variables.read", ids=["grambank:Y1", "dplace:X1"]),
        lambda: {"publish": True},
        lambda: step("workspace.bag.add", variables=measurements()),
        lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-design"}},
        lambda: {"step": {"kind": "skill", "name": "analysis", "part": "binary-settings"}},
        lambda: step("analysis.binary_defaults"),
        lambda: step(
            "workspace.plan.save",
            title="Suggested design",
            variables=[item["id"] for item in shelf_materials()[:1]],
            definition=initial_definition(),
            outputs={"ess": False, "prior_predictive": False, "posterior_predictive": False},
        ),
        lambda: {"step": {"kind": "skill", "name": "analysis", "part": "entry"}},
        lambda: step(
            "materials.scope",
            material_ids=[
                item["id"] for item in shelf_materials() if item["scope"]["kind"] == "language"
            ],
            scope={
                "kind": "language",
                "family_roots": ["lang0001", "lang0003", "lang0004"],
                "excluded_family_roots": [],
            },
            save_as_new=True,
        ),
        lambda: step("workspace.read"),
        lambda: step("exploration.read", query={"variables": [society_input()["id"]]}),
        lambda: step(
            "materials.transform",
            input_variable_ids=[society_input()["id"]],
            **transform_request,
        ),
        lambda: step(
            "workspace.transform.read",
            variable_id=transformed()["product"]["measurement"]["id"],
        ),
        suggest,
        lambda: step(
            "workspace.proposal.create",
            target={
                "kind": "measurements",
                "measurements": [transformed()["product"]["measurement"]["id"]],
            },
            rationale="Keep the saved transformed variable available as a candidate.",
        ),
        lambda: {
            "step": {
                "kind": "answer",
                "text": "Adopt the saved transformed variable and selected language scope.",
            }
        },
    ]
    final = drive(f, row, decisions)
    assert final["status"] == "succeeded", final["error"]
    proposals = [
        item
        for item in f.service.research.proposals(f.owner, f.research["id"])
        if item["kind"] == "plan" and item["plan_id"] == plan()["id"]
    ]
    assert proposals, json.dumps(
        [e for e in task_events(f, row) if e["kind"] in {"tool_completed", "decision", "error"}]
    )
    proposal = proposals[0]
    product = transformed()["product"]
    before = f.service.research.get(f.owner, f.research["id"])
    assert before["plans"][0] == plan()
    assert not f.queued and not submitted

    acceptance = start(
        f,
        "Yes, use that recommendation and run this plan now; explain the result.",
        parent_id=row["id"],
        references=[{"kind": "plan", "plan_id": plan()["id"]}],
    )

    def adopted_definition():
        term = representation(product["measurement"])
        definition = {**plan()["definition"], "terms": [term]}
        definition["y_codes"] = [
            {"code_id": code, "value": value} for code, value in definition["y_codes"].items()
        ]
        if decomposition:
            definition["family_decomposition"] = {
                "focal_variable_id": product["measurement"]["id"],
                "between_prior": (
                    {"center": 0, "sd": 0.73}
                    if kind == "continuous"
                    else {"pairwise_log_odds_sd": 0.73}
                ),
            }
            definition["family_heterogeneity"] = {
                "intercept_prior": {"sigma": 1.2, "probability": 0.07},
                "coefficient": {
                    "focal_variable_id": product["measurement"]["id"],
                    "prior": {"sigma": 0.6, "probability": 0.12},
                }
                if varying
                else None,
            }
        return definition

    accepted = drive(
        f,
        acceptance,
        [
            lambda: step("workspace.proposals.read"),
            lambda: step("workspace.transform.read", variable_id=product["measurement"]["id"]),
            lambda: (
                step("workspace.proposal.resolve", proposal_id=proposal["id"], outcome="adopt")
                if adoption == "proposal"
                else step(
                    "workspace.plan.save",
                    plan_id=plan()["id"],
                    expected_version=plan()["version"],
                    title=plan()["title"],
                    variables=[item["id"] for item in selected_materials()],
                    definition=adopted_definition(),
                    outputs=plan()["outputs"],
                )
            ),
            lambda: step("workspace.plan.read", plan_id=plan()["id"]),
            lambda: {
                "step": {"kind": "start", "target": plan()["id"], "excerpt": "run this plan now"}
            },
        ],
    )
    assert accepted["status"] == "stopped", accepted["error"]
    current = f.service.research.get(f.owner, f.research["id"])
    adopted = current["plans"][0]
    assert adopted["definition"]["terms"][0]["variable_id"] == product["measurement"]["id"]
    assert adopted["scope"]["family_roots"] == ["lang0001", "lang0003", "lang0004"]
    assert product["measurement"] in [item["measurement"] for item in adopted["variables"]]
    assert current["products"] == before["products"]
    assert [
        item["measurement"] for item in current["materials"] if item["id"] in current["bag"]
    ] == [
        *measurements(),
        measurements()[0],
        product["measurement"],
    ]
    assert f.queued
    assert (
        artifact(f, acceptance, "workspace.plan.read")["data"]["value"]["definition"]
        == adopted["definition"]
    )
    from grammosaic.app.storage import PreparationRow

    preparation_id = adopted["preparation_job_id"]
    with f.service.database.session() as session:
        stored = session.get(PreparationRow, preparation_id)
        authorization = stored.binding["initial_analysis"]
        assert authorization["task_id"] == acceptance["id"]
        assert authorization["workspace_plan_version"] == adopted["version"]
        assert authorization["design"]["terms"] == adopted["definition"]["terms"]
        assert authorization["design"]["scope"]["glottocodes"] == [
            "lang0001",
            "lang0003",
            "lang0004",
        ]
    assert stored.payload["input"]["variables"] == [
        v["measurement"]["id"] for v in adopted["variables"]
    ]
    f.service.research.preparations._execute(preparation_id, 1, f.assets)
    preparation = f.a.get(f.root + "/preparations/" + preparation_id).json()
    assert preparation["status"] == "ready", preparation
    assert not preparation.get("analysis_error"), preparation
    input_job_id = preparation["analysis_input_job_id"]
    f.service.work(input_job_id, 1)
    input_job = f.a.get(f.root + "/relationships/jobs/" + input_job_id).json()
    assert input_job["status"] == "ready", input_job
    contributions = f.a.post(
        f.root + "/relationships/inputs/" + input_job_id + "/contributions",
        json={"input_id": input_job["input_id"]},
    )
    assert contributions.status_code == 200, contributions.text
    expected = (
        {"s1": math.log(12.5), "s4": math.log(4), "s5": math.log(5)}
        if kind == "continuous"
        else {"s1": "3", "s4": "1", "s5": "2"}
    )
    actual = {
        v["original_society_id"]: v["values"][product["measurement"]["id"]]
        for v in contributions.json()["rows"]
    }
    assert actual == (pytest.approx(expected) if kind == "continuous" else expected)
    f.service.work(input_job["run_job_id"], 1)
    run = f.a.get(f.root + "/relationships/jobs/" + input_job["run_job_id"]).json()
    assert run["status"] == "succeeded", run
    assert len(submitted) == 1
    delivery = submitted[0]
    assert delivery["background_delivery"]
    assert delivery["references"] == acceptance["references"]
    assert delivery["references"][0]["value"] != adopted
    assert (
        delivery["input"]["plans"][0]
        == f.service.research.get(f.owner, f.research["id"])["plans"][0]
    )

    def explain_result():
        observed = artifact(f, delivery, "analysis.result")
        frozen = observed["data"]["value"]
        prefix = "/family_decomposition/contrasts/" if decomposition else "/contrasts/"
        fact = next(
            item
            for item in located_facts(frozen, observed["result_ref"])
            if item["pointer"].startswith(prefix)
        )
        return {
            "step": {
                "kind": "finish",
                "report": {
                    "text": "The original saved synthetic contrast was read and explained.",
                    "result_interpretations": [
                        {
                            "result_ref": observed["result_ref"],
                            "fact_refs": [fact["id"]],
                            "contrast_names": [] if decomposition else ["/contrasts/0"],
                            "claims": [
                                {
                                    "text": (
                                        "The saved synthetic contrast contains this original "
                                        "summary: " + json.dumps(fact["value"], sort_keys=True)
                                    ),
                                    "basis": "program_fact",
                                    "evidence_refs": [fact["id"]],
                                    "analysis_fact_refs": [fact["id"]],
                                    "qualification": (
                                        "Numerical execution was replaced; this verifies "
                                        "original-result transport, not a scientific conclusion."
                                    ),
                                }
                            ],
                            "limitations": ["No scientific inference was evaluated."],
                        }
                    ],
                },
            }
        }

    completed = drive(
        f,
        delivery,
        [explain_result],
    )
    assert completed["status"] == "succeeded"
    result = artifact(f, delivery, "analysis.result")
    assert result["data"]["binding"]["analysis_input_id"] == run["input_id"]
    assert result["data"]["binding"]["analysis_content_result_id"] == run["content_result_id"]
    assert (
        result["data"]["value"]["input"]["specification"]["terms"][0]["variable_id"]
        == product["measurement"]["id"]
    )
    if decomposition:
        from grammosaic.assistant.workflows.tool_feedback import compact

        frozen = result["data"]["value"]
        assert (
            frozen["input"]["specification"]["family_decomposition"]
            == adopted["definition"]["family_decomposition"]
        )
        assert (
            frozen["family_decomposition"]["support"]
            == frozen["input"]["design"]["family_decomposition"]
        )
        readout = compact(result)["data"]["decomposition_readout"]
        assert readout["focal_variable_id"] == product["measurement"]["id"]
        assert {item["estimand"] for item in readout["contrast_readouts"]} == {
            "within_family",
            "between_family",
            "between_minus_within",
        }
        assert all(
            item["evidence_ref"].startswith(
                result["result_ref"] + "#/data/value/family_decomposition/contrasts/"
            )
            for item in readout["contrast_readouts"]
        )
        assert bool(frozen["family_heterogeneity"]["coefficient_sigma"]) is varying
        assert not frozen["contrasts"]  # Never relabel an overall-X contrast as within.
        assert frozen["family_decomposition"]["support"]["kind"] == kind
        if kind != "continuous":
            contrasts = frozen["family_decomposition"]["contrasts"]
            assert len(contrasts) == 18  # Three levels, six directions, three estimands.
            assert {item["contrast_id"] for item in contrasts} == {
                f"{first}→{second}"
                for first in ("1", "2", "3")
                for second in ("1", "2", "3")
                if first != second
            }
            term = frozen["input"]["specification"]["terms"][0]
            assert term["kind"] == kind
            assert term["ordered_code_ids"] == (["1", "2", "3"] if kind == "ordinal" else None)
    final_state = f.service.research.get(f.owner, f.research["id"])
    assert final_state["products"] == before["products"]
    assert completed["result"]["delivery"]["status"] == "complete"
    assert final_state["delegations"][0]["status"] == "completed"
    interpretation = completed["result"]["result_interpretations"][0]
    assert interpretation["result_ref"] == result["result_ref"]
    assert set(interpretation["fact_refs"]) <= {
        fact["id"] for fact in located_facts(result["data"]["value"], result["result_ref"])
    }
    if adoption == "proposal":
        compare_original_and_common_sample(f, final_state["plans"][0], run, submitted)
    f.runtime.close()


def compare_original_and_common_sample(f, original, original_run, submitted):
    """Use native tools and actual queues; missing synthetic LOO must never become a ranking."""
    request = start(f, "Save an alternative and fit both plans on the common sample.")

    def alternative():
        return artifact(f, request, "workspace.plan.save")["data"]["value"]

    finished = drive(
        f,
        request,
        [
            lambda: step(
                "workspace.plan.save",
                title="Same measurements, different intercept prior",
                variables=[item["id"] for item in original["variables"]],
                definition={
                    **original["definition"],
                    "y_codes": [
                        {"code_id": code, "value": value}
                        for code, value in original["definition"]["y_codes"].items()
                    ],
                    "intercept_prior": {"center": 0.5, "sd": 1.75},
                },
                outputs=original["outputs"],
            ),
            lambda: step(
                "workspace.plan.compare_start",
                plans=[
                    {"plan_id": original["id"], "expected_version": original["version"]},
                    {
                        "plan_id": alternative()["id"],
                        "expected_version": alternative()["version"],
                    },
                ],
                excerpt="fit both plans on the common sample",
            ),
            lambda: {"step": {"kind": "answer", "text": "Common-sample preparation queued."}},
        ],
    )
    assert finished["status"] == "succeeded", finished["error"]
    assert any(
        a["tool"] == "workspace.plan.compare_start" and a["status"] == "ok"
        for a in f.runtime.store.artifacts(f.owner, f.research["id"], request["id"]).values()
    ), task_events(f, request)
    preparation = artifact(f, request, "workspace.plan.compare_start")["data"]["value"][
        "preparation"
    ]
    f.service.research.preparations._execute(preparation["id"], 1, f.assets)
    prepared = f.a.get(f.root + "/preparations/" + preparation["id"]).json()
    assert prepared["status"] == "ready", prepared
    assert not prepared["analysis_error"], prepared
    runs = []
    for identity in prepared["comparison_input_job_ids"]:
        f.service.work(identity, 1)
        job = f.a.get(f.root + "/relationships/jobs/" + identity).json()
        assert job["status"] == "ready", job
        f.service.work(job["run_job_id"], 1)
        run = f.a.get(f.root + "/relationships/jobs/" + job["run_job_id"]).json()
        assert run["status"] == "succeeded", run
        runs.append(run)
        if len(runs) == 1:
            assert len(submitted) == 1  # The first result cannot finish a two-result request.
    state = f.service.research.get(f.owner, f.research["id"])
    assert next(p for p in state["plans"] if p["id"] == original["id"]) == original
    assert len({r["input_id"] for r in runs} | {original_run["input_id"]}) == 3
    assert len(submitted) == 2
    from grammosaic.research.delegations import feedback

    feedback(f.service.research, "run", runs[-1]["id"], 1)
    assert len(submitted) == 2  # Repeated completion cannot queue a second delivery.
    delivery = submitted[-1]
    completed = drive(
        f,
        delivery,
        [
            lambda: {
                "step": {
                    "kind": "finish",
                    "report": {
                        "text": "Both synthetic results are saved; their LOO scores are missing.",
                        "gaps": ["No scientific ranking; numerical execution was replaced."],
                    },
                }
            }
        ],
    )
    assert completed["status"] == "succeeded", completed["error"]
    assert (
        artifact(f, delivery, "analysis.model_comparison")["data"]["value"]["value"][
            "elpd_new_minus_old"
        ]
        is None
    )

    def reference(run):
        return {
            "result_id": run["result_handle"],
            "input_id": run["input_id"],
            "content_result_id": run["content_result_id"],
        }

    reading = start(f, "Read the saved common-sample comparison; do not fit again.")
    read = drive(
        f,
        reading,
        [
            lambda: step(
                "analysis.model_comparison",
                left={"result_id": runs[0]["result_handle"]},
                right={"result_id": runs[1]["result_handle"]},
            ),
            lambda: {"step": {"kind": "answer", "text": "Synthetic scores are unavailable."}},
        ],
    )
    assert read["status"] == "succeeded", read["error"]
    comparison = artifact(f, reading, "analysis.model_comparison")["data"]["value"]
    assert comparison["left"] == reference(runs[0])
    assert comparison["right"] == reference(runs[1])
    value = comparison["value"]
    assert not value["comparable"]
    assert any("PSIS-LOO" in reason for reason in value["reasons"])
    assert value["elpd_new_minus_old"] is None and value["paired_se"] is None
    assert value["pointwise"] == []
    assert "intercept_prior" in [difference["field"] for difference in value["differences"]]
    assert value["limitations"]
