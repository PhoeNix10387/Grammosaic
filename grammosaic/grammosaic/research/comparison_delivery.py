"""Read the ordered members of one saved common-sample execution."""

from grammosaic.app.storage import PreparationRow, RelationshipJobRow

ACTIVE = {"queued", "running"}


def common_delivery(session, value):
    prepared = session.get(PreparationRow, value["preparation_job_id"])
    if prepared is None:
        return None
    plans = [value["plan"], value["comparison_plan"], *value.get("comparison_alternatives", [])]
    payload = prepared.payload
    sample_id = payload.get("comparison_sample_id")
    inputs = payload.get("comparison_input_job_ids", [])
    preparation_error = (
        "；".join(issue["message"] for issue in payload.get("public_issues", []))
        or payload.get("analysis_error")
        or payload.get("error")
    )
    branches = []
    for index, plan in enumerate(plans):
        job = session.get(RelationshipJobRow, inputs[index]) if index < len(inputs) else None
        if job and (
            job.research_id != prepared.research_id
            or (job.binding.get("plan") or {}).get("workspace_plan", {}).get("id") != plan["id"]
            or job.binding.get("common_sample", {}).get("sample_id") != sample_id
        ):
            job = None
        run_id = job.payload.get("run_job_id") if job else None
        run = session.get(RelationshipJobRow, run_id) if run_id else None
        if run and (
            run.research_id != prepared.research_id
            or run.plan_id != job.plan_id
            or run.payload.get("input_job_id") != job.id
        ):
            run = None
        branch = {
            "plan": plan["title"],
            "role": "alternative" if index else "baseline",
            "status": "failed",
        }
        branches.append(branch)
        current = run or job
        if run and run.status == "succeeded":
            branch["status"] = "ready"
            branch["result"] = {
                "kind": "result",
                **{
                    key: run.payload[key]
                    for key in ("result_handle", "input_id", "content_result_id")
                },
            }
        elif (current and current.status in ACTIVE) or (
            not inputs and not preparation_error and prepared.status in ACTIVE
        ):
            branch["status"] = "pending"
        else:
            if current and current.status in {"stopped", "interrupted", "stale"}:
                branch["status"] = current.status
            branch["reason"] = (
                (current and current.payload.get("error"))
                or preparation_error
                or "没有可读取的保存结果。"
            )
    return {
        "sample_id": sample_id,
        "contributions": payload.get("comparison_contribution_count"),
        "languages": payload.get("comparison_language_count"),
        "branches": branches,
    }


def comparison_reading(value):
    """Give the synthesis paired evidence without duplicating pointwise data."""
    reading = {
        key: value[key]
        for key in ("comparable", "reasons", "elpd_new_minus_old", "paired_se", "limitations")
    }
    for side in ("old", "new"):
        loo = value[side]["loo"]
        result = loo.get("result") or {}
        reading[side + "_loo"] = {
            "status": loo["status"],
            **{
                key: result[key]
                for key in (
                    "observations",
                    "reliable",
                    "bad_pareto_k_count",
                    "nonfinite_pareto_k_count",
                )
                if key in result
            },
        }
    return reading
