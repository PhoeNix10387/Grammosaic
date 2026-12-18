"""Read the exact input mounted from derived or uploaded observations."""

import json

from grammosaic.data.measurements.models import ContentReference
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from grammosaic.research.measurement_interpretations import store_for


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def mount(f, request, name):
    dest = f.config.runtime_root / name
    item = CommonSampleInput(**request)
    (mounted,) = resolve_files(f.service, f.owner, f.research["id"], [item], dest)
    raw = (dest / item.name).read_bytes()
    result = json.loads(raw)
    assert mounted.rows == len(result["members"])
    return result


def freeze_input(f, response, predictor):
    materials = [response, predictor]
    url = f.root + "/samples/form"
    formed = ok(
        f.a.post(
            url,
            json={
                "mode": "freeze",
                "uses": [
                    {
                        "label": "Synthetic input",
                        "material_ids": [m["id"] for m in materials],
                        "outcome_id": response["id"],
                    }
                ],
            },
        )
    )
    f.sample_request = formed["joint"]["mount"]
    f.sample = sample = mount(f, f.sample_request, "input")
    assert sample["sample_ref"] == formed["joint"]["sample_ref"]
    assert set(sample["columns"]) == {m["id"] for m in materials}
    with f.service.database.session() as session:
        store = store_for(session)
        for material in materials:
            column = sample["columns"][material["id"]]
            assert column["adoption"] == material["adoption"]
            adopted = store.adoption_content(
                f.research["id"], ContentReference.model_validate(column["adoption"])
            )
            assert adopted.material_id == material["id"]
            reading = ok(f.a.get(f.root + "/materials/" + material["id"] + "/interpretation"))
            assert column["definition"] == reading["measurement_ref"]
            assert column["interpretations"] == reading["interpretation_refs"]
    return sample["members"]


def assert_frozen(f):
    assert mount(f, f.sample_request, "reopen") == f.sample
