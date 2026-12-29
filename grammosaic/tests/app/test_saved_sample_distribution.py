from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.code import read_table_selection
from grammosaic.research.sample_distribution import table_distribution


@pytest.fixture
def saved_table(monkeypatch, tmp_path):
    table = tmp_path / "sample.csv"
    monkeypatch.setattr(
        "grammosaic.research.code.calculation_input", lambda *args: (table.read_bytes(), None)
    )

    @contextmanager
    def open_database(*args, **kwargs):
        nodes = [
            dict(
                glottocode=code, name=code, level="language", ancestors=[], latitude=5, longitude=6
            )
            for code in ("aaaa1234", "bbbb1234")
        ]
        yield SimpleNamespace(
            pseudo_roots=lambda: None,
            metadata={"source": {"snapshot_commit": "release"}}, nodes=lambda **kwargs: nodes
        )

    monkeypatch.setattr("research_data.access.open_database", open_database)
    return SimpleNamespace(config=SimpleNamespace(research_data_root=tmp_path)), table


def test_distribution_preserves_record_positions_through_empty_and_multiline_rows(saved_table):
    service, table = saved_table
    table.write_bytes(
        b'\xef\xbb\xbflanguage,glottocode\r\nFirst,aaaa1234\r\n\r\n"Two\r\nlines",bbbb1234\r\nLast,aaaa1234\r\n'
    )
    args = (service, "owner", "study", "run", table.name)
    sample = table_distribution(*args)
    assert (sample.records, sample.unidentified_records) == (4, 1)
    assert sample.source_rows_by_language == {"aaaa1234": [0, 3], "bbbb1234": [2]}
    for language, indices in sample.source_rows_by_language.items():
        selected = read_table_selection(table, indices)
        assert all(row[1] == language for row in selected.rows)
        assert table_distribution(*args, indices).source_rows_by_language == {language: indices}
    empty = table_distribution(*args, [1])
    assert (empty.records, empty.unidentified_records, empty.source_rows_by_language) == (1, 1, {})


def test_chart_table_keeps_rows_and_projects_distinct_languages(saved_table):
    service, table = saved_table
    table.write_text(
        "glottocode,latitude,longitude\naaaa1234,12,20\naaaa1234,12,20\nbbbb1234,,\n,5,6\n"
    )
    sample = table_distribution(service, "owner", "study", "run", "sample.csv")
    assert (sample.records, sample.unidentified_records, sample.topology.language_count) == (
        4,
        1,
        2,
    )
    assert sample.source_rows_by_language == {"aaaa1234": [0, 1], "bbbb1234": [2]}
    assert [(p.language_id, p.latitude, p.longitude) for p in sample.points] == [
        ("aaaa1234", 12, 20),
        ("bbbb1234", 5, 6),
    ]

    selected = table_distribution(service, "owner", "study", "run", "sample.csv", [2, 2, 3])
    assert selected.source_rows_by_language == {"bbbb1234": [2]}
    # The same table may identify two different languages in the same row.
    original = table.read_text()
    table.write_text(
        "language_glottocode,glottocode,latitude,longitude\n"
        "aaaa1234,bbbb1234,12,20\naaaa1234,bbbb1234,12,20\n"
        "bbbb1234,aaaa1234,,\n,,,\n"
    )
    alias = table_distribution(
        service,
        "owner",
        "study",
        "run",
        "sample.csv",
        [0, 2],
        glottocode_column="language_glottocode",
    )
    assert alias.source_rows_by_language == {"aaaa1234": [0], "bbbb1234": [2]}
    assert table_distribution(
        service, "owner", "study", "run", "sample.csv", [0]
    ).source_rows_by_language == {"bbbb1234": [0]}
    table.write_text(original)
    assert selected.records == 2
    assert selected.unidentified_records == 1
    assert [p.language_id for p in selected.points] == ["bbbb1234"]
    assert table_distribution(service, "owner", "study", "run", "sample.csv", []).records == 0
    with pytest.raises(InvalidInputError):
        table_distribution(service, "owner", "study", "run", "sample.csv", [4])


