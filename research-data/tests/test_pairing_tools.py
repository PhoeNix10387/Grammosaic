"""Public tool and CLI contracts for language–society associations."""

import csv
import json
from pathlib import Path

import pytest
from research_data.cli import main
from research_data.tools import TOOL_DEFINITIONS, call_tool, data_read
from test_language_society import prepared as prepared
from test_language_society import synthetic as synthetic

DATABASE = "language-society"
PROFILE = "grambank:c"


@pytest.mark.parametrize("output_format", ["csv", "jsonl"])
def test_match_export_rejects_empty_and_duplicate_columns(prepared, tmp_path, output_format):
    path, _ = prepared
    target = tmp_path / f"matches.{output_format}"
    args = {
        "database": DATABASE, "form": "matches", "profile_id": PROFILE,
        "mode": "export", "output_path": str(target), "output_format": output_format,
    }
    for columns in ([], ["state", "state"]):
        result = call_tool("data_read", {**args, "columns": columns}, path=path)
        assert result["error"]["code"] == "invalid_request"
        with pytest.raises(ValueError, match="column|Column"):
            data_read(**args, columns=columns, path=path)
        assert not target.exists() and not Path(str(target) + ".metadata.json").exists()
    fields = ["state", "society_object_id"]
    exported = data_read(**args, columns=fields, path=path)
    with target.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream)) if output_format == "csv" else list(map(json.loads, stream))
    assert len(rows) == exported["row_count"] > 0
    assert [c["field"] for c in exported["columns"]] == fields
    assert all(list(row) == fields for row in rows)


def invoke(path, name="data_read", **arguments):
    result = call_tool(name, {"database": DATABASE, **arguments}, path=path)
    assert result["ok"], result
    json.dumps(result, allow_nan=False)
    return result


def test_object_lookup_respects_profile_and_decodes_only_selected_rows(prepared, monkeypatch):
    from research_data.linking.language_society import LanguageSocietyReader

    path, _ = prepared
    args = {"form": "objects", "profile_id": PROFILE, "side": "society", "mode": "full"}
    row = invoke(path, **args)["rows"][-1]
    ids = [row["object_id"]]
    original = LanguageSocietyReader._decode_object
    decoded = []

    def track(item):
        decoded.append(item["object_id"])
        return original(item)

    monkeypatch.setattr(LanguageSocietyReader, "_decode_object", staticmethod(track))
    assert invoke(path, **args, object_ids=ids)["rows"] == [row]
    detail = invoke(path, "data_describe", kind="object", identifier=ids[0], profile_id=PROFILE)
    assert detail["data"] == row
    assert decoded == ids * 2
    failed = call_tool(
        "data_read", {"database": DATABASE, **args, "side": "language", "object_ids": ids}, path=path
    )
    assert not failed["ok"] and failed["error"]["code"] == "invalid_request"


def test_catalog_continuation_and_profile_detail(prepared):
    path, _ = prepared
    first = invoke(path, "data_catalog", kind="profiles", limit=1)
    assert first["total"] == 2 and len(first["items"]) == 1
    next_call = first["read_again"]
    second = call_tool(next_call["tool"], next_call["arguments"], path=path)
    assert second["ok"] and second["read_again"] is None
    assert {r["profile_id"] for r in first["items"] + second["items"]} == {
        "grambank:c",
        "grambank:other",
    }
    detail = invoke(path, "data_describe", kind="profile", identifier=PROFILE)["data"]
    assert detail
    objects = invoke(
        path, "data_catalog", kind="objects", profile_id=PROFILE, side="society", limit=1
    )
    assert objects["items"][0]["object_id"].startswith("dplace:c:")


@pytest.mark.parametrize("form", ["profiles", "objects", "matches", "candidates"])
def test_read_modes_projection_schema_and_cli(prepared, capsys, form):
    path, _ = prepared
    args = {} if form == "profiles" else {"profile_id": PROFILE}
    full = invoke(path, form=form, mode="full", **args)
    overview = invoke(path, form=form, **args)
    assert "rows" not in overview and overview["row_count"] == len(full["rows"])
    preview = invoke(path, form=form, mode="preview", limit=1, **args)
    assert preview["row_count"] == len(full["rows"]) and len(preview["rows"]) <= 1
    field = full["columns"][0]["field"]
    projected = invoke(path, form=form, mode="full", columns=[field], **args)
    assert all(set(row) == {field} for row in projected["rows"])
    schema = next(t for t in TOOL_DEFINITIONS if t["name"] == "data_read")
    assert form in schema["parameters"]["properties"]["form"]["enum"]
    argv = ["--database", DATABASE, "--path", str(path), "read", "--form", form, "--mode", "full"]
    if args:
        argv += ["--profile-id", PROFILE]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out) == full


@pytest.mark.parametrize(
    "arguments",
    [
        {"form": "matches"},
        {"form": "objects", "profile_id": "unknown"},
        {"form": "matches", "profile_id": PROFILE, "society_object_ids": ["dplace:c:absent"]},
        {"form": "matches", "profile_id": PROFILE, "language_object_ids": ["grambank:absent"]},
        {"form": "objects", "profile_id": PROFILE, "side": "unknown"},
        {"form": "profiles", "variable_ids": ["irrelevant"]},
        {"form": "matches", "profile_id": PROFILE, "state": "unknown"},
        {"form": "candidates", "profile_id": PROFILE, "state": "selected"},
    ],
)
def test_invalid_parameters_are_explicit_errors(prepared, arguments):
    path, _ = prepared
    result = call_tool("data_read", {"database": DATABASE, **arguments}, path=path)
    assert not result["ok"], result
    assert result["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("output_format", ["jsonl", "csv"])
def test_export_roundtrip_and_input_protection(prepared, synthetic, tmp_path, output_format):
    path, _ = prepared
    full = invoke(path, form="matches", profile_id=PROFILE, mode="full")
    target = tmp_path / "exports" / ("matches." + output_format)
    result = invoke(
        path,
        form="matches",
        profile_id=PROFILE,
        mode="export",
        output_path=str(target),
        output_format=output_format,
    )
    if output_format == "jsonl":
        assert [json.loads(line) for line in target.read_text().splitlines()] == full["rows"]
    else:
        with target.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == len(full["rows"])
        assert list(rows[0]) == [c["field"] for c in full["columns"]]
        types = {c["field"]: c["datatype"] for c in full["columns"]}
        decoded = [
            {
                key: None
                if value == r"\N"
                else json.loads(value)
                if types[key] in {"integer", "number", "boolean", "array", "object"}
                else value[1:]
                if value.startswith("\\\\")
                else value
                for key, value in row.items()
            }
            for row in rows
        ]
        assert decoded == full["rows"]
    assert json.loads(Path(result["artifact"]["metadata_path"]).read_text()) == result
    _, _, _, snapshots = synthetic
    for directory in [path.parent, *(p.parent for p in snapshots if "wals" not in p.parts)]:
        forbidden = directory / "forbidden.jsonl"
        rejected = call_tool(
            "data_read",
            {
                "database": DATABASE,
                "form": "matches",
                "profile_id": PROFILE,
                "mode": "export",
                "output_path": str(forbidden),
            },
            path=path,
        )
        assert not rejected["ok"], rejected
        assert not forbidden.exists()
    assert all(p.read_bytes() == data for p, data in snapshots.items())
