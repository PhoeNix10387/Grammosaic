"""Project saved work into one discussion without changing the project-wide store."""

import json
from dataclasses import dataclass, field

from sqlalchemy import func, select, true

from grammosaic.app import storage as s


def _reference_ids(value):
    """Only identities in the user's locator grant access, never focus or snapshot contents."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and (key == "id" or key.endswith("_id")):
                yield item
            elif isinstance(item, (list, dict)):
                yield from _reference_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _reference_ids(item)


@dataclass
class BranchResources:
    hidden_ids: set[str]
    hidden_messages: set[str]
    explicit_ids: set[str]
    visible_tasks: set[str]
    research_id: str
    question: str | None
    artifact_grants: dict[str, set[str]]
    cutoff_times: dict[str, str] = field(default_factory=dict, kw_only=True)

    def includes_write(self, task_id, timestamp):
        if task_id in self.cutoff_times:
            return timestamp < self.cutoff_times[task_id]
        return task_id is None or task_id in self.visible_tasks

    def _ungranted_file(self, item):
        run = item.get("run_id") or (item.get("id") if item.get("kind") == "code" else None)
        name = item.get("artifact_name") or item.get("name")
        return isinstance(run, str) and run in self.artifact_grants and name not in self.artifact_grants[run]

    def hidden(self, value):
        """Check structured tool arguments, including nested selectors and lists of IDs."""
        if isinstance(value, str):
            return value in self.hidden_ids
        if isinstance(value, dict):
            if self._ungranted_file(value):
                return True
            if value.get("kind") == "message" and str(value.get("id")) in self.hidden_messages:
                return True
            return any(self.hidden(item) for item in value.values())
        if isinstance(value, list):
            return any(self.hidden(item) for item in value)
        return False

    def _omit(self, item):
        if isinstance(item, str):
            return item in self.hidden_ids
        if not isinstance(item, dict):
            return False
        if self._ungranted_file(item):
            return True
        identity = item.get("id")
        if isinstance(identity, str) and identity in self.explicit_ids:
            return False
        ref = item.get("ref")
        if isinstance(ref, dict) and self.hidden(ref):
            return True
        if item.get("kind") == "message" and str(identity) in self.hidden_messages:
            return True
        for key in ("id", "task_id", "source_task_id", "source_task", "record_id", "work_id"):
            if isinstance(item.get(key), str) and item[key] in self.hidden_ids:
                return True
        if identity is None:
            for key in (
                "visualization_id",
                "material_id",
                "run_id",
                "report_id",
                "job_id",
                "plan_id",
                "result_id",
                "calculation_id",
                "variable_id",
            ):
                if isinstance(item.get(key), str) and item[key] in self.hidden_ids:
                    return True
        target = item.get("target")
        if isinstance(target, dict) and self.hidden(target):
            return True
        if (
            isinstance(item.get("measurement"), dict)
            and item["measurement"].get("id") in self.hidden_ids
        ):
            return True
        origin = item.get("origin")
        return isinstance(origin, dict) and origin.get("task_id") in self.hidden_ids

    def project(self, value):
        if isinstance(value, list):
            return [self.project(item) for item in value if not self._omit(item)]
        if not isinstance(value, dict):
            return None if self._omit(value) else value
        if self._omit(value):
            return None
        identity = value.get("id")
        if isinstance(identity, str) and identity in self.artifact_grants and "artifacts" in value:
            # The original run may also contain unrelated files, script literals and logs.
            return {
                "id": identity,
                "title": value.get("title"),
                "status": value.get("status"),
                "artifacts": [
                    item
                    for item in value["artifacts"]
                    if item.get("name") in self.artifact_grants[identity]
                ],
            }
        locator = value.get("request")
        if (
            isinstance(locator, dict)
            and locator.get("kind") == value.get("kind")
            and value.get("kind") in {"material", "visualization", "report", "result"}
            and any(key in self.explicit_ids for key in _reference_ids(locator))
        ):
            # The captured reading is the exact object the researcher attached. Keep its
            # original data and inputs; this does not grant independent reads of those inputs.
            return value
        projected = {
            key: self.project(item) for key, item in value.items() if key not in self.hidden_ids
        }
        if (
            self.question is not None
            and value.get("id") == self.research_id
            and "question" in value
        ):
            if value.get("title") == value["question"]:
                projected["title"] = self.question
            projected["question"] = self.question
        return projected


def resource_scope(session, record, task_id, *, catalog=None):
    """Read durable provenance. Human workspace views intentionally keep all results."""
    from grammosaic.assistant.tasks.branches import (
        branch_question,
        history_condition,
        is_branched_research,
        resource_timeline,
    )
    from grammosaic.research.activities import _catalog

    if task_id is None or not is_branched_research(session, record.id):
        return None
    visible, cutoffs = resource_timeline(session, record.id, task_id)
    visible = set(visible)
    task = session.get(s.TaskRow, task_id)
    refs = func.json_each(s.EventRow.payload, "$.data.references").table_valued("value")
    references = session.scalars(
        select(func.json_extract(refs.c.value, "$.request"))
        .select_from(s.EventRow)
        .join(refs, true())
        .where(
            s.EventRow.payload["kind"].as_string() == "message",
            s.EventRow.payload["data"]["source"]
            .as_string()
            .in_(("initial_question", "user_request")),
            history_condition(session, task),
        )
    )
    locators = [json.loads(ref) for ref in references if ref]
    # During initialize_turn the new message is not committed yet. Its trusted request
    # already contains the explicit attachments; browser viewing is a separate field.
    locators.extend((task.payload.get("request") or {}).get("references") or [])
    explicit = {identity for ref in locators for identity in _reference_ids(ref)}
    code_grants = {}
    for ref in locators:
        if ref.get("kind") == "code":
            code_grants.setdefault(ref["run_id"], set()).add(ref.get("artifact_name"))
    sources = catalog if catalog is not None else _catalog(session, record)
    times = (
        dict(
            session.execute(
                select(s.EventRow.id, s.EventRow.payload["at"].as_string()).where(
                    s.EventRow.id.in_(set(cutoffs.values()))
                )
            ).all()
        )
        if cutoffs
        else {}
    )
    hidden = set()
    hidden_messages = set()
    artifact_grants = {}
    for (kind, identity), source in sources.items():
        boundary = cutoffs.get(source.task_id)
        if boundary is not None:
            if kind == "message":
                available = int(identity) < boundary
            elif kind == "task":
                available = identity in visible
            else:
                available = bool(source.created_at and source.created_at < times[boundary])
        else:
            available = not source.task_id or source.task_id in visible
        if (
            not available
            and kind == "code"
            and identity in code_grants
            and None not in code_grants[identity]
        ):
            artifact_grants[identity] = code_grants[identity]
        if not available and identity not in explicit:
            (hidden_messages if kind == "message" else hidden).add(identity)
            if kind == "operation" and source.details.get("operation_id"):
                hidden.add(source.details["operation_id"])
    activities = session.execute(
        select(
            s.ResearchActivityRow.id, s.ResearchActivityRow.payload["source_task_id"].as_string(),
            s.ResearchActivityRow.payload["created_at"].as_string(),
        ).where(s.ResearchActivityRow.research_id == record.id)
    )
    for identity, creator, created_at in activities:
        boundary = cutoffs.get(creator)
        visible_at_fork = (bool(created_at and created_at < times[boundary])
                           if boundary is not None else creator in visible)
        if creator and not visible_at_fork and identity not in explicit:
            hidden.add(identity)
    return BranchResources(
        hidden,
        hidden_messages,
        explicit,
        visible,
        record.id,
        branch_question(session, record.id, task_id),
        artifact_grants,
        cutoff_times={identity: times[boundary] for identity, boundary in cutoffs.items()},
    )
