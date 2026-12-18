"""A coverage check, shelf exploration and code can each reopen frozen membership."""

import json
from collections import Counter
from uuid import uuid4

from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study

COLUMNS = ["grambank:GB079", "dplace:SCCS787"]


def test_saved_members_supply_table_code_and_exact_scope(foundation_app, tmp_path):
    client, service = foundation_app
    study, root, owner, materials = setup_study(client, service, COLUMNS)
    result = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": COLUMNS}
    )
    result.raise_for_status()
    summary = result.json()["summary"]
    assert summary["columns"][1]["usable_objects"] == 87
    joint = summary["matched_sample"]
    assert joint["common_units"] == 74
    ref = joint["sample_ref"]

    def read(**args):
        response = client.post(root + "/samples/read", json={"sample_ref": ref, **args})
        response.raise_for_status()
        return response.json()

    table = read(view="table", column_ids=COLUMNS)
    rows = read(view="members", limit=1000)["members"]
    counts = Counter(tuple(str(r["values"][c]) for c in COLUMNS) for r in rows)
    assert counts == {
        (f"GB079-{prefix}", f"SCCS787-{contact}"): n
        for prefix, frequencies in [(1, [29, 17, 11]), (0, [5, 10, 2])]
        for contact, n in enumerate(frequencies, 1)
    }
    assert {(c["row"], c["column"]): c["members"] for c in table["table"]["cells"]} == dict(counts)
    exact = read(view="members", exact_only=True, limit=1000)
    assert exact["sample_ref"] != ref and exact["count"] == 62
    assert exact["members"] == [r for r in rows if r["qualification"] == "exact_glottocode"]
    assert (
        read(view="members", sample_ref=exact["sample_ref"], limit=1000)["members"]
        == exact["members"]
    )
    assert read(view="table", column_ids=COLUMNS) == table

    # Two display pages address the same adopted population and complete rows.
    ids = [materials[c]["id"] for c in COLUMNS]

    def explore(offset):
        r = client.post(
            root + "/exploration/read", json={"variables": ids, "offset": offset, "limit": 1}
        )
        r.raise_for_status()
        return r.json()["descriptive"]["sample_ref"]

    adopted = explore(0)
    assert explore(1) == adopted
    adopted_members = read(view="members", sample_ref=adopted, limit=1000)["members"]
    assert [
        (r["language_key"], r["society_key"], list(r["values"][m] for m in ids))
        for r in adopted_members
    ] == [
        (r["language_key"], r["society_key"], list(r["values"][c] for c in COLUMNS)) for r in rows
    ]
    file = CommonSampleInput(kind="common_sample", name="sample.json", sample_ref=ref)
    (mount,) = resolve_files(service, owner, study, [file], tmp_path / "files")
    assert mount.rows == 74 and mount.provenance["sample_ref"] == ref
    assert json.loads((tmp_path / "files/sample.json").read_text())["members"] == rows
    weighted = read(view="members", weighting="equal_language", limit=1000)
    assert weighted["sample_ref"] == ref and weighted["count"] == 74
    assert abs(sum(r["weight"] for r in weighted["members"]) - weighted["language_count"]) < 1e-9
    attached = client.post(
        root + "/references/read", json={"kind": "common_sample", "sample_ref": ref}
    )
    attached.raise_for_status()
    assert (
        attached.json()["value"]["sample_ref"] == ref
        and attached.json()["value"]["members"] is None
    )

    response = client.post(
        root + "/materials/categories",
        json={
            "operation_id": str(uuid4()),
            "material_id": ids[0],
            "included_codes": ["GB079-0"],
        },
    )
    response.raise_for_status()
    changed = explore(0)
    assert changed != adopted and read(sample_ref=changed)["count"] == 17
    assert read(sample_ref=adopted, view="members", limit=1000)["members"] == adopted_members

    # A new computation mounts the old membership even after the shelf changes.
    run = client.post(
        root + "/code-runs",
        json={
            "operation_id": str(uuid4()),
            "title": "Count frozen pairs",
            "language": "python",
            "files": [file.model_dump()],
            "code": "import json\nfrom collections import Counter\n"
            "sample = json.load(open('files/sample.json'))\n"
            "print(json.dumps(Counter('|'.join(r['values'][k] for k in "
            "['grambank:GB079','dplace:SCCS787']) for r in sample['members'])))",
        },
    )
    run.raise_for_status()
    result = run.json()
    assert result["status"] == "succeeded", result.get("error")
    assert json.loads(result["stdout"]) == {"|".join(key): n for key, n in counts.items()}
    assert result["resolved_files"][0]["provenance"]["sample_ref"] == ref
    other = client.post("/api/researches", json={"operation_id": str(uuid4())}).json()["id"]
    assert (
        client.post(f"/api/researches/{other}/samples/read", json={"sample_ref": ref}).status_code
        == 404
    )


