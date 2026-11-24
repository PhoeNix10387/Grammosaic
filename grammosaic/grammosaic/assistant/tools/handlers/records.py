"""Assistant access to the shared, attributed research record authority."""

from pydantic import Field, JsonValue

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.platform.contracts import Model
from grammosaic.research.memory_contracts import MemoryEntry
from grammosaic.research.records import SaveResearchRecord


class ResearchRecordRead(Model):
    record_id: str = Field(min_length=1)


class ResearchRecordSaveOutput(Model):
    value: MemoryEntry
    feedback: dict[str, JsonValue]


class RecordTools:
    def research_record_save(self, ctx, args: SaveResearchRecord):
        from grammosaic.research.records import save

        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure("invalid_input", "Saving a record requires a durable research task")
        if args.basis == "researcher_decision":
            raise ToolFailure(
                "invalid_input",
                "Use workspace.requirement.save for actual researcher guidance; "
                "assistant findings and reasons must retain their own attributed basis",
            )
        if args.evidence_refs:
            self.references(ctx, args.evidence_refs)
        feedback = {}
        value = save(
            self.service,
            ctx.owner,
            ctx.research_id,
            args,
            task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            feedback=feedback,
        )
        return {"value": value.model_dump(mode="json"), "feedback": feedback}

    def research_record_read(self, ctx, args):
        from grammosaic.research.records import read

        return {
            "value": read(self.service, ctx.owner, ctx.research_id, args.record_id).model_dump(
                mode="json"
            )
        }
