"""Validate selectors on the frozen frame before intersection, inversion or pagination."""

import pytest
from pydantic import ValidationError

from grammosaic.data.observation_units import LANGUAGE as LANGUAGE_UNIT
from grammosaic.errors import InvalidInputError
from grammosaic.research.sample_diagnosis import _check_columns, diagnose_sample
from grammosaic.research.sample_filters import AuditPosition, AuditQuery
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import saved_sample

LANGUAGE, SOCIETY = "grambank:GB059", "dplace:EA066"


@pytest.fixture(scope="module")
def paired(foundation_app):
    service, owner, study, ref = saved_sample(foundation_app, [LANGUAGE, SOCIETY])

    def diagnose(**criteria):
        return diagnose_sample(
            service,
            owner,
            study,
            AuditQuery(
                sample_ref=ref, view="members", limit=1000, audit={"base": "joint", **criteria}
            ),
        )

    def request(path, **body):
        return foundation_app[0].post(
            f"/api/researches/{study}/samples/{path}", json={"sample_ref": ref, **body}
        )

    return diagnose, request


def test_invalid_filters_cannot_expand_a_complement(paired):
    diagnose, request = paired
    first = diagnose()["rows"][0]
    for criteria, expected in [
        (dict(lineage="typo"), "lineage"),
        (dict(members=["typo"], site_indices=[]), "members"),
        (dict(members=[first["id"], "typo"], site_indices=[first["site_index"]]), "members"),
        (dict(members=[first["id"]], site_indices=[first["site_index"], 999999]), "position"),
        (dict(by=["language_key"], group=["typo"]), "language_key"),
        (dict(by=["wals_family"], group=[None]), "wals_family"),
        (dict(pattern={"connection": "single", "unavailable": []}), "connection"),
        (
            dict(pattern={"connection": "language_without_society", "unavailable": [SOCIETY]}),
            "present endpoint",
        ),
        (dict(codes=[dict(column_id=LANGUAGE, codes=["GB059-1", "typo"])]), "typo"),
    ]:
        response = request("diagnose", audit={"base": "joint", "complement": True, **criteria})
        assert response.status_code == 400, criteria
        assert expected in response.text
    with pytest.raises(InvalidInputError, match="lineage"):
        diagnose(lineage="")


def test_valid_selectors_can_have_an_empty_intersection(paired):
    diagnose, request = paired
    present = [dict(column_id=LANGUAGE, codes=["GB059-1"])]
    observed = diagnose(codes=present)
    other = diagnose(codes=present, complement=True)
    assert observed["total"] == other["matched_before_complement"] == 290
    assert other["total"] == 321
    left, right = observed["rows"][-1], other["rows"][-1]
    positive = request(
        "diagnose",
        audit={"base": "joint", "members": [left["id"]], "site_indices": [left["site_index"]]},
        view="members",
        limit=1,
    )
    positive.raise_for_status()
    assert [r["id"] for r in positive.json()["rows"]] == [left["id"]]
    for selection in [
        dict(members=[left["id"]], site_indices=[right["site_index"]]),
        dict(members=[left["id"]], site_indices=[]),
        dict(
            members=[right["id"]],
            site_indices=[right["site_index"]],
            lineage=right["glottocode"],
            by=["language_key"],
            group=[right["language_key"]],
        ),
    ]:
        assert diagnose(base_codes=present, **selection)["total"] == 0
        inverted = diagnose(base_codes=present, complement=True, **selection)
        assert inverted["matched_before_complement"] == 0
        assert [r["id"] for r in inverted["rows"]] == [r["id"] for r in observed["rows"]]


def test_table_axes_only_apply_to_tables_and_cell_members(paired):
    _, request = paired
    axes = [SOCIETY, LANGUAGE]
    for view in ("members", "overview", "formation", "levels", "observations", "relationships"):
        for columns in (axes, ["bad", "worse"]):
            response = request("read", view=view, column_ids=columns)
            assert response.status_code == 422
            assert "column_ids" in response.text
    table = request("read", view="table", column_ids=axes)
    table.raise_for_status()
    assert table.json()["table"]["axes"] == axes
    cell = next(c for c in table.json()["table"]["cells"] if c["members"])
    members = request(
        "read", view="members", column_ids=axes, cell=[cell["row"], cell["column"]], limit=1000
    )
    members.raise_for_status()
    assert len(members.json()["members"]) == cell["members"]


def test_a_boolean_is_not_a_site_position():
    with pytest.raises(ValidationError):
        AuditPosition(site_indices=[True])


def test_repeated_dimensions_or_unavailable_columns_cannot_create_false_empty_sets():
    with pytest.raises(ValidationError, match="grouping dimension"):
        AuditPosition(by=["language_key", "language_key"], group=["x", "y"])
    with pytest.raises(ValidationError, match="unavailable column"):
        AuditPosition(pattern={"connection": "connected", "unavailable": ["x", "x"]})


def test_category_filters_use_the_codebook_or_usable_frozen_observations():
    columns = {
        "x": dict(kind="nominal", categories={}, unit=LANGUAGE_UNIT),
        "y": dict(
            kind="nominal", categories={"unused": "No current observations"}, unit=LANGUAGE_UNIT
        ),
    }
    endpoints = {
        "x": {"a": {"records": [dict(status="usable", value=0), dict(status="unknown", value=2)]}},
        "y": {},
    }
    valid = AuditPosition(
        base_codes=[dict(column_id="x", codes=["0"])],
        codes=[dict(column_id="y", codes=["unused"])],
    )
    _check_columns(valid, columns, endpoints)
    for args in [
        dict(codes=[dict(column_id="x", codes=["2"])]),
        dict(base_codes=[dict(column_id="x", codes=["2"])]),
        dict(contrast=dict(column_id="x", codes=["0", "2"])),
        dict(condition=dict(target="y", indicator="x", supporting_codes=["2"], basis="Test")),
    ]:
        with pytest.raises(InvalidInputError, match="Unknown code"):
            _check_columns(AuditPosition(**args), columns, endpoints)
    columns["x"]["kind"] = "continuous"
    with pytest.raises(InvalidInputError, match="continuous"):
        _check_columns(valid, columns, endpoints)
