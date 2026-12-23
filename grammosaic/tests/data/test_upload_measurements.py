"""External records keep their source identity separately from any domain binding."""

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


def test_external_categories_use_the_saved_reading_and_keep_original_lexemes():
    labels = {"0": "Absent", "7": "Unknown", "8": "Not applicable", "9": "Missing data"}
    binding = source(
        fields=[
            dict(
                field="score",
                declared_type="nominal",
                categories=[dict(code=k, label=v) for k, v in labels.items()],
            )
        ]
    )
    frozen, _, _ = read(binding, b"id,score\n001,0\n002,7\n003,8\n004,9\n005,\n")
    (variable,) = frozen.population.variables
    rules = {r.code: r.semantic for r in variable.interpretation.category_rules}
    rows = frozen.population.observations
    assert [r.object_id for r in rows] == ["001", "002", "003", "004", "005"]
    assert [r.raw_value for r in rows] == ["0", "7", "8", "9", ""]
    assert [r.semantic for r in rows[:4]] == [rules[r.raw_code] for r in rows[:4]]
    assert [r.status for r in rows] == [
        "usable",
        "unknown",
        "not_applicable",
        "source_missing",
        "source_missing",
    ]
    assert [r.value for r in rows] == ["0", None, None, None, None]
    assert [r.unit_usable for r in rows] == [True, False, False, False, False]
    assert variable.coverage.units_with_usable_value == 1


def test_json_boolean_is_not_a_declared_numeric_code():
    binding = source(
        fields=[
            dict(
                field="score",
                declared_type="nominal",
                categories=[dict(code=1, label="Present")],
            )
        ]
    )
    with pytest.raises(InvalidInputError, match="category codes"):
        read_format(binding, b'[{"id":"a","score":true}]', "json")


@pytest.mark.parametrize(
    "fmt,raw",
    [
        ("json", b'[{"id":"a","score":1,"score":2}]'),
        ("csv", b"id,score\na,1,2\n"),
        ("csv", b"id,score\na\n"),
        ("tsv", b'id\tscore\na\t"2\n'),
        ("csv", b"id,score,note\na,2," + b"a" * 150_000),
    ],
    ids=["duplicate-field", "extra-cell", "absent-cell", "open-quote", "parser-limit"],
)
def test_unreadable_or_ambiguous_records_are_not_frozen_as_valid_cells(fmt, raw):
    with pytest.raises(InvalidInputError, match="external measurement input"):
        read_format(source(), raw, fmt)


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


def test_invalid_numeric_declaration_is_rejected():
    with pytest.raises(InvalidInputError):
        read(source(), b"id,score\na,nan\n")


def test_repeated_and_missing_subjects_do_not_merge_or_discard_original_records():
    raw = b'id,score,note\na,1,"two\nlines"\n\na,1,same\n,3,first\n,3,second\n'
    frozen, _, mapping = read(source(), raw)
    a, b, c, d = frozen.population.observations
    assert a.object_key == b.object_key == mapping["a"]
    assert a.observation_id != b.observation_id
    assert a.unit_observation_count == b.unit_observation_count == 2
    assert a.unit_usable is None and b.unit_usable is None
    assert a.raw_record["record"]["note"] == "two\nlines"
    assert [r.ordinal for r in (a, b, c, d)] == [1, 3, 4, 5]
    assert c.object_key != d.object_key and "" not in mapping
    assert c.raw_record["record"]["id"] == d.raw_record["record"]["id"] == ""
    coverage = frozen.population.variables[0].coverage
    assert (coverage.units, coverage.observation_records, coverage.multiple_observation_units) == (
        3,
        4,
        1,
    )


def test_multiple_source_ids_can_describe_one_verified_subject():
    binding = source(object_kind="language", object_mapping={"a": "known", "b": "known"})
    frozen, _, mapping = read(binding, objects={"known": {"source": "grambank", "source_id": "l1"}})
    first, second = frozen.population.observations
    assert first.object_key == second.object_key == mapping["a"] == mapping["b"]
    assert first.unit_observation_count == second.unit_observation_count == 2
    assert [r.raw_record["record"]["id"] for r in (first, second)] == ["a", "b"]
    assert frozen.population.variables[0].coverage.units == 1


def test_untyped_source_needs_neither_subject_keys_nor_category_interpretations():
    raw = b'item,link\n001,"a;b"\n001,a\n,\n'
    binding = CodeMeasurementInput(file="pairs", fields=[{"field": "link"}], record_key="item")
    frozen, ids, mapping = read(binding, raw)
    rows = frozen.population.observations
    assert not mapping
    assert len({r.object_key for r in rows}) == 3
    assert [r.raw_record["record_id"] for r in rows] == ["001", "001", ""]
    assert [r.raw_value for r in rows] == ["a;b", "a", ""]
    assert [r.semantic for r in rows] == ["uninterpreted", "uninterpreted", "source_missing"]
    assert all(r.value is None and not r.unit_usable for r in rows)
    definition = frozen.population.variables[0].measurement
    assert definition.value_domain.declared_scale is None
    assert definition.bindings[0].object_fields == []
    assert definition.bindings[0].selector == {"object_identity": "ordinal", "record_key": "item"}
    renamed, same, _ = read(binding.model_copy(update={"file": "other"}), raw)
    assert same == ids
    assert [r.object_key for r in renamed.population.observations] == [r.object_key for r in rows]
    different, _, _ = read(binding, raw.replace(b"001", b"002"))
    assert different.population.observations[0].object_key != rows[0].object_key