def test_weights_on_real_repeated_languages_do_not_change_membership(foundation_app):
    client, service = foundation_app
    columns = ["grambank:GB035", "dplace:B013"]
    _, root, _, _ = setup_study(client, service, columns)
    response = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
    )
    response.raise_for_status()
    ref = response.json()["summary"]["matched_sample"]["sample_ref"]

    def members(weighting):
        response = client.post(
            root + "/samples/read",
            json={"sample_ref": ref, "view": "members", "weighting": weighting, "limit": 1000},
        )
        response.raise_for_status()
        return response.json()

    unweighted, weighted = members("members"), members("equal_language")
    assert unweighted["count"] == weighted["count"] == 143
    assert unweighted["language_count"] == weighted["language_count"] == 110

    def keys(value):
        return [(r["language_key"], r["society_key"]) for r in value["members"]]

    assert keys(unweighted) == keys(weighted)
    assert sum(r["weight"] for r in unweighted["members"]) == 143
    totals = Counter()
    for row in weighted["members"]:
        totals[row["language_key"]] += row["weight"]
    assert all(abs(w - 1) < 1e-12 for w in totals.values())

    stages = unweighted["formation"]["stages"]
    joint = next(s for s in stages if s["stage"] == "joint_usable")
    assert (joint["count"], joint["language_count"], joint["total_weight"]) == (143, 110, 143)
    equal = next(s for s in weighted["formation"]["stages"] if s["stage"] == "joint_usable")
    assert (equal["count"], equal["language_count"], equal["total_weight"]) == (143, 110, 110)

    def formation(**args):
        page = client.post(
            root + "/samples/read",
            json={
                "sample_ref": ref,
                "view": "formation",
                "stage": "joint_usable",
                **args,
            },
        )
        page.raise_for_status()
        return page.json()["formation_rows"]

    # Cross an internal storage page boundary and compare weights by endpoint.
    assert all(r["weight"] == 1 for r in formation(limit=200))
    first = formation(limit=127, weighting="equal_language")
    last = formation(offset=127, limit=20, weighting="equal_language")
    assert first[-1:] + last == formation(offset=126, limit=20, weighting="equal_language")
    assert {(r["language_key"], r["society_key"]): r["weight"] for r in first + last} == {
        (r["language_key"], r["society_key"]): r["weight"] for r in weighted["members"]
    }
    records = formation(stage="source_records", column_id=columns[0], limit=1)
    assert records[0]["observation_id"] and records[0]["location"]["table"]
    other = client.post(
        root + "/data-connections/read",
        json={
            "kind": "coverage",
            "measurement_ids": columns[::-1],
        },
    )
    other.raise_for_status()
    assert other.json()["summary"]["matched_sample"]["sample_ref"] == ref


