"""Shared synthetic fixtures; no scientific recomputation."""

from tests.fixtures.workspace import op


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def adopt(f, variable):
    state = ok(
        f.a.post(
            f.root + "/bag",
            json={"variables": [{"id": variable, "sha256": f.variables.cards[variable]["sha256"]}]},
        )
    )
    return next(m for m in state["materials"] if m["measurement"]["id"] == variable)


def scope(f, material, selected, **options):
    return ok(
        f.a.post(
            f.root + "/materials/scope",
            json=op(material_ids=[material["id"]], scope=selected, **options),
        )
    )["materials"][0]


def duplicate(f, material):
    return scope(f, material, material["scope"], save_as_new=True)


def read(f, materials, **options):
    return ok(
        f.a.post(
            f.root + "/exploration/read",
            json={"variables": [m["id"] for m in materials], **options},
        )
    )


def unknown_present(f, material):
    url = f.root + "/materials/" + material["id"] + "/interpretation"
    before = ok(f.a.get(url))
    ok(
        f.a.put(
            url,
            json={
                "measurement": before["measurement_ref"],
                "expected_interpretations": before["interpretation_refs"],
                "statement": "The present category is unknown for this research use",
                "basis": "Synthetic expert assessment",
                "category_rules": [
                    {
                        "code": "Y1-1",
                        "semantic": "unknown",
                        "support": "project_interpreted",
                        "basis": "Synthetic assessment",
                    }
                ],
            },
        )
    )
