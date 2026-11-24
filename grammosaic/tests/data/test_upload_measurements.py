"""External fields retain actual file values and require explicit object identity."""

import hashlib

import pytest

from grammosaic.data.exploration.code_measurements import external_population
from grammosaic.data.exploration.types import CodeMeasurementInput
from grammosaic.errors import InvalidInputError


def source(**updates):
    return CodeMeasurementInput.model_validate(
        {
            "file": "raw.csv",
            "fields": [{"field": "score", "declared_type": "continuous", "unit": "points"}],
            "object_key": "id",
            "object_kind": "external",
            **updates,
        }
    )


def read(binding, raw=b"id,score,note\na,2.50,original\nb,,missing\n", **kwargs):
    return external_population(
        binding,
        raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        kind="upload",
        file_format="csv",
        read_assets_id="assets",
        objects=kwargs.get("objects", {}),
    )


def test_external_file_fields_keep_original_records_without_domain_identity():
    frozen, ids, mapping = read(source())
    assert len(ids) == 1 and ids[0].startswith("uploaded:")
    assert mapping["a"].startswith("external:")
    rows = frozen.population.observations
    assert [r.value for r in rows] == [2.5, None]
    assert rows[0].raw_value == "2.50"
    assert rows[0].raw_record["record"]["note"] == "original"
    assert rows[0].raw_record["object_mapping"] == {"a": mapping["a"]}
    assert all(
        r.unit == "external_record" and r.glottocode is None and r.latitude is None for r in rows
    )
    assert frozen.population.variables[0].measurement.bindings[0].value_path == ["score"]


def test_explicit_domain_mapping_uses_existing_objects():
    frozen, _, mapping = read(
        source(object_kind="language", object_mapping={"a": "one", "b": "two"}),
        objects={
            "one": {
                "source": "grambank",
                "source_id": "l1",
                "name": "One",
                "glottocode": "abcd1234",
            },
            "two": {"source": "wals", "source_id": "l2"},
        },
    )
    assert mapping == {"a": "one", "b": "two"}
    assert frozen.population.observations[0].object_id == "l1"
    assert frozen.population.observations[0].glottocode == "abcd1234"


@pytest.mark.parametrize(
    "updates",
    [
        {"object_kind": "language"},
        {"object_kind": "language", "object_mapping": {"a": "unknown", "b": "unknown"}},
        {"object_mapping": {"a": "one", "b": "two"}},
        {"fields": [{"field": "absent", "declared_type": "continuous"}]},
    ],
)
def test_missing_ambiguous_or_fabricated_bindings_are_rejected(updates):
    with pytest.raises(InvalidInputError):
        read(source(**updates))


@pytest.mark.parametrize("raw", [b"id,score\na,1\na,2\n", b"id,score\na,nan\n", b"id,score\n,3\n"])
def test_original_duplicate_keys_invalid_numbers_and_empty_keys_are_rejected(raw):
    with pytest.raises(InvalidInputError):
        read(source(), raw)


def workbook_bytes(*, key="a", headers=("id", "score", "note")):
    import io

    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.title = "Overview"
    workbook.active.append(["id", "score"])
    workbook.active.append(["overview", 99])
    selected = workbook.create_sheet("Measurements")
    selected.append(headers)
    selected.append([key, 2.5, "original"])
    selected.append(["b", None, "missing"])
    target = io.BytesIO()
    workbook.save(target)
    workbook.close()
    return target.getvalue()


def read_format(binding, raw, fmt):
    return external_population(
        binding,
        raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        kind="upload",
        file_format=fmt,
        read_assets_id="assets",
        objects={},
        file_provenance={"original": "frozen"},
    )


def test_tsv_registration_preserves_original_fields_without_filename_extension():
    raw = b'id\tscore\tnote\na\t2.50\t"original\tvalue"\n'
    frozen, _, _ = read_format(source(file="logical_name"), raw, "tsv")
    row = frozen.population.observations[0]
    assert row.value == 2.5 and row.raw_value == "2.50"
    assert row.raw_record["record"]["note"] == "original\tvalue"
    assert frozen.file_provenance == {"original": "frozen", "format": "tsv"}


def test_xlsx_registration_preserves_explicit_sheet_original_cells_and_byte_identity():
    raw = workbook_bytes()
    frozen, ids, _ = read_format(source(file="logical_name", sheet="Measurements"), raw, "xlsx")
    assert frozen.sha256 == hashlib.sha256(raw).hexdigest()
    assert frozen.file_provenance["sheet"] == "Measurements"
    rows = frozen.population.observations
    assert [row.value for row in rows] == [2.5, None]
    assert rows[0].raw_record["sheet"] == "Measurements"
    assert rows[0].raw_record["worksheet_row"] == 2
    assert rows[0].raw_record["record"] == {"id": "a", "score": 2.5, "note": "original"}
    assert frozen.population.variables[0].measurement.bindings[0].table == "Measurements"
    first, first_ids, _ = read_format(source(file="logical_name"), raw, "xlsx")
    assert first.file_provenance["sheet"] == "Overview"
    assert first.population.observations[0].object_id == "overview"
    assert first_ids != ids


@pytest.mark.parametrize("sheet", ["Unknown", "measurements"])
def test_xlsx_unknown_sheet_is_rejected_instead_of_falling_back(sheet):
    with pytest.raises(InvalidInputError, match="sheet does not exist"):
        read_format(source(sheet=sheet), workbook_bytes(), "xlsx")


def test_xlsx_numeric_object_keys_are_rejected_without_coercion():
    with pytest.raises(InvalidInputError, match="nonempty strings"):
        read_format(source(sheet="Measurements"), workbook_bytes(key=1), "xlsx")


@pytest.mark.parametrize("fmt,raw", [("xlsx", b"invalid workbook"), ("csv", b"id,score\na,1\n")])
def test_workbook_errors_and_sheet_selection_on_non_workbook_are_reported(fmt, raw):
    with pytest.raises(InvalidInputError):
        read_format(source(sheet="Measurements"), raw, fmt)


def test_xlsx_duplicate_header_is_rejected():
    with pytest.raises(InvalidInputError, match="unique nonempty"):
        read_format(
            source(sheet="Measurements"), workbook_bytes(headers=("id", "score", "score")), "xlsx"
        )
