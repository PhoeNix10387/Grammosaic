"""Dedicated view CAS for validated original reading and return positions."""

import hashlib
import json

from sqlalchemy import text

from grammosaic.errors import ConflictError
from grammosaic.research.workbench.continuity import (
    ContinuityOut,
    ResearchContinuity,
)
from grammosaic.storage.workspace import (
    ReceiptRecord,
)


class ContinuityService:
    def __init__(self, research, navigation):
        self.research = research
        self.database = research.database
        self.navigation = navigation

    def validate(self, session, owner, research_id, value):
        research = self.research.owned(session, owner, research_id)
        for position in (value.reading, value.return_to):
            if position:
                self.navigation.validate_position(session, owner, research_id, position)
        return research

    def output(self, session, research, value):
        return ContinuityOut(
            research_id=research.id,
            view_version=research.view_version,
            value=value,
        ).model_dump(mode="json")

    def read(self, owner, research_id):
        with self.database.session() as session:
            research = self.research.owned(session, owner, research_id)
            value = ResearchContinuity.model_validate(research.view.get("continuity") or {})
            # Preserve the same stored positions even if research choices have changed.
            return self.output(session, research, value)

    def save(self, owner, research_id, command):
        body = command.model_dump(mode="json")
        digest = hashlib.sha256(
            json.dumps(["continuity", research_id, body], sort_keys=True).encode()
        ).hexdigest()
        with self.database.session() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            research = self.research.owned(session, owner, research_id)
            receipt = session.get(ReceiptRecord, (owner, command.operation_id))
            if receipt:
                if receipt.request_hash != digest:
                    raise ConflictError("Operation ID reused with different content")
                return receipt.result
            if research.view_version != command.expected_view_version:
                raise ConflictError("View version changed; important state was not overwritten")
            self.validate(
                session,
                owner,
                research_id,
                command.continuity,
            )
            research.view = {**research.view, "continuity": body["continuity"]}
            research.view_version += 1
            result = self.output(session, research, command.continuity)
            session.add(
                ReceiptRecord(
                    owner_id=owner,
                    operation_id=command.operation_id,
                    request_hash=digest,
                    result=result,
                )
            )
            session.commit()
            return result
