"""Check record identity separately from language assignment and measurement definitions."""

from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.quantity_readings import cited_quantities, quantity_text
from tests.fixtures.knowledge import ok, save, upload
from tests.fixtures.knowledge import study as study
from tests.fixtures.workspace import op


def coding(title, records, *, key="id", unit="language"):
    return dict(
        kind="coding",
        title=title,
        statement="按当地编目号登记。",
        table=dict(
            unit=unit,
            key=[key],
            fields={key: "本库内部编号，其他库不通用", "lang": "语言名", "attested": "有此标记"},
            origin=dict(
                kind="manual",
                records=[{key: k, "lang": name, "attested": obs} for k, name, obs in records],
            ),
        ),
    )


def contrast(study, a, b, **options):
    def frame(x):
        return dict(id=x["id"], label=x["title"], outcome="attested", language="lang")

    return ok(
        study.a.post(
            study.base + "/contrast",
            json=dict(
                question="两份分类中有标记的比例",
                event="Y",
                left=frame(a),
                right=frame(b),
                **options,
            ),
        )
    )


def compare(study, a, b, **options):
    return study.a.post(
        study.base + "/compare", json=dict(left=a["id"], right=b["id"], view="all", **options)
    )


def test_independent_local_numbers_do_not_establish_shared_records(study):
    for left_key, right_key in [("field_id", "archive_id"), ("id", "id")]:
        a, b = save(
            study,
            coding("田野", [("0", "English", "Y"), ("1", "Turkish", "Y")], key=left_key),
            coding("档案", [(0, "Japanese", "N"), (1, "Basque", "N")], key=right_key),
        )
        result = contrast(study, a, b, view="members")
        assert result["status"] == "unresolved_identity"
        assert result["left"]["key_namespace"] != result["right"]["key_namespace"]
        assert result["left"]["key_meanings"] == {left_key: "本库内部编号，其他库不通用"}
        assert result["membership"] is result["ordered_changes"] is result["fixed_outcome"] is None
        assert result["delta_right_minus_left"] is None
        assert not result["changes"]
        assert [(s["stage"], s["estimate"]) for s in result["stages"]] == [
            ("left", 1),
            ("right", 0),
        ]
        assert result["matched"] == 4
        assert all(("left" in r) != ("right" in r) for r in result["records"])
        assert contrast(study, a, b, view="shared")["matched"] is None
        part = contrast(study, a, b, contribution={"stage": "left", "numerator": True})
        assert part["matched"] == 2 and all("right" not in row for row in part["records"])
        raw = ok(compare(study, a, b))
        assert raw["identity"] == result["identity"]
        assert raw["records"] == [] and not raw.get("membership")
        assert raw["right"]["table"]["key_namespace"] == result["right"]["key_namespace"]


def test_same_observation_can_move_between_languages(study):
    old = [("007", "Ewe", "Y"), ("008", "Fula", "N")]
    new = [old[1], ("007", "Ewe (Anlo)", "Y")]
    a, b = save(study, coding("前", old, unit="观察"), coding("后", new, key="ref", unit="观察"))
    spec = {"basis": "同一调查手册的观察编号，第二版复核了第 007 条的语言归属。"}
    result = contrast(study, a, b, key_alignment=spec, view="changes")
    assert result["key_alignment"] == spec and result["identity"]["status"] == "declared"
    assert result["membership"]["shared"] == 2 and result["fixed_outcome"]
    assert result["changes"]["language_cluster_changed"] == 1
    (row,) = result["records"]
    assert row["key"] == ["007"] and row["right"]["target"]["row_indices"] == [1]
    assert ok(compare(study, a, b, key_alignment=spec))["membership"]["common"] == 2


