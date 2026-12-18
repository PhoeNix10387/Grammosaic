"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

import json

from grammosaic.assistant.tasks.context import model_research_state, research_content


class ContextTools:
    def context(self, ctx, _):
        research = self.service.assistant_state(ctx.owner, ctx.research_id)
        return {
            "reading": model_research_state(self.service, ctx.owner, ctx.research_id, research),
            "value": {
                "research": {**research_content(research), "references": ctx.references},
                "literature_release": json.loads(self._literature_pointer)["sha256"]
                if self._literature_pointer
                else None,
            },
        }

    def history(self, ctx, request):
        from grammosaic.assistant.tasks.session import read_history

        return {
            "value": read_history(
                self.service, ctx.owner, ctx.research_id, request, current_task_id=ctx.task_id
            )
        }

    def read_memory(self, ctx, query):
        from grammosaic.assistant.tasks.memory import read_memory

        with self.service.database.session() as session:
            research = self.service.owned(session, ctx.owner, ctx.research_id)
            value = read_memory(session, research, query)
            return {"value": value.model_dump(mode="json")}
