"""Persist measurement content and research adoption in a caller-owned SQLite store.

Schema creation is explicit. No production database or resource path is opened here.
The caller owns transactions and research access; this module checks scientific bindings.
"""

import hashlib
import json
import sqlite3

from grammosaic.data.measurements.models import (
    Adoption,
    ContentReference,
    ExecutionInput,
    Interpretation,
    MeasurementDefinition,
)


def _encoded(model):
    return json.dumps(
        model.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def content_reference(model: MeasurementDefinition | Interpretation) -> ContentReference:
    return ContentReference(
        id=model.id, digest=hashlib.sha256(_encoded(model).encode()).hexdigest()
    )


def adoption_reference(adoption: Adoption) -> ContentReference:
    """Identify the exact adopted content of one research material."""
    adoption = Adoption.model_validate(adoption.model_dump())
    return ContentReference(
        id=adoption.material_id,
        digest=hashlib.sha256(_encoded(adoption).encode()).hexdigest(),
    )


class MeasurementStore:
    def __init__(self, connection: sqlite3.Connection):
        self.db = connection

    def create_tables(self):
        """Create only this core's tables, without committing the caller's transaction."""
        for statement in (
            """CREATE TABLE IF NOT EXISTS measurement_definitions (
                id TEXT NOT NULL, digest TEXT NOT NULL, research_id TEXT,
                payload TEXT NOT NULL, PRIMARY KEY (id, digest))""",
            """CREATE TABLE IF NOT EXISTS measurement_interpretations (
                id TEXT NOT NULL, digest TEXT NOT NULL, research_id TEXT,
                payload TEXT NOT NULL, PRIMARY KEY (id, digest))""",
            """CREATE TABLE IF NOT EXISTS measurement_adoptions (
                research_id TEXT NOT NULL, material_id TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (research_id, material_id))""",
            """CREATE TABLE IF NOT EXISTS measurement_adoption_contents (
                research_id TEXT NOT NULL, material_id TEXT NOT NULL,
                digest TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (research_id, material_id, digest))""",
            """CREATE TABLE IF NOT EXISTS measurement_execution_inputs (
                research_id TEXT NOT NULL, execution_id TEXT NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY (research_id, execution_id))""",
        ):
            self.db.execute(statement)

    def save_definition(self, definition: MeasurementDefinition) -> ContentReference:
        definition = MeasurementDefinition.model_validate(definition.model_dump())
        if definition.derivation is not None:
            for reference in definition.derivation.inputs:
                self._definition_for(reference, definition.research_id)
            inputs = {reference.id: reference for reference in definition.derivation.inputs}
            for identity, references in definition.derivation.input_interpretations.items():
                if identity not in inputs:
                    raise ValueError("Derived interpretation must belong to an actual input")
                for reference in references:
                    interpretation = self.interpretation(reference)
                    if interpretation.measurement != inputs[identity]:
                        raise ValueError(
                            "Derived input interpretation refers to different measurement content"
                        )
                    if interpretation.research_id not in (None, definition.research_id):
                        raise ValueError("Derived input interpretation belongs to another research")
        reference = content_reference(definition)
        self.db.execute(
            "INSERT OR IGNORE INTO measurement_definitions VALUES (?, ?, ?, ?)",
            (reference.id, reference.digest, definition.research_id, _encoded(definition)),
        )
        return reference

    def definition(self, reference: ContentReference) -> MeasurementDefinition:
        row = self.db.execute(
            "SELECT payload FROM measurement_definitions WHERE id=? AND digest=?",
            (reference.id, reference.digest),
        ).fetchone()
        if row is None:
            raise KeyError(f"Measurement content not found: {reference.id}/{reference.digest}")
        value = MeasurementDefinition.model_validate_json(row[0])
        if content_reference(value) != reference:
            raise ValueError("Saved measurement content disagrees with its reference")
        return value

    def _definition_for(self, reference, research_id):
        value = self.definition(reference)
        if value.research_id is not None and value.research_id != research_id:
            raise ValueError("Measurement belongs to another research")
        return value

    def save_interpretation(self, interpretation: Interpretation) -> ContentReference:
        interpretation = Interpretation.model_validate(interpretation.model_dump())
        definition = self._definition_for(interpretation.measurement, interpretation.research_id)
        from grammosaic.data.measurements.semantics import validate_interpretation

        validate_interpretation(definition, interpretation)
        reference = content_reference(interpretation)
        self.db.execute(
            "INSERT OR IGNORE INTO measurement_interpretations VALUES (?, ?, ?, ?)",
            (reference.id, reference.digest, interpretation.research_id, _encoded(interpretation)),
        )
        return reference

    def interpretation(self, reference: ContentReference) -> Interpretation:
        row = self.db.execute(
            "SELECT payload FROM measurement_interpretations WHERE id=? AND digest=?",
            (reference.id, reference.digest),
        ).fetchone()
        if row is None:
            raise KeyError(f"Interpretation content not found: {reference.id}/{reference.digest}")
        value = Interpretation.model_validate_json(row[0])
        if content_reference(value) != reference:
            raise ValueError("Saved interpretation disagrees with its reference")
        return value

    def latest_interpretation(
        self, identity: str, *, research_id: str | None = None
    ) -> Interpretation:
        """Read the latest saved content in one scope; never replace an adopted reference."""
        row = self.db.execute(
            """SELECT digest, payload FROM measurement_interpretations
               WHERE id=? AND research_id IS ? ORDER BY rowid DESC LIMIT 1""",
            (identity, research_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"Interpretation not found in requested scope: {identity}")
        value = Interpretation.model_validate_json(row[1])
        if (
            content_reference(value) != ContentReference(id=identity, digest=row[0])
            or value.research_id != research_id
        ):
            raise ValueError("Saved interpretation disagrees with its reference or scope")
        return value

    def interpretations_for(
        self, measurement: ContentReference, *, research_id: str | None = None
    ) -> list[Interpretation]:
        """Latest content of each identity in exactly the requested definition and scope.

        Research callers explicitly combine shared and local selections; this lookup
        does not replace the references already saved in an adoption.
        """
        self._definition_for(measurement, research_id)
        rows = self.db.execute(
            "SELECT id, digest FROM measurement_interpretations "
            "WHERE research_id IS ? AND json_extract(payload, '$.measurement.id') = ? "
            "AND json_extract(payload, '$.measurement.digest') = ? ORDER BY rowid",
            (research_id, measurement.id, measurement.digest),
        ).fetchall()
        latest = {}
        for identity, digest in rows:
            value = self.interpretation(ContentReference(id=identity, digest=digest))
            if value.measurement == measurement:
                latest[identity] = value
        return list(latest.values())

    def adopt(self, adoption: Adoption) -> ContentReference:
        """Persist an explicit selection. This does not run a transformation or analysis."""
        adoption = Adoption.model_validate(adoption.model_dump())
        from grammosaic.data.measurements.selection import validate_included_codes

        definition = self._definition_for(adoption.measurement, adoption.research_id)
        validate_included_codes(definition, adoption.included_codes)
        for reference in adoption.interpretations:
            interpretation = self.interpretation(reference)
            if interpretation.measurement != adoption.measurement:
                raise ValueError("Adopted interpretation refers to different measurement content")
            if interpretation.research_id not in (None, adoption.research_id):
                raise ValueError("Interpretation belongs to another research")
        # Preserve legacy current rows too, before replacing their only stored copy.
        previous = self.db.execute(
            "SELECT payload FROM measurement_adoptions WHERE research_id=? AND material_id=?",
            (adoption.research_id, adoption.material_id),
        ).fetchone()
        if previous is not None:
            self._save_adoption_content(Adoption.model_validate_json(previous[0]))
        reference = self._save_adoption_content(adoption)
        self._set_current(adoption)
        return reference

    def _set_current(self, adoption: Adoption) -> None:
        self.db.execute(
            """INSERT INTO measurement_adoptions VALUES (?, ?, ?)
               ON CONFLICT(research_id, material_id) DO UPDATE SET payload=excluded.payload""",
            (adoption.research_id, adoption.material_id, _encoded(adoption)),
        )

    def restore_current(
        self, research_id: str, material_id: str, reference: ContentReference | None
    ) -> None:
        """Restore the current selection without modifying any frozen versions."""
        if reference is None:
            self.db.execute(
                "DELETE FROM measurement_adoptions WHERE research_id=? AND material_id=?",
                (research_id, material_id),
            )
        else:
            if reference.id != material_id:
                raise ValueError("Adoption belongs to another material")
            self._set_current(self.adoption_content(research_id, reference))

    def _save_adoption_content(self, adoption: Adoption) -> ContentReference:
        reference = adoption_reference(adoption)
        self.db.execute(
            "INSERT OR IGNORE INTO measurement_adoption_contents VALUES (?, ?, ?, ?)",
            (adoption.research_id, reference.id, reference.digest, _encoded(adoption)),
        )
        return reference

    def adoption_content(self, research_id: str, reference: ContentReference) -> Adoption:
        """Read an immutable adoption in the requested research scope."""
        row = self.db.execute(
            """SELECT payload FROM measurement_adoption_contents
               WHERE research_id=? AND material_id=? AND digest=?""",
            (research_id, reference.id, reference.digest),
        ).fetchone()
        if row is None:
            raise KeyError(f"Adoption content not found in this research: {reference.id}")
        value = Adoption.model_validate_json(row[0])
        if value.research_id != research_id or adoption_reference(value) != reference:
            raise ValueError("Saved adoption disagrees with its reference or research")
        return value

    def adoption(self, research_id: str, material_id: str) -> Adoption:
        row = self.db.execute(
            "SELECT payload FROM measurement_adoptions WHERE research_id=? AND material_id=?",
            (research_id, material_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"Material is not adopted in this research: {material_id}")
        return Adoption.model_validate_json(row[0])

    def freeze_input(
        self, research_id: str, execution_id: str, material_ids: list[str], *, parameters=None
    ) -> ExecutionInput:
        """Save actual selected inputs; a completed calculation must be recorded separately."""
        if len(set(material_ids)) != len(material_ids):
            raise ValueError("Execution materials must be unique")
        value = ExecutionInput(
            research_id=research_id,
            execution_id=execution_id,
            materials=[self.adoption(research_id, identity) for identity in material_ids],
            parameters={} if parameters is None else parameters,
        )
        payload = _encoded(value)
        row = self.db.execute(
            """SELECT payload FROM measurement_execution_inputs
               WHERE research_id=? AND execution_id=?""",
            (research_id, execution_id),
        ).fetchone()
        if row is not None:
            if row[0] != payload:
                raise ValueError("Execution input is fixed; use a new execution identity")
            return value
        self.db.execute(
            "INSERT INTO measurement_execution_inputs VALUES (?, ?, ?)",
            (research_id, execution_id, payload),
        )
        return value

    def execution_input(self, research_id: str, execution_id: str) -> ExecutionInput:
        row = self.db.execute(
            """SELECT payload FROM measurement_execution_inputs
               WHERE research_id=? AND execution_id=?""",
            (research_id, execution_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"Execution input not found in this research: {execution_id}")
        return ExecutionInput.model_validate_json(row[0])
