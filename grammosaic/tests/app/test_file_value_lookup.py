"""A lookup names exact source values without assigning those values a unique identity."""

import csv

import pytest

from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.files import read_content
from tests.fixtures.knowledge import new_study, ok, upload
from tests.fixtures.knowledge import study as study


def lookup(study, item, values, column="id", **kwargs):
    return read_content(
        study.service,
        study.owner,
        study.id,
        item["id"],
        expected_sha256=item["sha256"],
        lookup_column=column,
        lookup_values=values,
        **kwargs,
    )


def test_exact_lookup_pages_logical_records_and_returns_every_occurrence(study):
    item = upload(study, 'id,note\n001,"two\nlines"\n1,no\nx,a\n001,b\n003,c\n001,d\n')
    # The query's value order and repeated key do not order or multiply the source rows.
    query = ["003", "001", "missing", "001"]
    first = lookup(study, item, query, limit=2)
    assert first["rows"] == [["001", "two\nlines"], ["001", "b"]]
    assert first["row_numbers"] == first["source"]["row_citation"]["rows"] == [2, 5]
    assert first["total_rows"] == 4 and first["next_offset"] == 2
    assert first["lookup"] == {
        "column": "id",
        "counts": {"003": 1, "001": 3, "missing": 0},
        "source_rows": 6,
        "missing_cells": 0,
    }
    last = lookup(study, item, query, offset=first["next_offset"], limit=2)
    assert last["rows"] == [["003", "c"], ["001", "d"]]
    assert last["row_numbers"] == [6, 7]
    assert last["lookup"] == first["lookup"] and last["next_offset"] is None
    assert last["source"]["count"] == 2 and last["source"]["sha256"] == item["sha256"]
    empty = lookup(study, item, query, offset=4)
    assert not empty["rows"] and empty["lookup"] == first["lookup"]
    absent = lookup(study, item, ["002"])
    assert not absent["row_numbers"] and absent["total_rows"] == 0
    assert absent["lookup"]["counts"] == {"002": 0}

    # A citation into this filtered page still opens the original raw cell.
    raw = {"tool": "research.files", "data": {"value": last}}
    (target,) = cited_objects(raw, "/data/value/rows/1/1", for_write=True)
    assert target.row_indices == [5] and target.column == "note"
    assert target.id == item["id"] and target.version == item["sha256"]
    trace = ok(study.a.post(study.root + "/evidence/trace", json=target.model_dump()))
    assert trace["original"]["table"]["rows"] == [["001", "d"]]


def test_lookup_scans_beyond_the_largest_preview_but_only_returns_the_requested_page(study):
    item = upload(study, "id,x\n" + "".join(f"{i % 2},{i}\n" for i in range(405)))
    first = lookup(study, item, ["1"], limit=200)
    assert len(first["rows"]) == first["next_offset"] == 200
    assert first["lookup"]["counts"] == {"1": 202}
    last = lookup(study, item, ["1"], offset=first["next_offset"])
    assert last["row_numbers"] == [403, 405]
    assert last["rows"] == [["1", "401"], ["1", "403"]]
    assert last["next_offset"] is None


def test_lookup_distinguishes_empty_cell_missing_cell_and_literal_text(study):
    text = "语名\tid\t值\n甲\t\t1\n乙\n\n丙\t \t2\n丁\tNA\n戊\tna\t3\textra\n己\t0\t4\n"
    item = upload(study, text.encode("utf-16"), "源.tab")
    hit = lookup(study, item, ["", " ", "NA", "0", "00"])
    assert hit["format"] == "tsv"
    assert hit["lookup"] == {
        "column": "id",
        "counts": {"": 1, " ": 1, "NA": 1, "0": 1, "00": 0},
        "source_rows": 7,
        "missing_cells": 2,
    }
    assert hit["row_numbers"] == [2, 5, 6, 8]
    assert hit["rows"] == [["甲", "", "1"], ["丙", " ", "2"], ["丁", "NA"], ["己", "0", "4"]]
    assert lookup(study, item, ["na"])["rows"] == [["戊", "na", "3", "extra"]]


def test_lookup_obeys_owned_version_even_with_identical_name(study):
    first = upload(study, "id,x\n3,A\n1,B\n")
    second = upload(study, "id,x\n1,B\n3,A\n")
    assert lookup(study, first, ["1"])["row_numbers"] == [3]
    assert lookup(study, second, ["1"])["row_numbers"] == [2]
    with pytest.raises(ConflictError):
        lookup(study, {**second, "sha256": first["sha256"]}, ["1"])
    with pytest.raises(NotFoundError):
        lookup(new_study(study), first, ["1"])
    other = ok(study.b.get("/api/auth/me"))["id"]
    with pytest.raises(NotFoundError):
        read_content(
            study.service, other, study.id, first["id"], lookup_column="id", lookup_values=["1"]
        )
    path = study.config.runtime_root / "uploads" / study.id / first["id"] / "original"
    path.chmod(0o600)
    path.write_bytes(b"id,x\n1,B\n3,A\n")
    with pytest.raises(ConflictError):
        lookup(study, first, ["1"])


def test_lookup_needs_one_unambiguous_column_and_exact_strings(study):
    item = upload(study, "id,x,x, \nA,0,1,F\n")
    assert lookup(study, item, ["A"])["row_numbers"] == [2]
    for column in ("x", "missing", " ", None):
        with pytest.raises(InvalidInputError):
            lookup(study, item, ["A"], column=column)
    for values in (None, [], [1], "A"):
        with pytest.raises(InvalidInputError):
            lookup(study, item, values)
    for args in ({"match_row": 2, "match_column": 0}, {"sheet": "data"}, {"page": 2}):
        with pytest.raises(InvalidInputError):
            lookup(study, item, ["A"], **args)
    empty = upload(study, "id,x\n")
    result = lookup(study, empty, ["A"])
    assert result["lookup"]["source_rows"] == 0 and not result["rows"]


def test_unreadable_tail_or_unconfirmed_table_is_not_an_empty_lookup(study):
    limit = csv.field_size_limit()
    for content, filename in (
        ('id,x\nA,1\nB,"unterminated', "broken.csv"),
        ("id,x\nA,1\nB," + "x" * (limit + 1), "long.csv"),
        ("id\nintro,a\nA,1\n", "notes.csv"),
        ("id,x\nA,1\n", "text.txt"),
    ):
        item = upload(study, content, filename)
        with pytest.raises(InvalidInputError):
            lookup(study, item, ["A", "missing"], limit=1)
        original = study.a.get(study.root + "/files/" + item["id"] + "/download")
        assert original.content == content.encode()
    assert csv.field_size_limit() == limit
