"""Authenticated user choices and the same owned action services used by assistant handlers."""

from typing import Annotated, Literal

from fastapi import Depends

from grammosaic.app.research import action_contracts as c
from grammosaic.errors import NotFoundError
from grammosaic.storage.workspace import ReceiptRecord


def install_routes(app, service, user):
    CurrentUser = Annotated[object, Depends(user)]
    root = "/api/researches/{research_id}/actions"
    value_type = c.QuestionOut | c.ChoiceOut

    @app.post(root + "/context", response_model=c.ActionState)
    def context(research_id: str, body: c.ActionContext, current: CurrentUser):
        return service.state(current.id, research_id, body)

    @app.get(root + "/items/{kind}/{identity}", response_model=value_type)
    def item(
        research_id: str,
        kind: Literal["question", "choice"],
        identity: str,
        current: CurrentUser,
    ):
        return service.read(current.id, research_id, identity, kind)

    @app.get(root + "/operations/{operation_id}", response_model=value_type)
    def operation(research_id: str, operation_id: str, current: CurrentUser):
        with service.database.session() as session:
            service.research.owned(session, current.id, research_id)
            receipt = session.get(ReceiptRecord, (current.id, operation_id))
            if (
                not receipt
                or receipt.result.get("research_id") != research_id
                or receipt.result.get("version")
                not in {
                    "research-question-v1",
                    "research-choice-v1",
                }
            ):
                raise NotFoundError
            return receipt.result

    @app.get(root + "/questions", response_model=list[c.QuestionOut])
    def pending_questions(research_id: str, current: CurrentUser):
        return service.pending_questions(current.id, research_id)

    @app.post(root + "/questions", response_model=c.QuestionOut)
    def publish(research_id: str, body: c.PublishQuestion, current: CurrentUser):
        return service.publish(current.id, research_id, body)

    @app.post(root + "/choices", response_model=c.ChoiceOut)
    def reply(research_id: str, body: c.UserChoice, current: CurrentUser):
        return service.reply_user(current.id, research_id, body)
