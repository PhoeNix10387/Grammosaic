"""Research names are editable labels, independent of questions and findings."""

from typing import Annotated

from pydantic import StringConstraints
from sqlalchemy import select

from grammosaic.errors import ConflictError
from grammosaic.platform.time import utc_now_iso
from grammosaic.research.objects import ChoiceOrigin
from grammosaic.storage.workspace import ResearchRecord, RevisionRecord

UNTITLED = "未命名研究"
ResearchTitle = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


def display_title(payload):
    """An unattributed copy of the question is not an independent name."""
    title, question = payload.get("title"), payload.get("question")
    if (
        not payload.get("title_origin") and isinstance(question, str)
        and question and title == question[:200]
    ):
        return UNTITLED
    return title


def needs_title(payload):
    return not payload.get("title_origin") and display_title(payload) == UNTITLED


def draft_text(candidate):
    """Invalid or omitted labels must never prevent delivery of an answer."""
    if isinstance(candidate, str):
        title = " ".join(candidate.split())
        if title and len(title) <= 80 and title != UNTITLED:
            return title
    return None


def accept_draft(session, service, task, title):
    """Run in the successful delivery transaction, after any concurrent manual naming."""
    from grammosaic.research.user_messages import bound_user_message

    if task.payload.get("origin") not in {"initial_question", "user"}:
        return
    research = session.get(ResearchRecord, task.research_id)
    if not research or not needs_title(research.payload):
        return
    questions = (research.payload["question"], task.payload["question"])
    if any(title == " ".join(text.split()) for text in questions):
        return
    # A retry keeps the original user event. A delegated task can quote another
    # task's event, but that does not make it the author of this research name.
    try:
        message = bound_user_message(session, task)
    except ConflictError:
        return
    if message is None or message.task_id != task.id:
        return
    origin = ChoiceOrigin(actor="assistant", task_id=task.id, message_event_id=message.event_id)
    research.payload = {
        **research.payload, "title": title, "title_origin": origin.model_dump(mode="json"),
    }
    research.version += 1
    research.updated_at = utc_now_iso()
    service.revision(session, research, "assistant_title")


def matches_input_version(session, research, version):
    """An arriving name alone does not invalidate an already composed request."""
    if version == research.version:
        return True
    if version != research.version - 1:
        return False
    return session.scalar(
        select(RevisionRecord.payload["reason"].as_string()).where(
            RevisionRecord.research_id == research.id, RevisionRecord.version == research.version,
        )
    ) == "assistant_title"
