"""Authenticated user choices and the same owned action services used by assistant handlers."""

from typing import Annotated, Literal

from fastapi import Depends
from pydantic import ValidationError

from grammosaic.app.preparations.contracts import PreparationOut
from grammosaic.app.relationships.contracts import JobOut
from grammosaic.app.relationships.defaults import ResearchDesignDefaults
from grammosaic.app.research import action_contracts as c
from grammosaic.app.storage import ReceiptRecord
from grammosaic.errors import NotFoundError
from grammosaic.research.objects import WorkspacePlan


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    root = "/api/researches/{research_id}/actions"
    value_type = (
        c.QuestionOut | c.ChoiceOut | c.ActionReceipt | JobOut | PreparationOut | WorkspacePlan
    )

    @app.post(root + "/context", response_model=c.ActionState)
    def context(research_id: str, body: c.ActionContext, current: CurrentUser):
        return service.state(current.id, research_id, body)

    @app.get(root + "/items/{kind}/{identity}", response_model=value_type)
    def item(
        research_id: str,
        kind: Literal["question", "choice", "receipt"],
        identity: str,
        current: CurrentUser,
    ):
        return service.read(current.id, research_id, identity, kind)

    @app.get(root + "/operations/{operation_id}", response_model=value_type)
    def operation(research_id: str, operation_id: str, current: CurrentUser):
        with service.database.session() as session:
            research = service.research.owned(session, current.id, research_id)
            receipt = session.get(ReceiptRecord, (current.id, operation_id))
            if receipt and {"variables", "definition"} <= receipt.result.keys():
                plan = WorkspacePlan.model_validate(receipt.result)
                service.research.plan_from_record(research, plan.id)
                return plan
            if receipt and receipt.result.get("version") is None:
                try:
                    value = PreparationOut.model_validate(receipt.result, strict=True)
                except ValidationError as error:
                    raise NotFoundError from error
                if value.research_id != research_id:
                    raise NotFoundError
                return value
            if (
                not receipt
                or receipt.result.get("research_id") != research_id
                or receipt.result.get("version")
                not in {
                    "research-question-v1",
                    "research-choice-v1",
                    "research-action-receipt-v1",
                    "owned-wide-relationship-job-v1",
                }
            ):
                raise NotFoundError
            return receipt.result

    @app.get(root + "/design-defaults", response_model=ResearchDesignDefaults)
    def design_defaults(research_id: str, current: CurrentUser):
        return service.design_defaults(current.id, research_id)

    @app.get(root + "/questions", response_model=list[c.QuestionOut])
    def pending_questions(research_id: str, current: CurrentUser):
        return service.pending_questions(current.id, research_id)

    @app.post(root + "/questions", response_model=c.QuestionOut)
    def publish(research_id: str, body: c.PublishQuestion, current: CurrentUser):
        return service.publish(current.id, research_id, body)

    @app.post(root + "/choices", response_model=c.ChoiceOut)
    def reply(research_id: str, body: c.UserChoice, current: CurrentUser):
        return service.reply_user(current.id, research_id, body)

    @app.post(root + "/stop", response_model=JobOut | PreparationOut)
    def stop(research_id: str, body: c.StopResearchJob, current: CurrentUser):
        return service.stop(current.id, research_id, body)

    @app.get(root + "/jobs/{job_id}", response_model=JobOut | PreparationOut)
    def status(research_id: str, job_id: str, current: CurrentUser):
        return service.job(current.id, research_id, job_id)