def test_map_is_one_to_one_and_exhaustive_even_when_other_numbers_match(study):
    old = [("01", "Ewe", "N"), ("1", "Ewe", "Y")]
    new = [("1", "Fon", "Y"), ("2", "Ewe (Anlo)", "Y")]
    a, b = save(study, coding("原", old), coding("新", new))
    link = {"left": ["01"], "right": ["2"]}
    spec = {"basis": "编号对照表，仅第一条可以对应。", "pairs": [link]}
    result = contrast(study, a, b, key_alignment=spec, view="shared")
    assert result["membership"]["shared"] == 1
    assert result["membership"]["left_only"] == result["membership"]["right_only"] == 1
    assert result["identity"]["status"] == "mapped"
    (shared,) = result["records"]
    assert shared["left"]["key"] == ["01"] and shared["right"]["key"] == ["2"]
    assert shared["changes"] == ["value_changed", "language_cluster_changed"]
    assert result["ordered_changes"]["values_and_groups_then_weights"]["first_delta"] == 1
    raw = ok(compare(study, a, b, key_alignment=spec))
    assert raw["membership"] == {"common": 1, "left_only": 1, "right_only": 1}
    assert raw["records"][0]["right"]["index"] == 1
    packet = dict(tool="knowledge.contrast", result_ref="k", data={"value": result})
    (ref,) = cited_objects(packet, "/data/value/records/0/right/value")
    assert ref.id == b["id"] and ref.row_indices == [1] and ref.column == "attested"
    for invalid in (
        [link, dict(link, left=["1"])],
        [link, dict(link, right=["1"])],
        [dict(link, left=["001"])],
        [dict(link, left=[1])],
        [dict(link, right=[True])],
        [dict(link, right=["2", "1"])],
        [],
    ):
        response = compare(study, a, b, key_alignment=dict(spec, pairs=invalid))
        assert response.status_code in {400, 422}
    assert compare(study, a, b, key_alignment={"basis": " "}).status_code == 422


def test_verified_source_and_local_edits_keep_the_original_record_namespace(study):
    original = upload(study, "id,lang,attested\n01,Ewe,Y\n02,Fon,N\n")

    def projected(name):
        entry = coding(name, [])
        entry["table"]["origin"] = dict(kind="upload", file_id=original["id"])
        return entry

    first, second = save(study, projected("初读"), projected("另一投影"))
    assert contrast(study, first, second)["membership"]["shared"] == 2
    edit = projected("修订")
    edit["table"]["origin"] = dict(
        kind="edition",
        id=first["id"],
        adjustments=[
            dict(key=["01"], values={"lang": "Ewe (Anlo)"}, reason="更具体的语言归属"),
            dict(key=["02"], exclude=True, reason="不在本次范围"),
        ],
    )
    (third,) = save(study, edit)
    result = contrast(study, second, third)
    assert result["identity"]["status"] == "same_source"
    assert result["membership"]["shared"] == result["membership"]["left_only"] == 1
    assert result["changes"]["language_cluster_changed"] == 1
    assert ok(compare(study, first, third))["membership"]["common"] == 1


def test_repeated_local_number_requires_the_complete_community_key(study):
    by_place = coding("田野编号", [("1", "Ewe", "Y"), ("1", "Ewe", "N")], unit="观察")
    sheet = by_place["table"]
    sheet["key"] = ["site", "id"]
    sheet["fields"]["site"] = "社群"
    for record, place in zip(sheet["origin"]["records"], ("A", "B"), strict=True):
        record["site"] = place
    a, b = save(
        study, by_place, coding("档案编号", [("1", "Ewe", "N"), ("01", "Ewe", "Y")], unit="观察")
    )
    assert contrast(study, a, b)["membership"] is None
    basis = "档案分开编号，核对了地点与调查原件。"
    assert compare(study, a, b, key_alignment={"basis": basis}).status_code == 400
    pairs = [{"left": ["B", "1"], "right": ["1"]}, {"left": ["A", "1"], "right": ["01"]}]
    mapping = dict(basis=basis, pairs=pairs)
    result = contrast(study, a, b, key_alignment=mapping, view="shared")
    assert result["fixed_outcome"] and result["membership"]["shared"] == 2
    assert [r["right"]["index"] for r in result["records"]] == [1, 0]
    pairs[1]["right"] = ["1"]
    assert compare(study, a, b, key_alignment=mapping).status_code == 400


def test_distinct_levels_and_missing_keys_keep_each_denominator(study):
    rows = [("?", "Ewe", "N"), ("02", "Fon", "Y")]
    marked = coding("编号不明", rows)
    marked["table"]["unknown"] = {"id": ["?"]}
    a, b, c = save(study, coding("语言", rows), coding("社群", rows, unit="社群"), marked)
    result = contrast(study, a, b)
    assert result["unit"] is None and result["membership"] is None
    packet = dict(tool="knowledge.contrast", result_ref="k", data={"value": result})
    first, second = cited_quantities("k", packet, "")
    assert "2 个language" in quantity_text(first) and "2 个社群" in quantity_text(second)
    assert contrast(study, a, c)["membership"] is None
    assert compare(study, a, c, key_alignment={"basis": "同一键序"}).status_code == 400
    clash = coding("冲突", [("1", "Ewe", "Y"), (1, "Fon", "N")])
    assert study.a.post(study.base, json=op(entries=[clash])).status_code == 400
