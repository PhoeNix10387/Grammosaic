"""Reviewed D-PLACE category declarations from CLDF codes.csv (v3.3.0).

Use code IDs and wording for review. The reader attaches the matching record's
source location in the selected edition, since ordinal positions can change.
"""

from dataclasses import dataclass

from grammosaic.data.measurements.models import Semantic


@dataclass(frozen=True)
class _Declaration:
    codes: tuple[str, ...]
    semantic: Semantic
    name: str
    description: str | None = None  # Omit when the description repeats the name.
    unresolved_information: str | None = None


_REVIEWED = (
    # Land outcomes in internal and external warfare.
    _Declaration(
        ("SCCS1655-99", "SCCS1656-99"),
        "not_applicable",
        "Not applicable (there is no or rare warfare of this type)",
        unresolved_information="This code does not distinguish no warfare from rare warfare.",
    ),
    # Nonland resources.
    _Declaration(
        ("SCCS1658-99", "SCCS1659-99"),
        "not_applicable",
        "Not applicable (there is no warfare of this type) (code 9)",
    ),
    # Retain the spelling of the unresolved ratings for nonland resources.
    _Declaration(("SCCS1655-0", "SCCS1656-0"), "uncertain", "No resolved rating (original code 0)"),
    _Declaration(("SCCS1658-0", "SCCS1659-0"), "uncertain", "No resolved rating (roiginal code 0)"),
    _Declaration(
        ("SCCS1655-88", "SCCS1656-88", "SCCS1658-88", "SCCS1659-88"),
        "unknown",
        "Don't know (original code 8)",
    ),
    # Bridewealth.
    _Declaration(
        ("SCCS1195-4",),
        "not_applicable",
        "not applicable: sister exchange",
        "Not Applicable: sister exchange",
    ),
    # Dominant mode of subsistence.
    _Declaration(
        ("EA042-NA", "SCCS246-NA"),
        "source_missing",
        "Missing for at least 1 activity",
        "Missing data for at least one subsistence activity",
    ),
)

DPLACE_DECLARATIONS = {code: item for item in _REVIEWED for code in item.codes}
