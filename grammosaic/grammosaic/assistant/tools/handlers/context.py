"""Host-injected ownership, frozen inputs, validated dispatch and reusable result identities."""

import json

from grammosaic.assistant.tasks.context import model_research_state, research_content


def memory_discussion_target(references):
    """Use only a unique captured numerical target, never the current browser view."""
    from grammosaic.assistant.tasks.interpretation_memory import BINDING_FIELDS, binding_issues

    targets = []
    for reference in references:
        if reference["kind"] == "result":
            owned = reference["value"]
            if owned.get("scope") == "selection":
                target = owned["binding"]
            else:
                plan = owned["plan"]
                target = {
                    "analysis_contract": plan["specification"]["version"],
                    "analysis_plan": plan["id"],
                    "analysis_revision": plan["revision"],
                    "analysis_input_job": owned["input_job_id"],
                    "analysis_input_id": owned["value"]["input"]["input_id"],
                    "analysis_result": owned["id"],
                    "analysis_content_result_id": owned["value"]["result_id"],
                }
        elif reference["kind"] == "predictive":
            target = reference.get("target")
            if target is None:
                continue
        else:
            continue
        if binding_issues(target, [field for field in BINDING_FIELDS if field not in target]):
            continue
        target = {field: target[field] for field in BINDING_FIELDS}
        if target not in targets:
            targets.append(target)
    return targets[0] if len(targets) == 1 else None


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
            value = read_memory(
                session, research, query, discussion_target=memory_discussion_target(ctx.references)
            )
            return {"value": value.model_dump(mode="json")}
