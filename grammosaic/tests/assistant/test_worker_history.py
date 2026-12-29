"""Worker messages remain candidate task outputs, outside main research dialogue."""

from grammosaic.assistant.tasks.runtime import AssistantRuntime
from grammosaic.assistant.tasks.session import recent_history
from grammosaic.research.task_history import HistoryRead, read_history
from grammosaic.storage.workspace import TaskRow
from tests.fixtures.assistant.tools import create, start
from tests.fixtures.assistant.tools import tools as tools  # noqa: F401


def test_main_history_excludes_worker_messages_and_candidate_results(tools):
    research = create(tools)
    runtime = AssistantRuntime(tools.service, tools.config)
    try:
        worker = start(runtime, research, "Independent worker private task")
        with tools.service.database.session() as session:
            row = session.get(TaskRow, worker["id"])
            row.payload = {**row.payload, "worker": {"question": "Independent task"}}
            session.commit()
        runtime.store.write(
            worker["id"], 1, "result", {"text": "Candidate finding"}, status="succeeded"
        )
        current = start(runtime, research, "Main research question")
        history = recent_history(tools.service, "alice", research["id"], current["id"])
        assert all(event.get("task_id") != worker["id"] for event in history)
        page = read_history(tools.service, "alice", research["id"], HistoryRead())
        assert all(event["task_id"] != worker["id"] for event in page["items"])
    finally:
        runtime.close()
