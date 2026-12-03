"""Comparison of previously checked binary language-level LOO results."""

from research_methods.comparison import paired_elpd_difference as _paired
from research_methods.comparison import same_observations as same_observations


def paired_elpd_difference(old_points, new_points):
    old_points, new_points = list(old_points), list(new_points)
    for item in (*old_points, *new_points):
        if (item.y if hasattr(item, "y") else item["y"]) not in (0, 1):
            raise ValueError("Binary language LOO requires a coded binary outcome")
    task = "binary-language-loo"
    return _paired(
        old_points,
        new_points,
        old_task=task,
        new_task=task,
        key="language_object_key",
        observation_unit="language",
    )
