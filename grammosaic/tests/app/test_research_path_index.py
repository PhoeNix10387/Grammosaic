"""Check the SQLite research path projection against persisted receipts."""

import json

from sqlalchemy import create_engine, text
from sqlalchemy.schema import CreateIndex, CreateTable

from grammosaic.research.path import PATH_ARTIFACT_QUERY
from grammosaic.storage.workspace import (
    PATH_ARTIFACT_FIELDS,
    PATH_ARTIFACT_INDEX,
    ArtifactRow,
    TaskRow,
)


def test_existing_artifacts_and_writes_keep_the_path_index_current():
    engine = create_engine("sqlite+pysqlite://")
    with engine.begin() as connection:
        # Create only the original tables. Existing databases have their receipt
        # data before the path index is installed.
        connection.execute(CreateTable(TaskRow.__table__))
        connection.execute(CreateTable(ArtifactRow.__table__))
        connection.execute(
            text(
                "INSERT INTO workspace_tasks "
                "(id, research_id, kind, status, version, generation, payload) "
                "VALUES ('task', 'research', 'assistant', 'running', 1, 1, '{}'), "
                "('foreign-task', 'other-research', 'assistant', 'running', 1, 1, '{}')"
            )
        )

        def write(ref, *, task="task", tool="code.artifact", status="ok", run_id="original"):
            payload = {
                "tool": tool,
                "status": status,
                "result_ref": ref,
                "input": {"run_id": run_id, "name": "data.csv"},
                "research_id": "research",
                "data": {
                    "value": {"large_unused_scientific_data": "x" * 200_000},
                },
            }
            connection.execute(
                text(
                    "INSERT INTO workspace_task_artifacts (task_id, ref, payload) "
                    "VALUES (:task, :ref, :payload) "
                    "ON CONFLICT (task_id, ref) DO UPDATE SET payload = excluded.payload"
                ),
                {"task": task, "ref": ref, "payload": json.dumps(payload)},
            )

        write("saved")
        write("foreign", task="foreign-task")
        write("report", tool="workspace.report.read")
        write("failed", status="error")

        assert not connection.exec_driver_sql(
            "SELECT name FROM sqlite_schema WHERE name = ?", (PATH_ARTIFACT_INDEX.name,)
        ).all()
        connection.execute(CreateIndex(PATH_ARTIFACT_INDEX, if_not_exists=True))
        connection.execute(CreateIndex(PATH_ARTIFACT_INDEX, if_not_exists=True))

        def projected_runs():
            return {
                ref: dict(zip(PATH_ARTIFACT_FIELDS, projection, strict=True))["run_id"]
                for _, ref, projection in connection.execute(
                    PATH_ARTIFACT_QUERY, {"research_id": "research"}
                )
            }

        assert projected_runs() == {"saved": "original"}
        write("saved", run_id="changed")
        write("report", run_id="eligible")
        write("failed", status="ok", run_id="now-succeeded")
        assert projected_runs() == {
            "saved": "changed",
            "report": "eligible",
            "failed": "now-succeeded",
        }
        write("report", tool="workspace.report.read")
        write("failed", status="error")
        assert projected_runs() == {"saved": "changed"}
        connection.exec_driver_sql(
            "DELETE FROM workspace_task_artifacts WHERE task_id = 'task' AND ref = 'saved'"
        )
        assert projected_runs() == {}


def test_path_artifact_query_reads_projection_from_the_index():
    engine = create_engine("sqlite+pysqlite://")
    with engine.begin() as connection:
        TaskRow.__table__.create(connection)
        ArtifactRow.__table__.create(connection)
        sql = str(PATH_ARTIFACT_QUERY)
        plan = connection.execute(text("EXPLAIN QUERY PLAN " + sql), {"research_id": "research"})
        assert any(PATH_ARTIFACT_INDEX.name in row.detail for row in plan)

        # A name in QUERY PLAN alone only establishes how rows are located.
        # The execution program must also take its projection from the index.
        program = connection.execute(text("EXPLAIN " + sql), {"research_id": "research"}).all()
        assert not any(row.opcode in {"Function", "PureFunc"} for row in program)
        index_page = connection.exec_driver_sql(
            "SELECT rootpage FROM sqlite_schema WHERE name = ?", (PATH_ARTIFACT_INDEX.name,)
        ).scalar_one()
        index_cursor = next(
            row.p1 for row in program if row.opcode == "OpenRead" and row.p2 == index_page
        )
        result = next(row for row in program if row.opcode == "ResultRow")
        projection_register = result.p1 + result.p2 - 1
        assert any(
            row.opcode == "Column" and row.p1 == index_cursor and row.p3 == projection_register
            for row in program
        )
