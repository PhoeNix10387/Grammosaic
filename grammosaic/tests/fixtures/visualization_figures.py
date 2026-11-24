"""Shared synthetic fixtures; no scientific recomputation."""

import pytest

from grammosaic.data.exploration import explore_data
from grammosaic.research.materials import material_for
from grammosaic.research.visualizations import Visualization


@pytest.fixture
def value(exploration):
    identities = ["dplace:X1", "grambank:Y1"]
    materials = [
        material_for(
            dict(
                measurement=dict(id=identity, sha256="fixture"),
                name=identity,
                scope=dict(kind="society" if identity.startswith("dplace:") else "language"),
            )
        )
        for identity in identities
    ]
    data = explore_data(
        *exploration, dict(variables=identities, sample_variables=identities), full_population=True
    )
    return Visualization.model_validate(
        dict(
            id="saved-view",
            research_id="research",
            created_at="2026-10-23T00:00:00Z",
            title="Original coverage <&>",
            material_ids=[m["id"] for m in materials],
            view="linked",
            color_variable_id=None,
            replaces=None,
            materials=materials,
            data=data,
        )
    )
