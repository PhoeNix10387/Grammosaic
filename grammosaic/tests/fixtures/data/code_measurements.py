"""Shared synthetic declarations and frozen populations for code measurements."""

import hashlib

from grammosaic.data.exploration.code_measurements import (
    FrozenCodePopulation,
    build_code_measurement,
)


def declaration(population, input_variable_ids=None, **updates):
    ids = input_variable_ids or ["grambank:Y1"]
    data = dict(
        inputs=[{"file": "materials.json", "variable_ids": ids}],
        anchor={"file": "materials.json", "variable_id": ids[0]},
        name="New measurement",
        description="A declared measurement",
        declared_type="continuous",
        values=[
            dict(object_key=k, value=i)
            for i, k in enumerate(dict.fromkeys(r.object_key for r in population.observations))
        ],
    )
    return data | updates


def build(data, population):
    return build_code_measurement(
        data,
        {"materials.json": frozen(population)},
        variable_id="derived:test",
        run_id="run1",
        artifact_name="values.json",
        artifact_sha256="a" * 64,
    )


def frozen(population, kind="materials"):
    return FrozenCodePopulation(
        population,
        kind,
        hashlib.sha256(population.model_dump_json().encode()).hexdigest(),
    )


