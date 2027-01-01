"""On-demand evidence sent in this study before each saved choice.

A file can have several addresses. An identical verified digest establishes earlier
exposure even through a copy. Neither a launch, a mount nor a successful result
establishes exposure to cells. No inference about what a person has read.
"""

from collections import defaultdict
from functools import reduce
from operator import and_
from pathlib import Path

from sqlalchemy import func, select

from grammosaic.assistant.tasks.evidence_delivery import audit
from grammosaic.research.exploration_choices import DeliveredExtent, PriorDelivery
from grammosaic.storage.workspace import EventRow, TaskRow


class _Coverage:
    def __init__(self, sha, filename, *, selected=(), width=None):
        self.sha = sha
        suffix = Path(filename).suffix.lower().lstrip(".")
        self.format = "tsv" if suffix == "tab" else suffix
        self.selected = set(selected)
        self.width = width
        self.cells = defaultdict(int)
        self.complete = set()
        self.extent = DeliveredExtent()

    def add(self, part, status):
        if status == "not_sent":
            return
        # A digest mismatch at an unchanged address is not evidence about this version.
        digest = part.get("sha256") or part.get("file_sha256")
        if status != "delivered" or digest not in (self.sha, None):
            self.extent.uncertain = True
            return
        if part.get("table_format", self.format) != self.format:
            # Same bytes can yield different cells through a different parser.
            self.extent.other_reading = True
            return
        if part["kind"] == "table_summary":
            if part.get("column_indices"):
                self.extent.summary = True
            return
        if part["kind"] != "table":
            self.extent.other_reading = True
            return
        indices = part["column_indices"]
        width = self.width or part.get("column_count")
        if not indices:
            return
        if min(indices) < 0 or (width and max(indices) >= width):
            self.extent.uncertain = True
            return
        # Multiple reads can disclose different columns of the same original row.
        # Never coalesce positions across sheets.
        mask = sum(1 << i for i in set(indices))
        sheet = part.get("sheet")
        for i in part["row_indices"]:
            key = sheet, i
            self.cells[key] |= mask
            if width and self.cells[key].bit_count() == width:
                self.complete.add(key)

    def result(self):
        self.extent.rows = len(self.cells)
        self.extent.complete_rows = len(self.complete)
        if self.width and self.cells and len(self.complete) < len(self.cells):
            self.extent.common_columns = reduce(and_, self.cells.values()).bit_count()
        self.extent.selected_rows = sum(i in self.selected for _, i in self.cells)
        return self.extent


def _targets(items):
    for item in items:
        stamp = item.selection_snapshot
        if not stamp:
            continue
        choice = item.content.selection
        for table, facts in zip(choice.screens, stamp.tables, strict=True):
            yield (
                item, (table.run_id, table.artifact_name),
                _Coverage(
                    facts.sha256, table.artifact_name,
                    selected=table.selected_rows or (), width=facts.columns,
                ),
            )
        if stamp.file:
            yield item, choice.prediction.file_id, _Coverage(stamp.file.sha256, stamp.file.filename)


def add_prior_delivery(session, research_id, items):
    """Project the same historical reading into the graph and the assistant's audit."""
    by_location = defaultdict(list)
    by_item = defaultdict(list)
    through = 0
    for item, address, extent in _targets(items):
        through = max(through, item.selection_snapshot.through_event_id)
        binding = (item.selection_snapshot.through_event_id, extent)
        by_location[address].append(binding)
        by_location[extent.sha].append(binding)
        by_item[item.id, item.version].append(extent)
    if not by_location:
        return
    task = TaskRow.payload
    tasks = session.execute(
        select(TaskRow.id, task["withdrawn_from_generation"].as_integer())
        .where(
            TaskRow.research_id == research_id,
            task["withdrawn"].as_boolean().is_not(True),
            select(EventRow.id).where(
                EventRow.task_id == TaskRow.id, EventRow.id <= through
            ).exists(),
        )
    ).all()
    # Rewriting a message can remove the only attributable copy of a receipt.
    # Keep the gap, never recover that message or attribute it to its replacement.
    retired_input = session.scalar(
        select(func.min(EventRow.id)).join(TaskRow).where(
            TaskRow.research_id == research_id, EventRow.id <= through,
            EventRow.payload["kind"].as_string() == "withdrawn",
            EventRow.payload["call_kind"].as_string().in_(["model_started", "native_feedback"]),
            EventRow.payload["data"]["review_id"].as_string().is_(None),
        )
    )
    gaps = [{"event_id": retired_input}] if retired_input is not None else []
    for task_id, retired in tasks:
        readings = audit(
            session, research_id, task_id, through_event_id=through, gaps=gaps
        )
        for reading in readings:
            if retired is not None and reading["generation"] >= retired:
                continue
            for part in reading["ranges"]:
                address = part.get("upload_id") or (part.get("run_id"), part.get("artifact_name"))
                sha = part.get("sha256") or part.get("file_sha256")
                bindings = set(by_location.get(address, ())) | set(by_location.get(sha, ()))
                for end, extent in bindings:
                    if reading["event_id"] <= end:
                        extent.add(part, reading["status"])
    for item in items:
        if matched := by_item.get((item.id, item.version)):
            stamp = item.selection_snapshot
            item.prior_delivery = PriorDelivery(
                incomplete=any(g["event_id"] <= stamp.through_event_id for g in gaps),
                tables=[extent.result() for extent in matched[:len(stamp.tables)]],
                prediction_file=matched[-1].result() if stamp.file else None,
            )
