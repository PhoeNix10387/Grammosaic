"""Main-agent organization of the shared research history."""

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.research.activity_organization import (
    ActivityRead,
    ActivitySourceRead,
    UpdateActivity,
)


class ActivityTools:
    def activity_read(self, ctx, args: ActivityRead):
        from grammosaic.research.activity_organization import read

        return {"value": read(self.service, ctx.owner, ctx.research_id, args, task_id=ctx.task_id)}

    def activity_source(self, ctx, args: ActivitySourceRead):
        from grammosaic.research.activities import read_source

        return {
            "value": {
                "source": read_source(
                    self.service, ctx.owner, ctx.research_id, args.kind, args.id,
                    current_task_id=ctx.task_id,
                )
            }
        }

    def activity_update(self, ctx, args: UpdateActivity):
        from grammosaic.research.activity_organization import update

        if ctx.worker_scope is not None:
            raise ToolFailure(
                "invalid_authorization", "Only the main assistant organizes research activities"
            )
        if ctx.task_id is None or ctx.task_generation is None:
            raise ToolFailure(
                "invalid_input", "Activity updates require the actual durable research turn"
            )
        return {
            "value": update(
                self.service,
                ctx.owner,
                ctx.research_id,
                args,
                task_context={"task_id": ctx.task_id, "generation": ctx.task_generation},
            )
        }
