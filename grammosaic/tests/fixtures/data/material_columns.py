"""Shared synthetic parallel-column constructor."""

from grammosaic.data.exploration import ExplorationQuery, explore_data


def _columns(exploration):
    population = explore_data(*exploration, {"variables": ["grambank:Y1"]})
    original = population.variables[0]
    columns = [original.model_copy(update={"column_id": key}) for key in ("reading:a", "reading:b")]
    rows = [
        o.model_copy(update={"column_id": c.column_id})
        for c in columns
        for o in population.observations
    ]
    query = ExplorationQuery(
        variables=[original.variable_id], column_ids=[c.column_id for c in columns]
    )
    return columns, rows, query
