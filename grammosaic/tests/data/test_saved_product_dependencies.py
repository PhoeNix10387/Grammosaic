"""Selected saved products load only their research-owned frozen dependency closure."""

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from grammosaic.data.exploration.reader import read_observations
from grammosaic.data.exploration.transforms import execute_transform
from grammosaic.data.measurements.derived import product_dependencies
from grammosaic.research.measurement_interpretations import product_reading
from grammosaic.research.transforms import saved_products
from grammosaic.storage.workspace import TransformRow
from tests.fixtures.data.exploration import exploration as exploration


@pytest.mark.parametrize("foreign_parent", [False, True])
def test_selected_chain_loads_exact_local_closure(exploration, tmp_path, foreign_parent):
    assets, catalog = exploration
    products = {}
    source = "dplace:X1"
    for identity in ("derived:a", "derived:b", "derived:c"):
        products[identity] = execute_transform(
            assets,
            catalog,
            {
                "input_variable_ids": [source],
                "output_variable_id": identity,
                "method": {"kind": "affine", "offset": 1, "unit": "score"},
            },
            products=products,
        )
        source = identity
    engine = create_engine("sqlite:///" + str(tmp_path / "products.sqlite"))
    TransformRow.__table__.create(engine)
    queries = []
    event.listen(engine, "before_cursor_execute", lambda c, u, sql, *a: queries.append(sql))
    with Session(engine) as session:
        for identity, product in products.items():
            session.add(
                TransformRow(
                    variable_id=identity,
                    research_id="other" if foreign_parent and identity == "derived:a" else "study",
                    payload=product.model_dump(mode="json"),
                )
            )
        # Unrelated payloads must never enter validation or force a whole-study scan.
        session.add(TransformRow(variable_id="derived:unrelated", research_id="study", payload={}))
        session.commit()
        queries.clear()
        original, = read_observations(assets, catalog, {"variables": ["dplace:X1"]}).variables
        assert saved_products(session, "study", [({"id": "material:x"}, original)]) == {}
        assert not queries
        root = product_reading(products["derived:c"])
        selected = saved_products(session, "study", [({"id": "material:c"}, root)])
        assert set(selected) == {"derived:b", "derived:c"} | (
            set() if foreign_parent else {"derived:a"}
        )
        assert len(queries) == 3
        assert all("variable_id IN" in sql and "research_id =" in sql for sql in queries)
        if foreign_parent:
            with pytest.raises(ValueError, match="unavailable: derived:a"):
                product_dependencies(selected["derived:c"], selected)
        else:
            assert set(product_dependencies(selected["derived:c"], selected)) == set(products)
            actual = read_observations(
                assets, catalog, {"variables": ["derived:c"]}, products=selected
            )
            assert [r.value for r in actual.observations] == [15.5, None, None]
        assert saved_products(session, "study", []) == {}
    engine.dispose()
