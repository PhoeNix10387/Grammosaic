"""A working draft, adopted readings and actual analyses change independently."""

from tests.fixtures.data.code_foundation import code_foundation as code_foundation
from tests.fixtures.parallel_materials import adopt, ok
from tests.fixtures.research_journey import journey as journey
from tests.fixtures.workspace import op


def test_processing_draft_is_private_and_discard_preserves_materials_and_analysis(journey):
    f, root = journey, journey.root
    analysis = ok(f.a.post(root + "/analyses", json=op(title="Existing work")))
    material = adopt(f, "dplace:X1")
    page = {
        "id": "working",
        "mode": "transform",
        "title": "Trial",
        "material_ids": [material["id"]],
        "draft": {"input_materials": [material]},
    }
    url = root + "/processing-drafts"
    saved = ok(f.a.put(url, json=op(page=page)))["page"]
    assert f.b.put(url, json=op(page=saved, discard=True)).status_code == 404
    assert f.a.put(url, json=op(page=page, discard=True)).status_code == 409
    assert ok(f.a.get(root))["processing_drafts"] == [saved]
    ok(f.a.put(url, json=op(page=saved, discard=True)))
    current = ok(f.a.get(root))
    assert current["processing_drafts"] == []
    assert current["analyses"] == [analysis]
    assert current["materials"] == [material]


def test_transform_preserves_drafts_and_analysis_and_can_be_reopened(journey, monkeypatch):
    from grammosaic.data.exploration.transforms import execute_transform

    f, root = journey, journey.root
    material = adopt(f, "dplace:X1")
    analysis = ok(f.a.post(root + "/analyses", json=op(title="Existing work")))
    calls = []

    def process(*args, **kwargs):
        calls.append(1)
        return execute_transform(*args, **kwargs)

    monkeypatch.setattr("grammosaic.data.exploration.transforms.execute_transform", process)
    command = op(
        input_variable_ids=[material["id"]],
        method={"kind": "affine", "multiplier": 0.1, "unit": "tens"},
    )
    response = f.a.post(root + "/materials/transform", json=command)
    assert response.status_code == 200, response.text
    result = response.json()
    product = result["product"]
    identifier = product["measurement"]["id"]
    study = f.a.get(root).json()
    assert result["material"] in study["materials"]
    assert study["analyses"] == [analysis]
    assert f.a.post(root + "/materials/transform", json=command).json() == result
    assert len(calls) == 1
    read = f.a.get(root + "/transforms/" + identifier)
    assert read.status_code == 200, read.text
    assert read.json()["fixed_parameters"] == product["fixed_parameters"]
    assert f.a.get(root + "/transforms/" + identifier).json() == read.json()
    assert f.b.get(root + "/transforms/" + identifier).status_code == 404
    assert f.a.get(root).json()["products"] == [product]

    def edit_while_processing(*args, **kwargs):
        page = {
            "id": "other-draft",
            "title": "Other draft",
            "material_ids": [material["id"]],
            "mode": "transform",
            "draft": {"editor": "incomplete"},
        }
        changed = f.a.put(root + "/processing-drafts", json=op(page=page))
        assert changed.status_code == 200, changed.text
        return process(*args, **kwargs)

    monkeypatch.setattr(
        "grammosaic.data.exploration.transforms.execute_transform", edit_while_processing
    )
    response = f.a.post(
        root + "/materials/transform",
        json=op(**{key: value for key, value in command.items() if key != "operation_id"}),
    )
    assert response.status_code == 200, response.text
    later = f.a.get(root).json()
    assert len(later["products"]) == 2
    assert later["processing_drafts"][0]["draft"]["editor"] == "incomplete"
    assert later["analyses"] == [analysis]
