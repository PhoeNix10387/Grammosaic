"""Question-specific uses of originals that need no analysis or assistant finding."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import RecordTarget

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DirectOriginal(RecordTarget):
    kind: Literal[
        "common_sample", "upload", "observation", "passage", "knowledge",
        "measurement", "input", "code",
    ]


class QuestionEvidence(Model):
    target: DirectOriginal
    purpose: Text
    role: Literal["support", "check", "limit", "reference", "challenge", "subject"] | None = None
    title: Text | None = Field(default=None, exclude_if=lambda v: v is None)


def validate_evidence_uses(service, record, uses, previous):
    """Resolve only new locations. An unavailable original can still be unlinked."""
    from grammosaic.research.evidence_trace import read_original

    known = {use.target.location_key() for use in previous or ()}
    roles = set()
    for use in uses or ():
        target = use.target
        address = target.location_key()
        if address not in known:
            trace = read_original(service, record.owner_id, record.id, target)
            use.target = DirectOriginal.model_validate(trace.target.model_dump())
            if not use.title:
                use.title = trace.title or None
            address = use.target.location_key()
            known.add(address)
        identity = address, use.role
        if identity in roles:
            raise InvalidInputError("这份原件已经用于本题的相同用途。可以修改原有说明。")
        roles.add(identity)
