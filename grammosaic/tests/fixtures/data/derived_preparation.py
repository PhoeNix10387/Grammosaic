"""Synthetic original sources for the relationship lifecycle; no research data."""

from types import SimpleNamespace as NS

import pytest

from tests.fixtures.data.preparation import entity, minimal_glottolog, observation, society


@pytest.fixture
def derived_preparation(sources, tmp_path, request):
    from grammosaic.data.sources.read_assets import ReadAssets
    from tests.fixtures.data.legacy_read_assets import build_read_assets
    from grammosaic.data.variables.catalog import VariableCatalog

    root, write = sources
    environmental = getattr(request, "param", None) == "environmental"
    ecology = ["Eco1", "Eco2"] if environmental else []
    write(
        "grambank",
        ["Y1"],
        [observation(f"y{i}", "Y1", f"l{i}", str(i % 2), code=f"Y1-{i % 2}") for i in range(1, 5)],
        [entity(f"l{i}", f"lang{i:04d}", Latitude=i, Longitude=i) for i in range(1, 5)],
        codes=[
            {
                "ID": f"Y1-{i}",
                "measure": "Y1",
                "Name": "Absent" if i == 0 else "Present",
                "Description": "Absent" if i == 0 else "Present",
            }
            for i in range(2)
        ],
    )
    write(
        "dplace",
        ["X1", "X2", "Xcat", *ecology],
        [
            observation("x1", "X1", "s1", "12.5"),
            observation("x2", "X2", "s2", "0"),
            *[observation(f"x{i}", "X1", f"s{i}", str(i)) for i in range(3, 6)],
            observation("c6", "Xcat", "s6", "2", code="cat-2"),
            *[
                observation(f"c{i}", "Xcat", f"s{i}", str(i % 3), code=f"cat-{i % 3}")
                for i in range(1, 6)
            ],
            *[
                observation(f"{name}:{i}", name, f"s{i}", str(value))
                for name, values in zip(ecology, [[1, 2, 4, 8], [7, 3, 5, 2]], strict=False)
                for i, value in zip([1, 3, 4, 6], values, strict=True)
            ],
        ],
        [society(f"s{i}", f"lang{max(1, i - 1):04d}", Latitude=i, Longitude=i) for i in range(1, 6)]
        + [society("s6", "lang0001", collection="other", Latitude=1, Longitude=1)],
        parameter_extra={
            "X1": {"type": "continuous", "Contribution_ID": "sample"},
            "X2": {"type": "continuous", "Contribution_ID": "sample"},
            "Xcat": {"type": "nominal"},
            **{
                name: {"type": "continuous", "Contribution_ID": "measurement:" + name}
                for name in ecology
            },
        },
        codes=[{"ID": f"cat-{i}", "measure": "Xcat", "Name": f"category {i}"} for i in range(3)],
    )
    minimal_glottolog(root, [f"lang{i:04d}" for i in range(1, 5)])
    import json
    import sqlite3

    from grammosaic.data.sources.database import SourceDatabase

    for database, identifiers in (
        ("grambank", ["grambank:Y1"]),
        ("dplace", ["dplace:X1", "dplace:X2", "dplace:Xcat", *["dplace:" + v for v in ecology]]),
    ):
        db = SourceDatabase(root / "databases/prepared" / database)
        cards = db.variables(identifiers)
        with sqlite3.connect(db.path) as connection:
            connection.executemany(
                "INSERT INTO cards VALUES (?,?)",
                [(card.id, json.dumps(card.source_metadata)) for card in cards],
            )
    build_read_assets(root, tmp_path / "read-assets")
    assets = ReadAssets(tmp_path / "read-assets")
    variable_catalog = VariableCatalog(root / "databases/prepared")
    population, matching = assets.matching_profile("grambank", "sample")
    objects = {}
    for role, members in (("language", population.languages), ("society", population.societies)):
        for obj in members:
            objects[obj.object_key] = dict(
                name=obj.object_id,
                object_id=obj.object_id,
                object_role=role,
                society_collection_id="sample" if role == "society" else None,
                analysis_point={
                    "state": "valid",
                    "latitude": obj.latitude,
                    "longitude": obj.longitude,
                },
                classification={"language_classification_root_code": "F"},
                phylogeny={"reference_id": obj.endpoint.glottocode if obj.endpoint else None},
                area={"area": "A"},
                glottocode=obj.endpoint.glottocode if obj.endpoint else None,
            )
    catalog = NS(
        id="derived-test-catalog",
        check=lambda: None,
        select=lambda keys: {k: objects[k] for k in keys},
        header={
            "id": "derived-test-catalog",
            "sources": {k: v.model_dump(mode="json") for k, v in population.sources.items()},
            "references": [],
            "bindings": {},
        },
    )
    return assets, variable_catalog, catalog