def test_cited_cell_reopens_same_reading_from_saved_sample_and_attachment(foundation_app):
    import pytest

    from grammosaic.app.research.discussion_contracts import CommonSampleReference
    from grammosaic.app.research.discussions import freeze_reference
    from grammosaic.research.cited_objects import cited_objects

    client, service = foundation_app
    columns = ["wals:45A", "dplace:EA066"]
    study, root, owner, _ = setup_study(client, service, columns)
    result = client.post(
        root + "/data-connections/read", json={"kind": "coverage", "measurement_ids": columns}
    )
    ref = result.json()["summary"]["matched_sample"]["sample_ref"]
    address = dict(sample_ref=ref, column_ids=columns[::-1], weighting="equal_language")

    def get(**kwargs):
        reply = client.post(root + "/samples/read", json={**address, **kwargs})
        reply.raise_for_status()
        return reply.json()

    table = get(view="table")
    assert table["total_weight"] == 93 and table["count"] == 110
    cells = table["table"]["cells"]
    index, original = next((i, c) for i, c in enumerate(cells) if c["members"] > c["weight"] > 0)
    receipt = {"tool": "exploration.sample", "status": "ok", "data": {"value": table}}
    (target,) = cited_objects(receipt, f"/data/value/table/cells/{index}/row_proportion")
    reading = target.sample_reading
    assert reading.weighting == "equal_language"
    assert reading.axes == tuple(columns[::-1]) and reading.cell == (
        original["row"],
        original["column"],
    )
    assert reading.metric == "row_proportion"
    from grammosaic.research.quantity_readings import cited_quantities, quantity_text

    (check,) = cited_quantities("row", receipt, f"/data/value/table/cells/{index}/row_proportion")
    assert check.context["target"] == target.model_dump(mode="json", exclude_none=True)
    assert check.values["members"] > check.values["numerator_weight"]
    assert check.values["point"] == pytest.approx(
        check.values["numerator_weight"] / check.values["denominator_weight"]
    )
    assert "每种语言等权" in quantity_text(check)
    (other,) = cited_quantities(
        "column", receipt, f"/data/value/table/cells/{index}/column_proportion"
    )
    assert other.values["denominator_weight"] == pytest.approx(
        sum(c["weight"] for c in cells if c["column"] == original["column"])
    )
    assert "列内占比" in quantity_text(other)
    assert not cited_quantities("whole", receipt, "/data/value/table")
    assert not target.overlaps(
        target.model_copy(
            update={"sample_reading": reading.model_copy(update={"weighting": "members"})}
        )
    )
    saved = freeze_reference(
        service,
        owner,
        study,
        CommonSampleReference(
            sample_ref=ref,
            sample_reading=reading,
        ),
    )
    (again,) = cited_objects({"tool": "workspace.reference", "data": {"value": saved}})
    assert again == target
    cell = saved["value"]["selected_cell"]
    (reopened,) = cited_quantities(
        "a", {"tool": "workspace.reference", "data": {"value": saved}}, ""
    )
    assert reopened.values == pytest.approx(check.values)
    assert reopened.context["target"] == check.context["target"]
    assert cell["row_total"] == pytest.approx(
        sum(c["weight"] for c in cells if c["row"] == original["row"])
    )
    assert cell["column_total"] == pytest.approx(
        sum(c["weight"] for c in cells if c["column"] == original["column"])
    )
    assert cell["row_proportion"] == pytest.approx(cell["weight"] / cell["row_total"])
    members = get(view="members", cell=reading.cell, limit=1000)
    assert len(members["members"]) == original["members"]
    page = get(view="members", cell=reading.cell, offset=0, limit=1)
    (member,) = cited_objects(
        {"tool": "exploration.sample", "data": {"value": page}}, "/data/value/members/0/weight"
    )
    assert member.sample_reading.member_index == page["member_indices"][0]
    reread = client.post(root + "/evidence/trace", json=member.model_dump(mode="json"))
    assert reread.json()["original"]["members"] == page["members"]
    (same,) = cited_objects(
        {"tool": "exploration.sample", "data": {"value": page}},
        "/data/value/selected_cell/row_proportion",
    )
    assert same == target
    assert sum(row["weight"] for row in members["members"]) == pytest.approx(original["weight"])
    traced = client.post(root + "/evidence/trace", json=target.model_dump(mode="json"))
    traced.raise_for_status()
    assert traced.json()["original"]["selected_cell"] == cell
    for link in traced.json()["inputs"]:
        assert link["target"]["kind"] == "measurement"
        source = client.post(root + "/evidence/trace", json=link["target"])
        source.raise_for_status()
        assert any(use["target"]["id"] == ref for use in source.json()["uses"])


