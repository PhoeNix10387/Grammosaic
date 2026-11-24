"""Exercise source-cell preservation and LID-based geographic access."""

import csv
import json
from decimal import Decimal
from pathlib import Path

import pytest
from research_data.autotyp import AutotypReader
from research_data.preprocessing.autotyp import prepare

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "databases/autotyp/original/snapshot-a8f294f4810e/upstream"
)


def test_complete_source_roundtrip(tmp_path):
    if not SOURCE.exists():
        pytest.skip("Local AUTOTYP source snapshot is unavailable")
    metadata = prepare(SOURCE, tmp_path)
    with AutotypReader(tmp_path / "data.sqlite") as reader:
        for name, stem in [("register", "Register"), ("areas", "Definitions/Areas")]:
            with (SOURCE / "data/csv" / (stem + ".csv")).open(
                encoding="utf-8", newline=""
            ) as stream:
                expected = list(csv.DictReader(stream))
            actual = list(reader.table(name, raw=True))
            assert [row.pop("_source_row") for row in actual] == list(
                range(1, len(expected) + 1)
            )
            assert actual == expected
            assert (
                reader.schema(name)["source_metadata"]["yaml_text"]
                == (SOURCE / "metadata" / (stem + ".yaml")).read_text()
            )
        assert metadata["tables"]["register"]["row_count"] == 3054
        assert len(reader.areas()) == 24
        languages = list(reader.languages())
        assert len(languages) == len({r["language_id"] for r in languages}) == 3054
        assert len({r["glottocode"] for r in languages}) < len(languages)
        nama = next(reader.languages(["199"]))
        assert nama["name"] == "Nama"
        assert nama["latitude"] == Decimal("-25.5")
        points = list(reader.area_reference_points())
        assert all(
            p["latitude"] is not None and p["longitude"] is not None and p["area"]
            for p in points
        )
        assert len(points) == sum(
            bool(r["Latitude"] and r["Longitude"] and r["Area"])
            for r in expected_register()
        )
        assert {
            r["language_id"]
            for r in reader.table("languages", filters={"glottocode": None})
        } == {r["LID"] for r in expected_register() if not r["Glottocode"]}
        assert (
            reader.metadata["source"]["snapshot_commit"]
            == "a8f294f4810ed882ae6dbffa4e5490e3bafa041e"
        )
        assert json.loads((tmp_path / "manifest.json").read_text()) == reader.metadata
        with pytest.raises(Exception, match="readonly"):
            reader.connection.execute("DELETE FROM register")


def expected_register():
    with (SOURCE / "data/csv/Register.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        return list(csv.DictReader(stream))


def test_distinct_lids_and_zero_coordinates(tmp_path):
    upstream = tmp_path / "upstream"
    (upstream / "data/csv/Definitions").mkdir(parents=True)
    (upstream / "metadata/Definitions").mkdir(parents=True)
    (upstream / "data/csv/Register.csv").write_text(
        "LID,Language,Glottocode,ISO639_3,Latitude,Longitude,Area,Stock,Continent,Macrocontinent\n1,A,same1234,,0,0,X,,,\n2,B,same1234,,0,0,X,,,\n3,C,,,,,X,,,\n"
    )
    (upstream / "data/csv/Definitions/Areas.csv").write_text(
        "Area,Definition\nX,Example\n"
    )
    for stem in ["Register", "Definitions/Areas"]:
        (upstream / "metadata" / (stem + ".yaml")).write_text(
            "description: source documentation\n"
        )
    prepare(upstream, tmp_path / "prepared")
    with AutotypReader(tmp_path / "prepared/data.sqlite") as reader:
        assert [r["language_id"] for r in reader.area_reference_points()] == ["1", "2"]
        assert list(reader.languages([])) == []
        assert next(reader.languages("1"))["latitude"] == 0
        assert [
            r["language_id"]
            for r in reader.table("languages", filters={"latitude": None})
        ] == ["3"]
    with pytest.raises(FileExistsError):
        prepare(upstream, tmp_path / "prepared")
