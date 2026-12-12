from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from grammosaic.errors import InvalidInputError
from grammosaic.research.code import read_table_selection
from grammosaic.research.sample_distribution import table_distribution


@pytest.fixture
def saved_table(monkeypatch, tmp_path):
    table = tmp_path / "sample.csv"
    monkeypatch.setattr("grammosaic.research.code.read_artifact", lambda *args: (table, "text/csv"))

    @contextmanager
    def open_database(*args, **kwargs):
        nodes = [
            dict(
                glottocode=code, name=code, level="language", ancestors=[], latitude=5, longitude=6
            )
            for code in ("aaaa1234", "bbbb1234")
        ]
        yield SimpleNamespace(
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
    alias = table_distribution(service, "owner", "study", "run", "sample.csv", [0, 2], glottocode_column="language_glottocode")
    assert alias.source_rows_by_language == {"aaaa1234": [0], "bbbb1234": [2]}
    assert table_distribution(service, "owner", "study", "run", "sample.csv", [0]).source_rows_by_language == {"bbbb1234": [0]}
    table.write_text(original)
    assert selected.records == 2
    assert selected.unidentified_records == 1
    assert [p.language_id for p in selected.points] == ["bbbb1234"]
    assert table_distribution(service, "owner", "study", "run", "sample.csv", []).records == 0
    with pytest.raises(InvalidInputError):
        table_distribution(service, "owner", "study", "run", "sample.csv", [4])
