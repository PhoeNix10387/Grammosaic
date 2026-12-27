"""Scientific contracts for source-object geographic Area assignments."""

import shutil
import sqlite3
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from research_data.linking import geographic_areas as geography
from research_data.snapshot import prepared_digest


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    root = tmp_path / "research-store"
    rows = {
        "autotyp": [
            dict(
                language_id="west",
                name="West",
                glottocode="same1234",
                latitude=0,
                longitude=-10,
                area="West",
            ),
            dict(
                language_id="east",
                name="East",
                glottocode="same1234",
                latitude=0,
                longitude=10,
                area="East",
            ),
            dict(
                language_id="north",
                name="North",
                glottocode=None,
                latitude=60,
                longitude=100,
                area="North",
            ),
            dict(
                language_id="retained",
                name="Retained",
                glottocode=None,
                latitude=None,
                longitude=None,
                area="West",
            ),
        ],
        "grambank": [
            dict(
                language_id="near-east",
                name="Near east",
                glottocode="same1234",
                latitude=0,
                longitude=9,
            ),
            dict(language_id="tie-a", name="Tie A", glottocode=None, latitude=0, longitude=0),
            dict(
                language_id="missing",
                name="Missing",
                glottocode="same1234",
                latitude=None,
                longitude=9,
            ),
            dict(
                language_id="invalid-lat",
                name="Invalid latitude",
                glottocode=None,
                latitude=91,
                longitude=9,
            ),
            dict(
                language_id="invalid-lon",
                name="Invalid longitude",
                glottocode=None,
                latitude=0,
                longitude=181,
            ),
        ],
        "wals": [
            dict(language_id="tie-b", name="Tie B", glottocode="diff1234", latitude=0, longitude=0)
        ],
        "dplace": [
            dict(
                society_id="one",
                society_collection_id="collection",
                name="One",
                glottocode="same1234",
                latitude=0,
                longitude=-9,
                original_latitude=0,
                original_longitude=9,
            ),
            dict(
                society_id="two",
                society_collection_id="collection",
                name="Two",
                glottocode="same1234",
                latitude=0,
                longitude=9,
            ),
        ],
    }
    areas = [
        {"area": area, "definition": area + " definition"} for area in ("West", "East", "North")
    ]
    for source in rows:
        directory = root / "databases" / source / "prepared"
        directory.mkdir(parents=True)
        (directory / "data.sqlite").write_bytes(b"source fixture: must not change")

    def open_fixture(source, **kwargs):
        assert source in rows, "Geographic assignment must not consult Glottolog"
        return nullcontext(
            SimpleNamespace(
                path=kwargs["root"] / "databases" / source / "prepared/data.sqlite",
                metadata={"source": {"synthetic": True}},
                languages=lambda **kwargs: iter(deepcopy(rows[source])),
                societies=lambda **kwargs: iter(deepcopy(rows[source])),
                areas=lambda: deepcopy(areas),
            )
        )

    monkeypatch.setattr(geography, "open_database", open_fixture)
    return root, rows, areas


def _rows(reader, **kwargs):
    return {row["source_id"]: row for row in reader.objects(**kwargs)}


def test_nearest_point_uses_its_own_area_and_preserves_source_objects(synthetic, tmp_path):
    root, _, areas = synthetic
    path = geography.prepare(root, tmp_path / "derived", seed=2026)
    with geography.open_geographic_areas(path=path) as reader:
        objects = _rows(reader)
        east = objects["near-east"]
        assert east["area"] == "East"
        assert east["assignment_method"] == "nearest_reference_point"
        assert east["distance_km"] == pytest.approx(6378.388 * 3.141592653589793 / 180)
        assert east["tie_count"] == 1
        assert objects["one"]["area"] == "West"  # Published, not original, D-PLACE coordinates.
        assert objects["two"]["area"] == "East"
        assert objects["one"]["object_id"] == "dplace:collection:one"
        assert objects["one"]["object_id"] != objects["two"]["object_id"]
        assert objects["one"]["glottocode"] == objects["two"]["glottocode"]
        assert len(objects) == 12
        assert list(reader.areas()) == areas
        points = list(reader.reference_points())
        assert len(points) == 3
        assert {point["area"] for point in points} == {"West", "East", "North"}
        detail = reader.assignment(east["object_id"])
        assert detail["object"] == east
        assert detail["reference_point"]["area"] == "East"
        assert detail["tied_reference_points"] == [detail["reference_point"]]
        assert list(reader.objects(object_ids=[east["object_id"]])) == [east]
        assert len(list(reader.objects(collection_ids=["collection"]))) == 2
        assert len(list(reader.objects(source="wals"))) == 1
        point, = reader.reference_points(reference_ids=[east["reference_id"]])
        assert detail["reference_point"] == {**point, "distance_km": east["distance_km"]}


