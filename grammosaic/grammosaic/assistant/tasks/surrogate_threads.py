"""Transfer a surrogate conversation between adjacent durable task attempts."""

from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import delete, select, text, update

from grammosaic.research.task_admission import work_ended
from grammosaic.storage.workspace import ResearchRecord, TaskRow, TaskThreadRow


def received_loan(loan, resolution, task_id, generation):
    """Borrowing a running thread and receiving it for future turns are distinct."""
    return bool(resolution and (
        resolution.get("generation") == loan["generation"]
        and resolution.get("by") == {"task_id": task_id, "generation": generation}
    ))


class ResearchThreadClaimRejected(RuntimeError):
    """The task attempt no longer has permission to dispatch a provider call."""


def waiting_thread(session, source, owner):
    """Select a settled cursor before a direct reply advances the source generation."""
    if (
        source.status != "waiting_for_input"
        or source.kind != "assistant"
        or source.payload.get("owner") != owner
        or source.payload.get("origin") not in {"user", "initial_question", "host_continuation"}
        or source.payload.get("withdrawn")
        or source.payload.get("withdrawn_from_generation") is not None
        or work_ended(source)
    ):
        return None
    cursor = session.get(TaskThreadRow, source.id)
    if (
        cursor
        and cursor.generation == source.generation
        and cursor.thread_id
        and not (cursor.consumed or cursor.borrowed_from or cursor.lending)
    ):
        return cursor
    return None


def reserve_reply_thread(session, cursor, reply):
    """Transfer once in the reply transaction. Only the running successor can claim it."""
    from grammosaic.research.knowledge.access import inherit_thread

    if cursor.task_id == reply.id:
        # In-place reply. Resolve reads acquired before a thread ID was available
        # against the old generation before overwriting that binding.
        with session.no_autoflush:
            cursor.generation = reply.generation
            cursor.token = ""
            inherit_thread(session, reply.research_id, cursor)
    else:
        successor = TaskThreadRow(
            task_id=reply.id,
            generation=reply.generation,
            token="",
            thread_id=cursor.thread_id,
            prompt_state=cursor.prompt_state,
            tool_catalog=cursor.tool_catalog,
        )
        session.add(successor)
        cursor.consumed = True
        cursor.prompt_state = {}
        cursor.tool_catalog = None
        inherit_thread(session, reply.research_id, successor)


def retire_unfinished_loan(session, question):
    """A stopped or failed borrower may already have changed the remote transcript."""
    link = question.payload.get("interrupted_work")
    if not link:
        return
    loan = session.get(TaskThreadRow, question.id)
    if not loan or loan.generation != question.generation or loan.borrowed_from != link:
        return
    source = session.get(TaskThreadRow, link["task_id"])
    if source and source.generation == link["generation"] and not source.consumed:
        # The lender still owns its work. Drop only the unconfirmed CLI cursor.
        source.thread_id = None
        source.prompt_state = {}
        source.tool_catalog = None


