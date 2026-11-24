"""Application-owned result/focus bridge for the M/A version dispatcher."""

from grammosaic.app.storage import (
    RelationshipJobRow,
    RelationshipPlanRow,
    RelationshipResultRow,
    RelationshipRevisionRow,
    ResearchRecord,
)
from grammosaic.errors import ConflictError, NotFoundError
from grammosaic.modeling.methods.additive_contracts import CONTRACT as ADDITIVE_CONTRACT

CONTRACTS = (ADDITIVE_CONTRACT,)
PUBLISHED_RESULT_STATUSES = {"running", "succeeded", "failed", "stopped", "interrupted"}


def validate_focus_shape(view):
    """An empty model pane is valid; partial saved artifact bindings are not."""
    fields = (
        "analysis_plan",
        "analysis_revision",
        "analysis_result",
        "analysis_input_job",
        "analysis_input_id",
        "analysis_content_result_id",
    )
    if all(view.get(field) is None for field in fields):
        return False
    if not view.get("analysis_plan") or not view.get("analysis_revision"):
        raise ConflictError("冻结关系焦点需要完整规格与修订。")
    for left, right in (
        ("analysis_input_job", "analysis_input_id"),
        ("analysis_result", "analysis_content_result_id"),
    ):
        if (view.get(left) is None) != (view.get(right) is None):
            raise ConflictError("冻结关系焦点的应用句柄与内容身份不完整。")
    if view.get("analysis_result") and not view.get("analysis_input_job"):
        raise ConflictError("冻结关系结果缺少原模型输入。")
    if any(view.get(field) == "" for field in fields):
        raise ConflictError("冻结关系焦点不能使用空身份。")
    return True


def result_evidence(research_service, ctx, args):
    view = ctx.research["view"]
    if (
        view.get("analysis_contract") not in CONTRACTS
        or view.get("analysis_result") != args.result_id
    ):
        raise ConflictError("关系结果不属于提交时的版本焦点。")
    result = research_service.relationships.result(
        ctx.owner,
        ctx.research_id,
        args.result_id,
        view.get("analysis_input_id"),
        view.get("analysis_content_result_id"),
    )
    if (
        result["input_job_id"] != view.get("analysis_input_job")
        or result["plan"]["id"] != view.get("analysis_plan")
        or result["plan"]["revision"] != view.get("analysis_revision")
        or result["plan"]["specification"]["version"] != view["analysis_contract"]
    ):
        raise ConflictError("冻结结果焦点的模型输入或规格修订已改变。")
    return {"value": result["value"]}


def freeze_focus(session, research_id, view):
    """Validate a focus and return its original revision for same-operation consumers."""
    if view.get("analysis_contract") not in CONTRACTS:
        raise ConflictError("此焦点不是当前宽表关系契约。")
    research = session.get(ResearchRecord, research_id)
    if research is None:
        raise NotFoundError
    if not validate_focus_shape(view):
        return
    plan = session.get(RelationshipPlanRow, view.get("analysis_plan"))
    if plan is None or plan.research_id != research_id:
        raise NotFoundError
    revision = session.get(RelationshipRevisionRow, (plan.id, view.get("analysis_revision")))
    if revision is None:
        raise ConflictError("缺少提交时的关系规格修订。")
    if revision.payload["specification"]["version"] != view["analysis_contract"]:
        raise ConflictError("关系焦点的方法版本与原规格不匹配。")
    if view.get("analysis_result"):
        result = session.get(RelationshipResultRow, view["analysis_result"])
        run = session.get(RelationshipJobRow, result.run_id) if result else None
        if run is None or run.research_id != research_id or run.kind != "run":
            raise NotFoundError
        if (
            run.plan_id != plan.id
            or run.status not in PUBLISHED_RESULT_STATUSES
            or run.generation != result.payload["generation"]
            or run.payload["result_handle"] != result.id
            or run.payload["input_job_id"] != result.payload["input_job_id"]
            or run.payload["input_id"] != result.payload["input_id"]
            or run.payload["content_result_id"] != result.payload["content_result_id"]
            or run.payload["revision"] != view["analysis_revision"]
            or result.payload["input_job_id"] != view.get("analysis_input_job")
            or result.payload["input_id"] != view.get("analysis_input_id")
            or result.payload["content_result_id"] != view.get("analysis_content_result_id")
        ):
            raise ConflictError("结果焦点的状态或冻结输入版本不匹配。")
    if view.get("analysis_input_job"):
        job = session.get(RelationshipJobRow, view["analysis_input_job"])
        if job is None or job.research_id != research_id or job.plan_id != plan.id:
            raise NotFoundError
        if (
            job.kind != "input"
            or job.status != "ready"
            or job.payload["revision"] != view["analysis_revision"]
            or job.payload["input_id"] != view.get("analysis_input_id")
        ):
            raise ConflictError("模型输入焦点的冻结修订不匹配。")
    return revision