def test_location_keeps_exact_rows_for_repeated_codes_and_alternate_coordinates(saved_table):
    service, table = saved_table
    table.write_text(
        "glottocode,latitude,longitude\n"
        "aaaa1234,10,12\naaaa1234,0,0\naaaa1234,10,12\n"
        "cccc1234,8,10\ncccc1234,,\naaaa1234,invalid,4\n"
    )
    args = (service, "owner", "study", "run", "sample.csv")
    sample = table_distribution(*args)
    assert sample.table_coordinate_rows == [0, 1, 2, 3]
    assert [p.row_indices for p in sample.points] == [[0, 2], [1], [3], [5]]
    catalog = table_distribution(*args, glottolog_only=True)
    assert catalog.records == sample.records == 6
    assert catalog.source_rows_by_language == sample.source_rows_by_language
    assert [(p.latitude, p.longitude, p.row_indices) for p in catalog.points] == [
        (5, 6, [0, 1, 2, 5])
    ]
    subset = table_distribution(*args, [4, 2])
    assert subset.records == 2
    assert [p.row_indices for p in subset.points] == [[2]]


def test_namespaced_members_remain_distinct_with_shared_or_missing_code(saved_table, monkeypatch):
    from research_data import access

    service, table = saved_table
    fallback = access.open_database
    table.write_text("key\nwals:A\nwals:B\nwals:C\nwals:absent\nA\n")

    @contextmanager
    def open_database(name, **kwargs):
        if name != "wals":
            with fallback(name, **kwargs) as db:
                yield db
            return
        languages = [
            dict(
                language_id=key, name=key, glottocode="aaaa1234" if key != "C" else None,
                macroarea="Africa", latitude=5, longitude=11,
            )
            for key in "ABC"
        ]
        yield SimpleNamespace(
            metadata={"source": {"snapshot_commit": "snapshot"}},
            languages=lambda **kwargs: languages,
        )

    monkeypatch.setattr(access, "open_database", open_database)
    sample = table_distribution(
        service, "owner", "study", "run", table.name, language_key_column="key",
    )
    assert sample.records == 5
    assert sample.source_rows_by_language == {"wals:A": [0], "wals:B": [1], "wals:C": [2]}
    assert sample.macroarea_by_row == {0: "Africa", 1: "Africa", 2: "Africa"}
    assert sample.catalog_coordinate_rows == [0, 1, 2]
    assert sample.language_sources == {"wals": "snapshot"}


def test_only_the_selected_identifier_has_to_be_unambiguous(saved_table):
    service, table = saved_table
    table.write_text("glottocode,glottocode,anchor\naaaa1234,bbbb1234,aaaa1234\n")
    args = (service, "owner", "study", "run", table.name)
    with pytest.raises(InvalidInputError, match="glottocode"):
        table_distribution(*args)
    selected = table_distribution(*args, glottocode_column="anchor")
    assert selected.source_rows_by_language == {"aaaa1234": [0]}


def test_projection_rejects_ambiguous_geography_only_when_used(saved_table):
    service, table = saved_table
    table.write_text("glottocode,latitude,latitude,longitude\naaaa1234,20,10,15\n")
    args = (service, "owner", "study", "run", table.name)
    with pytest.raises(InvalidInputError, match="latitude"):
        table_distribution(*args)
    projected = table_distribution(*args, glottolog_only=True)
    assert projected.table_coordinate_rows == projected.catalog_coordinate_rows == []
    (point,) = projected.points
    assert (point.latitude, point.longitude) == (5, 6)
    table.write_text("glottocode,macroarea,macroarea\naaaa1234,Africa,Eurasia\n")
    with pytest.raises(InvalidInputError, match="macroarea"):
        table_distribution(*args)
