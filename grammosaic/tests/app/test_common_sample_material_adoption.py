"""Common-sample preparation follows the plans' exact adopted materials."""

from copy import deepcopy

import pytest

from grammosaic.app.relationships.comparison import StartCommonSample, start_common_sample
from grammosaic.errors import ConflictError
from grammosaic.research.objects import WorkspacePlan
from tests.fixtures.measurements import adopt_frozen_materials, definition, source_materials
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


@pytest.mark.parametrize("different_adoption", [False, True, "stale"])
def test_comparison_keeps_exact_plan_material_amid_other_adoptions(
    clients, monkeypatch, different_adoption
):
    client, _, _ = clients
    research = create(client)
    service = client.app.state.relationships.research
    owner = client.get("/api/auth/me").json()["id"]
    identity = "synthetic:y"
    from grammosaic.data.measurements.semantics import default_interpretation

    with service.database.session() as session:
        record = service.owned(session, owner, research["id"])
        original = source_materials(session, record, [identity], y_id=identity)[0]
        alternative = {**deepcopy(original), "id": "other-reading"}
        source = definition(identity)
        adopt_frozen_materials(
            session,
            record,
            [alternative],
            {identity: source},
            {identity: [default_interpretation(source)]},
        )
        plans = [
            WorkspacePlan(
                id="plan-" + str(index),
                title="Explicit adoption",
                version=1,
                scope={},
                variables=[alternative if index and different_adoption is True else original],
                definition={
                    "y_id": identity,
                    "y_codes": {"a": 0, "b": 1},
                    "intercept_prior": {"center": 0, "sd": 1.5},
                    "parameters": {"phylogeny": None, "spatial": None},
                },
            ).model_dump(mode="json")
            for index in range(2)
        ]
        if different_adoption == "stale":
            original = {**original, "scope": {**original["scope"], "family_roots": ["lang0001"]}}
        record.payload = {**record.payload, "materials": [original, alternative], "plans": plans}
        session.commit()

    class ExactPreparationSelected(Exception):
        pass

    def prepare(session, owner, research_id, command):
        assert command.variables == [identity]
        assert command.material_ids == [original["id"]]
        raise ExactPreparationSelected

    monkeypatch.setattr(service.preparations, "create_in_session", prepare)
    command = StartCommonSample(
        **op(
            plans=[
                {"plan_id": "plan-0", "expected_version": 1},
                {"plan_id": "plan-1", "expected_version": 1},
            ],
        )
    )
    if different_adoption == "stale":
        with pytest.raises(ConflictError, match="材料采用已改变"):
            start_common_sample(service, owner, research["id"], command)
    elif different_adoption:
        with pytest.raises(ConflictError, match="同一材料解释和范围"):
            start_common_sample(service, owner, research["id"], command)
    else:
        with pytest.raises(ExactPreparationSelected):
            start_common_sample(service, owner, research["id"], command)
