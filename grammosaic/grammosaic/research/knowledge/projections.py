"""Map saved coding rows in both directions without interpreting ordinary source citations."""

from dataclasses import dataclass
from functools import cached_property

from sqlalchemy import case, select

from grammosaic.research.objects import RecordTarget
from grammosaic.storage.workspace import StudyKnowledgeRow


@dataclass
class Projection:
    source: RecordTarget
    product: RecordTarget
    title: str
    fields: set[str]
    rows: int
    positions: list[int] | None
    edited: dict[str, set[int] | None]

    @cached_property
    def by_source(self):
        if self.positions is None:
            return None
        return {old: new for new, old in enumerate(self.positions)}

    def locations(self, focus, *, reverse=False):
        """Yield (address, exact copy). Position and edit checks always use the child row."""
        origin, destination = (
            (self.product, self.source) if reverse else (self.source, self.product)
        )
        if not focus.overlaps(origin) or (focus.column and focus.column not in self.fields):
            return
        if not focus.row_indices:
            if focus.column and destination.kind != "knowledge":
                # Uploaded and generated files can address a column only on selected rows.
                yield destination, False
                return
            if focus.column:
                destination = destination.model_copy(update={"column": focus.column})
            yield destination, focus.column not in self.edited if focus.column else not self.edited
            return
        if (
            reverse
            and destination.kind == "code"
            and not destination.artifact_name.lower().endswith(".csv")
        ):
            # The code reader cannot address a selected TSV row.
            yield destination, False
            return
        groups = {True: [], False: []}
        for index in focus.row_indices:
            child = index if reverse or self.by_source is None else self.by_source.get(index)
            if child is None or child >= self.rows:
                continue
            parent = self.positions[child] if self.positions is not None else child
            edited = any(
                (focus.column is None or field == focus.column)
                and (indices is None or child in indices)
                for field, indices in self.edited.items()
            )
            groups[not edited].append(parent if reverse else child)
        for exact, indices in groups.items():
            if indices:
                yield (
                    destination.model_copy(update={"row_indices": indices, "column": focus.column}),
                    exact,
                )


def projections(session, study, *, source=None, edition_id=None):
    """Read only verified table origins, selected fields, and row addresses in this study."""
    row = StudyKnowledgeRow
    origin = row.payload["table_origin"]
    table = row.payload["table"]
    query = select(
        row.id,
        row.title,
        origin,
        table["fields"],
        table["rows"].as_integer(),
        row.payload["base_positions"],
        row.payload["edited_positions"],
        case(
            (row.payload["edited_positions"].as_string().is_(None), table["adjustments"]),
        ),
    ).where(
        row.research_id == study,
        origin["kind"].as_string().in_(("upload", "code", "knowledge")),
        table["origin"].as_string().in_(("upload", "artifact", "edition")),
    )
    if source is not None:
        query = query.where(
            origin["id"].as_string() == source.id, origin["kind"].as_string() == source.kind
        )
    if edition_id is not None:
        query = query.where(row.id == edition_id)
    for identity, title, address, fields, size, positions, edits, adjustments in session.execute(
        query
    ):
        if edits is None:
            # Older editions have an edit key but no row position. Affected fields
            # can be traced to the parent, but cannot be certified as exact copies.
            edited = {key: None for a in adjustments or () for key in a.get("values", {})}
        else:
            edited = {key: set(indices) for key, indices in edits.items()}
        yield Projection(
            source=RecordTarget.model_validate(address),
            product=RecordTarget(kind="knowledge", id=identity),
            title=title,
            fields=set(fields),
            rows=size,
            positions=positions,
            edited=edited,
        )