def test_rate_readers_mount_the_same_members_with_three_distinct_denominators(
    foundation_app,
    tmp_path,
):
    import pytest
    from pydantic import ValidationError

    from grammosaic.app.research.user_messages import UserMessage
    from grammosaic.assistant.workflows.tool_feedback import compact
    from grammosaic.research.cited_objects import cited_objects

    client, service = foundation_app
    study, root, owner, _ = setup_study(client, service, COLUMNS)

    def post(endpoint, **args):
        reply = client.post(root + endpoint, json=args)
        reply.raise_for_status()
        return reply.json()

    ref = post("/data-connections/read", kind="coverage", measurement_ids=COLUMNS)["summary"][
        "matched_sample"
    ]["sample_ref"]
    position = dict(sample_ref=ref, column_ids=COLUMNS, cell=["GB079-0", "SCCS787-2"])
    rows = post("/samples/read", sample_ref=ref, view="members", limit=1000)["members"]
    locations = []
    x, y = COLUMNS
    inside = [i for i, r in enumerate(rows) if [r["values"][x], r["values"][y]] == position["cell"]]
    assert len(inside) == 10
    for metric, axis, n in (
        ("row_proportion", x, 17),
        ("column_proportion", y, 27),
        ("joint_proportion", None, 74),
    ):
        all_indices = [
            i
            for i, row in enumerate(rows)
            if not axis or row["values"][axis] == position["cell"][COLUMNS.index(axis)]
        ]
        assert len(all_indices) == n
        table = post("/samples/read", **position, view="table", metric=metric)
        cell = table["selected_cell"]
        assert cell[metric] == pytest.approx(10 / n)
        assert cell["qualifications"] == {"exact_glottocode": 8, "language_to_dialect": 2}
        source = dict(
            tool="exploration.sample",
            data={"value": table},
            status="ok",
            result_ref="result:test",
            input={},
        )
        feedback = compact(source)
        pointer = feedback["selected_ref"].split("#")[1]
        (target,) = cited_objects(source, pointer)
        assert target.sample_reading.metric == metric
        assert all(not previous.overlaps(target) for previous in locations)
        locations.append(target)
        attached = post(
            "/references/read",
            kind="common_sample",
            sample_ref=ref,
            sample_reading=table["sample_reading"],
        )
        assert attached["value"]["selected_cell"] == cell
        # Both the first send and resumed tasks load a decoded JSON payload in strict mode.
        message = dict(
            event_id=1,
            task_id="task",
            generation=1,
            operation_id="op",
            text="这个比例呢？",
            references=[attached],
        )
        saved = UserMessage.model_validate(message, strict=True)
        assert saved.references[0].request.sample_reading == target.sample_reading
        assert UserMessage.model_validate(saved.model_dump(mode="json"), strict=True) == saved
        with pytest.raises(ValidationError):
            UserMessage.model_validate({**message, "generation": "1"}, strict=True)
        assert not attached["value"].get("table")
        reopened = dict(source, tool="workspace.reference", data={"value": attached})
        actions = compact(reopened)
        assert actions["code_file"] == feedback["code_file"]
        assert cited_objects(reopened, actions["selected_ref"].split("#")[1]) == [target]
        assert cited_objects(reopened) == [target]
        assert (
            post("/samples/read", **actions["members_read"]["arguments"])["member_indices"]
            == inside
        )
        offset = 7
        page = post(
            "/samples/read", **actions["denominator_read"]["arguments"], offset=offset, limit=8
        )
        indices = all_indices[offset : offset + 8]
        assert page["member_indices"] == indices
        assert page["in_cell"] == [i in inside for i in indices]
        assert page["members"] == [rows[i] for i in indices]
        receipt = dict(source, data={"value": page})
        view = compact(receipt)["data"]["value"]
        assert view["member_indices_ref"].endswith("/member_indices")
        assert "in_cell" not in view and "member_indices" not in view
        assert view["members"]["preview"][0]["member_index"] == indices[0]
        assert view["members"]["preview"][0]["in_cell"] == (indices[0] in inside)
        (member,) = cited_objects(receipt, "/data/value/members/0")
        assert member.sample_reading.member_index == indices[0]
        trace = post("/evidence/trace", **member.model_dump(mode="json"))["original"]
        assert trace["members"] == [rows[indices[0]]]
        assert {
            name: record["observation_id"] for name, record in trace["source_records"].items()
        } == (rows[indices[0]]["observation_ids"])
        directory = tmp_path / metric
        file = CommonSampleInput.model_validate(actions["code_file"])
        (mounted,) = resolve_files(service, owner, study, [file], directory)
        loaded = json.loads((directory / file.name).read_text())
        assert mounted.provenance["sample_reading"] == loaded["sample_reading"]
        assert loaded["members"] == rows
        assert loaded["numerator_indices"] == inside
        assert loaded["denominator_indices"] == all_indices

    scoped = post(
        "/samples/read",
        view="members",
        exact_only=True,
        metric="row_proportion",
        member_scope="denominator",
        **position,
    )
    assert scoped["sample_ref"] != ref
    assert scoped["selected_cell"]["qualifications"] == {"exact_glottocode": 8}
    assert all(m["qualification"] == "exact_glottocode" for m in scoped["members"])
    for invalid in (
        dict(view="members", member_scope="denominator"),
        dict(view="members", cell=None, metric="row_proportion"),
    ):
        assert client.post(root + "/samples/read", json={**position, **invalid}).status_code == 422
