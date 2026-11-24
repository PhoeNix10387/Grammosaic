"""Actual frozen source observations and adopted context used by the current model."""

from grammosaic.data.samples.adopted_context import adopted_coordinates
from grammosaic.data.samples.measurement_metadata import category_metadata


def _codes(variable):
    codes = category_metadata(variable.description, variable.interpretations)
    if not codes or len({c["code_id"] for c in codes}) != len(codes):
        raise ValueError("unsupported_variable: unique source category codes required")
    return codes


class SupportFailure(ValueError):
    """Stable domain reason and the actual inspected range; never a backend exception dump."""

    def __init__(
        self, code, message, *, stage, completed, scanned, total, targets=(), partial=None
    ):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.stage = code, message, stage
        self.completed, self.scanned, self.total = list(completed), scanned, total
        self.targets, self.partial = list(targets), partial


def adopted_context(language, society, fail, *, language_key, society_key):
    """Shared required adopted society geography and language genealogy check."""
    coordinates = adopted_coordinates(language, society)
    if coordinates is None:
        fail(
            "required_context_unavailable",
            "Required adopted society point/phylogeny unavailable",
            targets=[{"object_key": language_key}, {"object_key": society_key}],
        )
    return coordinates