def test_zero_missing_invalid_and_source_area(synthetic, tmp_path):
    root, _, _ = synthetic
    path = geography.prepare(root, tmp_path / "derived", seed=7)
    with geography.open_geographic_areas(path=path) as reader:
        objects = _rows(reader)
        assert objects["tie-a"]["coordinate_status"] == "valid"
        assert objects["tie-a"]["glottocode"] is None
        assert objects["tie-a"]["area"] in {"West", "East"}
        for key, status in [
            ("missing", "missing"),
            ("invalid-lat", "invalid"),
            ("invalid-lon", "invalid"),
        ]:
            row = objects[key]
            assert row["coordinate_status"] == status
            assert row["area"] is None
            assert row["reference_id"] is None
            assert row["distance_km"] is None
        retained = objects["retained"]
        assert retained["source_area"] == retained["area"] == "West"
        assert retained["assignment_method"] == "source_area"
        assert retained["coordinate_status"] == "missing"


def test_coordinate_ties_are_stable_across_objects_and_input_order(synthetic, tmp_path):
    root, rows, _ = synthetic
    first = geography.prepare(root, tmp_path / "first", seed=42)
    for values in rows.values():
        values.reverse()
    second = geography.prepare(root, tmp_path / "second", seed=42)
    with (
        geography.open_geographic_areas(path=first) as left,
        geography.open_geographic_areas(path=second) as right,
    ):
        a, b = _rows(left), _rows(right)
        assert a == b
        assert a["tie-a"]["reference_id"] == a["tie-b"]["reference_id"]
        for key in ("tie-a", "tie-b"):
            row = a[key]
            assert row["tie_count"] == 2
            detail = left.assignment(row["object_id"])
            assert {point["area"] for point in detail["tied_reference_points"]} == {"West", "East"}
            assert detail["reference_point"]["area"] == row["area"]
    rows["grambank"] = [row for row in rows["grambank"] if row["language_id"] == "tie-a"]
    rows["wals"] = []
    rows["dplace"] = []
    subset = geography.prepare(root, tmp_path / "subset", seed=42)
    with geography.open_geographic_areas(path=subset) as reader:
        assert _rows(reader)["tie-a"] == a["tie-a"]


def test_no_valid_donors_preserves_native_area_without_inventing_assignments(synthetic, tmp_path):
    root, rows, _ = synthetic
    rows["autotyp"] = [row for row in rows["autotyp"] if row["language_id"] == "retained"]
    path = geography.prepare(root, tmp_path / "no-donors", seed=1)
    with geography.open_geographic_areas(path=path) as reader:
        objects = _rows(reader)
        assert list(reader.reference_points()) == []
        assert objects["retained"]["area"] == "West"
        assert objects["retained"]["assignment_method"] == "source_area"
        target = objects["near-east"]
        assert target["assignment_method"] == "no_reference_points"
        assert target["coordinate_status"] == "valid"
        assert target["area"] is None
        assert target["reference_id"] is None
        assert target["distance_km"] is None
        assert reader.assignment(target["object_id"])["tied_reference_points"] == []


@pytest.mark.parametrize("latitude", ["NaN", "Infinity", "-Infinity", "not-a-coordinate"])
def test_nonfinite_and_text_coordinates_remain_inspectable(synthetic, tmp_path, latitude):
    root, rows, _ = synthetic
    rows["grambank"][0]["latitude"] = latitude
    path = geography.prepare(root, tmp_path / "invalid", seed=1)
    with geography.open_geographic_areas(path=path) as reader:
        row = _rows(reader)["near-east"]
        assert str(row["latitude"]) == latitude
        assert row["coordinate_status"] == "invalid"
        assert row["assignment_method"] == "invalid_coordinates"
        assert row["area"] is None
        assert row["reference_id"] is None
        assert row["distance_km"] is None


def test_explicit_root_and_path_are_mutually_exclusive(synthetic, tmp_path):
    root, _, _ = synthetic
    path = geography.prepare(root, tmp_path / "derived", seed=1)
    with pytest.raises(ValueError, match="either root or path"):
        geography.open_geographic_areas(root=root, path=path)


def test_changing_default_installation_keeps_explicit_root_pinned(synthetic, tmp_path, monkeypatch):
    root, _, _ = synthetic
    first = geography.prepare(root, seed=12)
    unchanged = first.read_bytes()
    monkeypatch.setenv("RESEARCH_DATA_ROOT", str(root))
    candidate = tmp_path / "independent"
    shutil.copytree(root / "databases", candidate / "databases")
    second = geography.prepare(candidate, seed=0)
    with geography.open_geographic_areas() as reader:
        assert reader.path == first
        monkeypatch.setenv("RESEARCH_DATA_ROOT", str(candidate))
        with geography.open_geographic_areas() as selected:
            assert selected.path == second
            assert selected.metadata["seed"] == 0
            assert all(
                Path(entry["path"]).is_relative_to(candidate)
                for entry in selected.metadata["inputs"].values()
            )
        assert reader.metadata["seed"] == 12
    with geography.open_geographic_areas(root=root) as pinned:
        assert pinned.path == first
    assert first.read_bytes() == unchanged


