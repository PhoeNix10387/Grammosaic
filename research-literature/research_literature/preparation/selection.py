"""Read the selected current source version."""

from __future__ import annotations

from research_literature.catalog.bibliography import _connect


def selection(root, work_id):
    with _connect(root) as db:
        row = db.execute("SELECT * FROM work_selections WHERE work_id=?", (work_id,)).fetchone()
        return dict(row) if row else None