def test_identical_keys_in_two_sheets_retain_different_original_locations():
    raw = workbook_bytes(key="overview")
    first, _, a = read_format(source(sheet="Overview"), raw, "xlsx")
    second, _, b = read_format(source(sheet="Measurements"), raw, "xlsx")
    assert a["overview"] != b["overview"]
    assert first.population.observations[0].ordinal == second.population.observations[0].ordinal


def test_subset_of_an_artifact_points_back_to_original_table_even_after_reordering():
    data = b"tag,score\nC,3\nA,1\n"
    sha = hashlib.sha256(data).hexdigest()
    binding = source(object_key=None, object_kind=None)
    provenance = {
        "run_id": "producer",
        "artifact": {"name": "links.csv", "sha256": "b" * 64},
        "selection": {"row_indices": [2, 0]},
    }
    frozen, _, _ = external_population(
        binding,
        data,
        sha256=sha,
        kind="artifact",
        file_format="csv",
        read_assets_id="assets",
        objects={},
        file_provenance=provenance,
    )
    assert frozen.sha256 == sha
    first, second = frozen.population.observations
    assert [r.source_version for r in (first, second)] == ["b" * 64] * 2
    assert [r.raw_record["mount_index"] for r in (first, second)] == [0, 1]
    assert [r.ordinal for r in (first, second)] == [3, 1]
    assert [r.raw_record["record"]["tag"] for r in (first, second)] == ["C", "A"]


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


def test_sparse_json_retains_each_row_and_distinguishes_absence_null_and_empty():
    from grammosaic.data.exploration.observation_evidence import observation_evidence

    table = b"""[
        {"r": 1, "lang": "x", "score": 0, "place": "Town"},
        {"r": "1", "lang": "x", "score": null},
        {"lang": "y", "score": ""},
        {"r": 4}
    ]"""
    binding = source(
        record_key="r",
        object_key="lang",
        fields=[
            {"field": "score", "declared_type": "continuous", "scope_columns": {"place": "place"}}
        ],
    )
    frozen, _, mapping = read_format(binding, table, "json")
    rows = frozen.population.observations
    [card] = frozen.population.variables
    assert len(mapping) == 2 and len(rows) == 4
    assert rows[0].value == 0 and rows[0].object_key == rows[1].object_key
    assert [r.physical_state for r in rows] == ["present", "null", "empty", "absent_field"]
    assert [r.value_present for r in rows] == [True, True, True, False]
    assert rows[-1].raw_record["record"] == {"r": 4}
    assert "scope_columns" not in rows[1].raw_record
    assert [observation_evidence(card, r).uploaded_file.get("record_id") for r in rows] == [
        1,
        "1",
        None,
        4,
    ]
    with pytest.raises(InvalidInputError, match="misspelled"):
        read_format(source(fields=[{"field": "misspelled"}]), table, "json")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_tsv_registration_preserves_original_fields_without_filename_extension(encoding):
    raw = 'id\tscore\tnote\na\t2.50\t"original\tvalue"\n'.encode(encoding)
    frozen, _, _ = read_format(source(file="logical_name"), raw, "tsv")
    row = frozen.population.observations[0]
    assert row.value == 2.5 and row.raw_value == "2.50"
    assert row.raw_record["record"]["note"] == "original\tvalue"
    assert frozen.file_provenance == {
        "original": "frozen",
        "format": "tsv",
        "encoding": "utf-16" if encoding == "utf-16" else "utf-8-sig",
    }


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


def test_uploaded_definition_depends_on_actual_field_and_binding_not_mount_alias():
    raw = b"id,score,note\na,001,10\nb,-99,11\n"
    field = dict(
        field="score",
        declared_type="continuous",
        definition="Count per text",
        missing_markers=["-99"],
    )
    table, [original], _ = read(source(fields=[field]), raw)
    observed, missing = table.population.observations
    assert (observed.value, observed.raw_value) == (1, "001")
    assert (missing.value, missing.raw_value, missing.status) == (None, "-99", "source_missing")
    assert table.population.variables[0].measurement.definition == "Count per text"
    note = dict(field="note", declared_type="continuous")
    _, renamed, _ = read(source(file="different.csv", fields=[note, field]), raw)
    assert renamed[1] == original and renamed[0] != original
    _, [revised], _ = read(source(fields=[dict(field, missing_markers=[])]), raw)
    _, [different_content], _ = read(source(fields=[field]), raw.replace(b"001", b"011"))
    assert len({original, revised, different_content}) == 3


def test_read_only_scopes_explicitly_named_in_uploaded_measurements():
    from grammosaic.data.exploration.formation import _observation_metadata

    raw = b"id,score,settlement,dates,publication\na,2,Town,1900-02,1969\n"
    field = dict(field="score", declared_type="continuous")
    frozen, ids, _ = read(source(fields=[field]), raw)
    assert not _observation_metadata(frozen.population.observations[0])
    roles = {
        "community": "settlement",
        "observation_period": "dates",
        "publication_year": "publication",
    }
    named, different, _ = read(source(fields=[dict(field, scope_columns=roles)]), raw)
    assert different != ids
    details = _observation_metadata(named.population.observations[0])["reported_scope"]
    assert details["observation_period"] == {"column": "dates", "value": "1900-02"}
    assert details["publication_year"]["value"] == "1969"
    assert details["community"]["value"] == "Town"
    with pytest.raises(InvalidInputError, match="fields"):
        read(source(fields=[dict(field, scope_columns={"variety": "unknown"})]), raw)
