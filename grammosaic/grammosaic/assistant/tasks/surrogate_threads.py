"""Transfer a surrogate conversation between adjacent durable task attempts."""

from uuid import uuid4

from sqlalchemy import text

from grammosaic.app.storage import TaskRow


_BINDING = "_surrogate_thread"


class ResearchThreadClaimRejected(RuntimeError):
    """The task attempt no longer has permission to dispatch a provider call."""


class ResearchThreadBinding:
    def __init__(self, database, owner, research_id, task_id, generation, *, cwd):
        self.database = database
        self.owner = owner
        self.research_id = research_id
        self.task_id = task_id
        self.generation = generation
        self.cwd = cwd
        self.token = uuid4().hex
        self.prompt_state = {}
        self.tool_catalog = None

    def _scoped(self, row):
        return (
            row is not None
            and row.research_id == self.research_id
            and row.payload.get("owner") == self.owner
            and not row.payload.get("withdrawn")
            and not row.payload.get("withdrawn_from_generation")
        )

    def _current(self, session):
        row = session.get(TaskRow, self.task_id)
        if self._scoped(row) and row.generation == self.generation and row.status == "running":
            return row
        return None

    def _take_parent(self, session, row):
        context = row.payload.get("session_context") or {}
        continuation = context.get("continuation_from") or {}
        parent_id = row.payload.get("parent_id")
        background = (context.get("source") == "host_continuation"
                      and continuation.get("reason") == "background_work")
        user_reply = context.get("source") == "user_request" and continuation.get("reason") in {
            "start", "research_action", "replace_user_message",
        }
        if (
            row.generation != 1
            or row.kind != "assistant"
            or row.payload.get("worker")
            or not (user_reply or background)
            or not parent_id
            or continuation.get("task_id") != parent_id
        ):
            return None
        parent = session.get(TaskRow, parent_id)
        if (
            not self._scoped(parent)
            or (parent.payload.get("work_resolution") or {}).get("generation") == parent.generation
            or parent.status not in {"succeeded", "waiting_for_input"}
            or parent.kind != "assistant"
            or parent.payload.get("worker")
            or parent.payload.get("origin") not in {"user", "initial_question", "host_continuation"}
        ):
            return None
        if background and (
            row.payload.get("background_from") != {"task_id": parent.id, "generation": parent.generation}
            or continuation.get("generation") != parent.generation
        ):
            return None
        binding = parent.payload.get(_BINDING) or {}
        loan = binding.get("borrowed_from")
        if loan:
            # A side question is a point in the still-evolving original thread.
            # A later branch from it must not consume the original's newer history.
            original = session.get(TaskRow, loan["task_id"])
            resolution = (original.payload.get("work_resolution") or {}) if original else {}
            transferred = (
                resolution.get("generation") == loan["generation"]
                and resolution.get("by") == {"task_id": parent.id, "generation": parent.generation}
            )
            if not transferred:
                return None
        thread_id = binding.get("thread_id")
        if binding.get("generation") != parent.generation or binding.get("consumed") or not thread_id:
            return None
        # Only the live branch needs the incremental cursor and alias map. The
        # original requests, tool outputs and user-visible deliveries stay in the journal.
        parent.payload = {**parent.payload, _BINDING: {
            "generation": parent.generation, "thread_id": thread_id, "consumed": True,
        }}
        return binding

    def _loan_source(self, session, link):
        if not link:
            return None
        parent = session.get(TaskRow, link["task_id"])
        if (self._scoped(parent) and parent.status == "running"
                and parent.generation == link["generation"]
                and (parent.payload.get(_BINDING) or {}).get("lending")):
            return parent
        return None

    def lending(self, enabled):
        """Only the serial executor, between CLI calls, may lend its cursor."""
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._current(session)
            cursor = (row.payload.get(_BINDING) or {}) if row else {}
            if cursor.get("token") != self.token:
                return None
            updated = {**cursor, "lending": enabled}
            row.payload = {**row.payload, _BINDING: updated}
            session.commit()
            return updated

    def claim(self) -> str | None:
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._current(session)
            if row is None:
                raise ResearchThreadClaimRejected("Surrogate task attempt is no longer active")
            if (row.payload.get(_BINDING) or {}).get("generation") == self.generation:
                raise ResearchThreadClaimRejected("Surrogate task attempt already claimed")
            link = row.payload.get("interrupted_work")
            source = self._loan_source(session, link)
            parent = source.payload[_BINDING] if source else self._take_parent(session, row) or {}
            thread_id = parent.get("thread_id")
            catalog = parent.get("tool_catalog")
            # A pre-upgrade cursor proves only the definitions available at its last step.
            if catalog is None and (active := parent.get("tool_fingerprints")):
                catalog = {"definitions": active, "available": sorted(active)}
            row.payload = {
                **row.payload,
                _BINDING: {
                    "generation": self.generation,
                    "token": self.token,
                    "thread_id": thread_id,
                    "prompt_state": parent.get("prompt_state", {}),
                    "tool_catalog": catalog,
                    **({"borrowed_from": link} if source else {}),
                },
            }
            session.commit()
            self.prompt_state = parent.get("prompt_state", {})
            self.tool_catalog = catalog
            return thread_id

    def save(self, thread_id: str, *, prompt_state=None, tool_catalog=None) -> None:
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._current(session)
            if row is None:
                return
            binding = row.payload.get(_BINDING) or {}
            if binding.get("token") != self.token:
                return
            updated = {**binding, "thread_id": thread_id}
            if prompt_state is not None:
                updated["prompt_state"] = prompt_state
            if tool_catalog is not None:
                updated["tool_catalog"] = tool_catalog
            row.payload = {**row.payload, _BINDING: updated}
            source = self._loan_source(session, binding.get("borrowed_from"))
            if source:
                source.payload = {**source.payload, _BINDING: {
                    **source.payload[_BINDING],
                    **{key: updated.get(key) for key in ("thread_id", "prompt_state", "tool_catalog")},
                }}
            session.commit()
