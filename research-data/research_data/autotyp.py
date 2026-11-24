"""Read AUTOTYP's source language register and geographic reference attributes."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Any

from .access import _TableReader


class AutotypReader(_TableReader):
    """Use source LID identities; Glottocodes never collapse Register objects."""

    def languages(
        self,
        language_ids: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Read convenient attributes; use table('register') for every source field."""
        filters = (
            {}
            if language_ids is None
            else {
                "language_id": [language_ids]
                if isinstance(language_ids, str)
                else list(language_ids)
            }
        )
        return self.table("languages", columns, filters)

    def areas(self) -> list[dict[str, Any]]:
        """Read the published Area labels and definitions in original order."""
        return list(self.table("areas"))

    def area_reference_points(self) -> Iterator[dict[str, Any]]:
        """Yield Register objects with both coordinates and a published Area.

        Preserve coincident coordinates and distinct LIDs. These are source points,
        not centroids, inferred boundaries, or assignments to other databases.
        """
        for row in self.languages():
            if (
                row["area"] is not None
                and row["latitude"] is not None
                and row["longitude"] is not None
            ):
                yield row