class ResearchThreadBinding:
    def __init__(self, database, owner, research_id, task_id, generation, *, cwd):
        self.database = database
        self.owner = owner
        self.research_id = research_id
        self.task_id = task_id
        self.generation = generation
        self.cwd = cwd
        self.token = uuid4().hex
        self._receipt = None
        self.prompt_state = {}
        self.tool_catalog = None

    def _task(self, task_id):
        return select(TaskRow.id).join(ResearchRecord).where(
            TaskRow.id == task_id,
            TaskRow.research_id == self.research_id,
            ResearchRecord.owner_id == self.owner,
        )

    def _branch(self, session, task_id, *, running_generation=None):
        """Read the transfer decision without bringing frozen inputs into the writer."""
        data = TaskRow.payload
        context = data["session_context"]
        query = self._task(task_id).add_columns(
            TaskRow.generation,
            TaskRow.kind,
            TaskRow.status,
            data["parent_id"].as_string().label("parent_id"),
            data["origin"].as_string().label("origin"),
            context["source"].as_string().label("source"),
            context["continuation_from"].label("continuation"),
            data["interrupted_work"].label("interrupted_work"),
            data["background_from"].label("background_from"),
            data["work_resolution"].label("resolution"),
        ).where(
            data["owner"].as_string() == self.owner,
            data["withdrawn"].as_boolean().is_not(True),
            data["withdrawn_from_generation"].as_integer().is_(None),
        )
        if running_generation is not None:
            query = query.where(
                TaskRow.generation == running_generation, TaskRow.status == "running"
            )
        return session.execute(query).one_or_none()

    def _cursor(self, task_id, generation, changes):
        # Revocation advances the attempt or stops it. Do not load the original
        # request, frozen inputs or the previous catalogue for each checkpoint.
        live = self._task(task_id).where(
            TaskRow.generation == generation, TaskRow.status == "running"
        ).exists()
        # If this table itself rejects the update, retire the resumable cursor
        # rather than trying another update with the same failure mode.
        table = TaskThreadRow.__table__
        statement = delete(table) if changes is None else update(table).values(**changes)
        return statement.where(
            TaskThreadRow.task_id == task_id, TaskThreadRow.generation == generation, live,
        )

    @staticmethod
    def _resume(binding):
        return {
            "thread_id": binding.thread_id,
            "prompt_state": binding.prompt_state,
            "tool_catalog": binding.tool_catalog,
        }

    def _take_parent(self, session, row):
        continuation = row.continuation or {}
        parent_id = row.parent_id
        background = (
            row.source == "host_continuation" and continuation.get("reason") == "background_work"
        )
        user_reply = row.source == "user_request" and continuation.get("reason") in {
            "start", "research_action", "replace_user_message",
        }
        if (
            row.generation != 1
            or row.kind != "assistant"
            or not (user_reply or background)
            or not parent_id
            or continuation.get("task_id") != parent_id
        ):
            return None
        parent = self._branch(session, parent_id)
        if (
            parent is None
            or continuation.get("generation") != parent.generation
            or (parent.resolution or {}).get("generation") == parent.generation
            or parent.status not in {"succeeded", "waiting_for_input"}
            or parent.kind != "assistant"
            or parent.origin not in {"user", "initial_question", "host_continuation"}
        ):
            return None
        if background and row.background_from != {
            "task_id": parent.id, "generation": parent.generation
        }:
            return None
        binding = session.get(TaskThreadRow, parent.id)
        if not binding or binding.generation != parent.generation or binding.consumed:
            return None
        if not binding.thread_id:
            return None
        loan = binding.borrowed_from
        if loan:
            # A side question is a point in the still-evolving original thread.
            # A later branch from it must not consume the original's newer history.
            original = self._branch(session, loan["task_id"])
            resolution = (original.resolution or {}) if original else {}
            if not received_loan(loan, resolution, parent.id, parent.generation):
                return None
        # A transferred cursor cannot be claimed by a sibling branch.
        state = self._resume(binding)
        binding.consumed = True
        binding.prompt_state = {}
        binding.tool_catalog = None
        return state

    def _loan_source(self, session, borrower, link):
        if not link or borrower.kind != "assistant":
            return None
        parent = self._branch(session, link["task_id"])
        if (
            parent is None or parent.kind != "assistant"
            or parent.generation != link["generation"]
            or parent.status not in {"running", "succeeded"}
            or (parent.resolution or {}).get("generation") == parent.generation
        ):
            return None
        if parent.status == "succeeded":
            from grammosaic.assistant.tasks.interjections import remaining_work

            if not remaining_work(session, self.research_id, link):
                return None
        cursor = session.get(TaskThreadRow, parent.id)
        if (cursor and (cursor.lending or parent.status == "succeeded") and not cursor.consumed
                and cursor.generation == parent.generation):
            return cursor
        return None

    def lending(self, enabled):
        """Only the serial executor, between CLI calls, may lend its cursor."""
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            result = session.execute(
                self._cursor(self.task_id, self.generation, {"lending": enabled})
                .where(TaskThreadRow.token == self.token)
                .returning(
                    TaskThreadRow.thread_id, TaskThreadRow.prompt_state, TaskThreadRow.tool_catalog
                )
            ).mappings().one_or_none()
            session.commit()
            return dict(result) if result else None

    def claim(self) -> str | None:
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = self._branch(session, self.task_id, running_generation=self.generation)
            if row is None:
                raise ResearchThreadClaimRejected("Surrogate task attempt is no longer active")
            cursor = session.get(TaskThreadRow, row.id)
            if cursor and cursor.generation == self.generation:
                if cursor.token:
                    raise ResearchThreadClaimRejected("Surrogate task attempt already claimed")
                if cursor.consumed:
                    raise ResearchThreadClaimRejected(
                        "Surrogate thread is not available to this task"
                    )
                cursor.token = self.token
                session.commit()
                self.prompt_state = cursor.prompt_state
                self.tool_catalog = cursor.tool_catalog
                return cursor.thread_id
            link = row.interrupted_work
            source = self._loan_source(session, row, link)
            parent = self._resume(source) if source else self._take_parent(session, row) or {}
            if cursor is None:
                cursor = TaskThreadRow(task_id=row.id)
                session.add(cursor)
            cursor.generation = self.generation
            cursor.token = self.token
            cursor.thread_id = parent.get("thread_id")
            cursor.prompt_state = parent.get("prompt_state", {})
            cursor.tool_catalog = parent.get("tool_catalog")
            cursor.borrowed_from = link if source else None
            cursor.consumed = cursor.lending = False
            from grammosaic.research.knowledge.access import inherit_thread
            inherit_thread(session,self.research_id,cursor)
            session.commit()
            self.prompt_state = cursor.prompt_state
            self.tool_catalog = cursor.tool_catalog
            return cursor.thread_id

    @contextmanager
    def with_receipt(self):
        """Stage only one stepped reply. No DB session is held during generation."""
        if self._receipt is not None:
            raise RuntimeError("Overlapping saves for one CLI turn")
        self._receipt = {}
        try:
            yield
        finally:
            self._receipt = None

    def discard_projection(self):
        self._receipt = {"thread_id": None, "tool_catalog": None, "prompt_state": {}}

    def write_receipt(self, session, task_id, generation):
        if not self._receipt or (task_id, generation) != (self.task_id, self.generation):
            return None
        # The journal is authoritative. A rejected resumable projection must
        # neither erase the receipt nor leave a lender using a stale cursor.
        session.flush()
        try:
            with session.begin_nested():
                self._write(session, self._receipt)
        except Exception as error:
            self._write(session, None)
            return error
        return None

    def _write(self, session, changes):
        loan = session.scalar(
            self._cursor(self.task_id, self.generation, changes)
            .where(TaskThreadRow.token == self.token)
            .returning(TaskThreadRow.borrowed_from)
        )
        if loan:
            session.execute(
                self._cursor(loan["task_id"], loan["generation"], changes)
                .where(TaskThreadRow.lending.is_(True))
            )

    def save(self, thread_id: str, *, prompt_state=None, tool_catalog=None) -> None:
        changes = {"thread_id": thread_id}
        if prompt_state is not None:
            changes["prompt_state"] = prompt_state
        if tool_catalog is not None:
            changes["tool_catalog"] = tool_catalog
        if self._receipt is not None:
            self._receipt.update(changes)
            return
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            self._write(session, changes)
            session.commit()
