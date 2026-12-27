"""Correct failed references on a held reply without rerunning scientific work."""

import json

from pydantic import Field

from grammosaic.assistant.tools.native_schema import function_parameters, model_parameters
from grammosaic.assistant.workflows.research_guidance import research_instructions
from grammosaic.platform.contracts import Model
from grammosaic.platform.model_requests import ModelResponseError
from grammosaic.research.discussion import DirectionReceipt, DiscussionUpdate
from grammosaic.research.inquiry import AnalysisReading, Statement


class AnalysisPointer(Model):
    index: int | None = Field(default=None, ge=1, description="One-based failed analysis use.")
    analysis_id: Statement
    table: AnalysisReading | None = None


class FindingPointer(Model):
    index: int = Field(ge=1, description="One-based index in the submitted judgments.")
    finding: Statement = Field(
        description="Existing finding ID or claim:1 for the first claim in this reply."
    )


class LinkRepair(Model):
    analysis: AnalysisPointer | list[AnalysisPointer] | None = None
    judgments: list[FindingPointer] = Field(default_factory=list)

    def apply(self, update: DiscussionUpdate, receipt: DirectionReceipt):
        revised = update.model_copy(deep=True)
        if receipt.analysis_errors and self.analysis:
            uses = revised.analysis_uses()
            taken = {
                use.key() for i, use in enumerate(uses, 1) if i not in receipt.analysis_errors
            }
            for pointer in self.analysis if isinstance(self.analysis, list) else [self.analysis]:
                index = pointer.index
                if index is None and len(receipt.analysis_errors) == 1:
                    index = next(iter(receipt.analysis_errors))
                if index in receipt.analysis_errors:
                    use = uses[index - 1]
                    corrected = use.model_copy(update={
                        "analysis_id": pointer.analysis_id, "table": pointer.table,
                    })
                    if corrected.key() not in taken:
                        use.analysis_id = pointer.analysis_id
                        use.table = pointer.table
                        taken.add(corrected.key())
        for pointer in self.judgments:
            receipt.amend(revised, pointer.index, pointer.finding)
        return revised


async def repair_links(agent, conversation, call_id, directory, update, receipt):
    """Offer one correction in the live thread, restricted to unresolved pointers."""
    feedback = {
        "status": "reply_held",
        "accepted_judgment_indices": receipt.accepted,
        "failed_analysis": [
            {"index": index, "error": error} for index, error in receipt.analysis_errors.items()
        ],
        "failed_judgments": [
            {"index": index, "error": error} for index, error in receipt.finding_errors.items()
        ],
        "unchanged_do_not_retry": [
            {"index": index, "error": error} for index, error in receipt.unchanged.items()
        ],
    }
    surface = conversation.surface
    surface.append_output(call_id, feedback, is_read=False)
    messages = surface.messages(research_instructions(worker=False), agent.active_skills, directory)
    tool = {
        "type": "function",
        "name": "repair_direction",
        "description": (
            "The answer, claims and valid links are held for delivery. Correct only the listed "
            "failed references, once. Do not change the scientific meaning. Leave analysis null "
            "and omit any judgment you cannot link from the evidence already read."
        ),
        "parameters": function_parameters(model_parameters(LinkRepair)),
        "strict": True,
    }
    try:
        response, metrics = await conversation.respond(messages, [tool], None)
    except (ModelResponseError, TimeoutError):
        return update
    agent.tools.check(agent.ctx)
    calls = [item for item in response.get("output", []) if item.get("type") == "function_call"]
    if len(calls) != 1 or calls[0].get("name") != tool["name"]:
        return update
    try:
        decoded = agent.handles.decode_inputs(json.loads(calls[0]["arguments"]))
        patch = LinkRepair.model_validate(decoded)
    except (ValueError, TypeError, KeyError):
        return update
    agent.record_decision(
        metrics, calls[0].get("call_id"), decision={"step": {"kind": "repair_direction"}}
    )
    return patch.apply(update, receipt)