def test_roundtrip_metadata_sources_unchanged_and_output_never_overwritten(synthetic, tmp_path):
    root, rows, _ = synthetic
    original_rows = deepcopy(rows)
    files = list((root / "databases").rglob("data.sqlite"))
    original = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}
    output = tmp_path / "derived"
    path = geography.prepare(root, output, seed=197)
    with geography.open_geographic_areas(path=path) as reader:
        expected = list(reader.objects())
        assert reader.metadata["seed"] == 197
        assert reader.metadata["rule"]
        assert reader.metadata["inputs"]
        assert reader.metadata["earth_radius_km"] == 6378.388
        assert reader.summary()
    with geography.open_geographic_areas(path=path) as reader:
        assert list(reader.objects()) == expected
    saved = Path(path).read_bytes()
    with pytest.raises((FileExistsError, ValueError)):
        geography.prepare(root, output, seed=198)
    assert Path(path).read_bytes() == saved
    assert rows == original_rows
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files} == original


@pytest.mark.parametrize("lat,lon_a,lon_b", [(0, -180, 180), (90, 0, 30), (-90, 0, 30)])
def test_equivalent_positions_share_draw_but_preserve_source_coordinates(
    synthetic, tmp_path, lat, lon_a, lon_b
):
    root, rows, _ = synthetic
    for donor, target, lon in zip(
        rows["autotyp"][:2], [rows["grambank"][1], rows["wals"][0]], [lon_a, lon_b],
        strict=True,
    ):
        donor.update(latitude=lat, longitude=lon)
        target.update(latitude=lat, longitude=lon)
    path = geography.prepare(root, tmp_path / "equivalent", seed=0)
    with geography.open_geographic_areas(path=path) as reader:
        objects = _rows(reader)
        a, b = objects["tie-a"], objects["tie-b"]
        assert (a["longitude"], b["longitude"]) == (lon_a, lon_b)
        assert a["distance_km"] == b["distance_km"] == 0
        assert a["reference_id"] == b["reference_id"]
        for row in (a, b):
            tied = reader.assignment(row["object_id"])["tied_reference_points"]
            assert {p["source_id"]: p["longitude"] for p in tied} == {
                "west": lon_a, "east": lon_b,
            }


def test_close_distinct_donors_even_when_distances_round_to_same_float(synthetic, tmp_path):
    root, rows, _ = synthetic
    rows["autotyp"][0]["longitude"] = "-10.000000000000000001"
    path = geography.prepare(root, tmp_path / "unequal", seed=0)
    with geography.open_geographic_areas(path=path) as reader:
        detail = reader.assignment("grambank:tie-a")
        assert detail["object"]["tie_count"] == 1
        assert detail["reference_point"]["source_id"] == "east"


def test_stale_geo_rule_requires_rebuild(synthetic, tmp_path):
    root, _, _ = synthetic
    path = geography.prepare(root, tmp_path / "stale", seed=0)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE metadata SET value=? WHERE key='rule'", ('"old"',))
    with pytest.raises(ValueError, match="Rebuild"):
        geography.open_geographic_areas(path=path)


def test_symmetric_donors_in_public_register(tmp_path):
    from snapshot_paths import DATA_ROOT

    if not all((DATA_ROOT / "databases" / source / "prepared/data.sqlite").exists()
               for source in geography.SOURCES):
        pytest.skip("Prepared geographic sources unavailable")
    path = geography.prepare(DATA_ROOT, tmp_path / "real", seed=0)
    installed = DATA_ROOT / "associations/geographic-areas/prepared/data.sqlite"
    if installed.is_file():
        with geography.open_geographic_areas(root=DATA_ROOT) as current:
            if current.metadata["seed"] == 0:
                assert prepared_digest(current.path) == prepared_digest(path)
    ea = "dplace:dplace-dataset-ea:"
    pairs = {
        "wals:ass": {"638", "1327"},
        "wals:pso": {"72", "1445"},
        ea + "Sj1": {"648", "2951"},
        ea + "Af28": {"892", "1673"},
        ea + "Ab20": {"1903", "2042"},
        ea + "Ah18": {"892", "1673"},
        ea + "Eg13": {"1537", "1610"},
        ea + "Ei8": {"540", "1070"},
        ea + "Ie17": {"1835", "2486"},
        ea + "Ie26": {"848", "2391"},
        ea + "Ie31": {"1835", "2486"},
        "dplace:dplace-dataset-wnai:WNAI50": {"72", "1445"},
    }
    with geography.open_geographic_areas(path=path) as reader:
        assert sum(r["tie_count"] > 1 for r in reader.objects()) == 125
        for key, expected in pairs.items():
            detail = reader.assignment(key)
            obj = detail["object"]
            a, b = detail["tied_reference_points"]
            assert {a["source_id"], b["source_id"]} == expected
            assert detail["reference_point"] in (a, b)
            assert a["distance_km"] == b["distance_km"] == obj["distance_km"]
            assert (
                a["longitude"] == b["longitude"] == obj["longitude"]
                and a["latitude"] + b["latitude"] == 2 * obj["latitude"]
            ) or (
                a["latitude"] == b["latitude"]
                and a["longitude"] + b["longitude"] == 2 * obj["longitude"]
            )
        example = reader.assignment(ea + "Ie26")
        assert example["reference_point"]["source_id"] == "848"
        assert example["object"]["distance_km"] == pytest.approx(18.925058166848)
