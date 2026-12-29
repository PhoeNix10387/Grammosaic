"""A research decision to inspect or freeze support is independent of estimation."""

import json
from uuid import uuid4

from sqlalchemy import func, select

from grammosaic.assistant.workflows.analysis_evidence import EvidenceHandles
from grammosaic.assistant.workflows.reply_links import sample_links
from grammosaic.research.code_inputs import CommonSampleInput, resolve_files
from grammosaic.storage import workspace as storage
from tests.fixtures.foundation import foundation_app as foundation_app
from tests.fixtures.foundation import setup_study


def _counts(service, study):
    with service.database.session() as session:
        return tuple(
            session.scalar(select(func.count()).select_from(t).where(t.research_id == study))
            for t in (
                storage.CommonSampleRow,
                storage.SampleDesignRow,
                storage.CodeRunRow,
            )
        )


def test_support_is_independent_of_fit_and_survives_a_new_reading(foundation_app, tmp_path):
    client, service = foundation_app
    variables = ["grambank:GB079", "dplace:SCCS787", "wals:144F"]
    study, root, owner, materials = setup_study(client, service, variables)
    a, b, _ = [materials[m]["id"] for m in variables]
    uses = [
        {"label": "baseline", "material_ids": [a], "outcome_id": a},
        {"label": "contact", "material_ids": [a, b], "outcome_id": a},
        {"label": "reverse", "material_ids": [b, a], "outcome_id": b},
        {"label": "description", "material_ids": [b, a]},
    ]

    def form(**options):
        response = client.post(root + "/samples/form", json={"uses": uses, **options})
        response.raise_for_status()
        return response.json()

    preview = form(weighting="equal_language")
    assert preview["joint"]["members"] == 74
    assert "sample_ref" not in preview["joint"]
    assert _counts(service, study) == (0, 0, 0)
    uses[1]["material_ids"].reverse()
    options = dict(mode="freeze", preview_id=preview["preview_id"], weighting="equal_language")
    frozen = form(**options)
    assert form(**options) == frozen
    renamed = client.patch(
        root + "/materials/" + a, json={"operation_id": str(uuid4()), "name": "本题结果"}
    )
    renamed.raise_for_status()
    assert form(**options) == frozen
    assert _counts(service, study) == (2, 1, 0)
    baseline, first, second, description = frozen["uses"]
    assert baseline["relative_to_joint"]["comparison"] == "different_unit_or_anchor"
    assert first["sample_ref"] == second["sample_ref"] == description["sample_ref"]
    assert first["outcome_id"] != second["outcome_id"] and description["outcome_id"] is None
    assert len({u["mount"]["name"] for u in frozen["uses"]}) == 4
    joint = frozen["joint"]
    other = form(mode="freeze")
    assert other["design_ref"] != frozen["design_ref"]
    assert other["joint"]["sample_ref"] == joint["sample_ref"]
    assert other["joint"]["total_weight"] == 74
    assert joint["total_weight"] == joint["languages"]
    response = client.post(
        root + "/materials/categories",
        json={
            "operation_id": str(uuid4()),
            "material_id": a,
            "included_codes": ["GB079-0"],
        },
    )
    response.raise_for_status()
    stale = client.post(root + "/samples/form", json={"uses": uses, **options})
    assert stale.status_code == 409
    assert _counts(service, study) == (2, 2, 0)
    assert form()["joint"]["members"] == 17
    read = {"mode": "read", "design_ref": frozen["design_ref"]}
    assert client.post(root + "/samples/form", json=read).json() == frozen
    from grammosaic.assistant.tools.dispatcher import ResearchTools
    from grammosaic.assistant.workflows.runner import CallStep, ResearchAgent

    tools = ResearchTools(service, client.app.state.assistant.config)
    try:
        ctx = tools.begin(owner, study)
        step = CallStep(kind="tool", name="exploration.form", arguments=read)
        result = tools.call(ctx, step.name, ResearchAgent(tools, ctx).call_arguments(step))
        assert result.status == "ok", result.error
        assert result.data["value"] == frozen
    finally:
        tools.close()
    file = CommonSampleInput(**joint["mount"])
    (mounted,) = resolve_files(service, owner, study, [file], tmp_path / "frozen")
    assert mounted.rows == 74
    data = json.loads((tmp_path / "frozen" / file.name).read_bytes())
    assert len(data["members"]) == 74 and data["weighting"] == "equal_language"
    response = client.post(root + "/samples/read", json={"sample_ref": joint["sample_ref"]})
    assert set(response.json()["design_refs"]) == {other["design_ref"], frozen["design_ref"]}

    handles = EvidenceHandles()
    aliases = handles.encode(frozen)
    assert handles.decode(aliases) == frozen
    alias = aliases["design_ref"]
    target = sample_links(service, study, f"查看 `{alias}`", handles)[alias]
    assert target["id"] == joint["sample_ref"]
    assert target["sample_reading"] == {"weighting": "equal_language"}
    new, other_root, *_ = setup_study(client, service, variables[:1])
    assert client.post(other_root + "/samples/form", json=read).status_code == 404
    assert not sample_links(service, new, f"`{alias}`", handles)


def test_same_members_keep_the_question_event_and_counting_rule(foundation_app, tmp_path):
    from collections import Counter
    from math import fsum

    import pytest

    from grammosaic.errors import InvalidInputError
    from grammosaic.research.common_samples import materialize, read_sample_location
    from grammosaic.research.evidence_parts import SampleReading
    from grammosaic.research.sample_validation import sensitivity
    from tests.fixtures.inquiry import ok, save

    client, service = foundation_app
    variables = ["grambank:GB415", "dplace:EA031", "dplace:EA030"]
    study, root, owner, materials = setup_study(client, service, variables)
    outcome, scale, housing = ids = [materials[m]["id"] for m in variables]
    question = save(client, root, {"kind": "question", "text": "礼貌区别在两类社区是否一样常见？"})
    contrast = dict(column=scale, reference="EA031-2", comparison="EA031-4")
    spec = dict(
        label="language",
        material_ids=ids,
        outcome_id=outcome,
        category="GB415-1",
        contrast=contrast,
        denominator="所选社区组中有编码的语言",
    )
    request = dict(
        mode="freeze",
        question_id=question["id"],
        target_population="有对应资料的语言",
        uses=[
            spec,
            dict(spec, label="society", unit="society"),
            dict(spec, label="pair", unit="pair"),
            dict(
                spec,
                label="reverse",
                contrast=dict(column=scale, reference="EA031-4", comparison="EA031-2"),
            ),
        ],
    )
    frozen = ok(client.post(root + "/samples/form", json=request))
    language, society, pair, reverse = frozen["uses"]
    assert len({u["sample_ref"] for u in frozen["uses"]}) == 1
    assert [u["target"]["unit"] for u in frozen["uses"]] == [
        "language",
        "society",
        "pair",
        "language",
    ]
    assert [u["total_weight"] for u in frozen["uses"]] == [268, 317, 317, 268]
    rows = materialize(service, owner, study, language["sample_ref"])["members"]
    counts = Counter(r["language_key"] for r in rows)
    assert counts["grambank:shos1248"] == 15
    assert language["outcome_support"] == dict(
        original_observations=268,
        reused_observations=sum(k > 1 for k in counts.values()),
        most_contributions=15,
    )

    def raw(group, equal):
        parts = [
            (r["values"][outcome] == "GB415-1", 1 / counts[r["language_key"]] if equal else 1)
            for r in rows
            if r["values"][scale] == group
        ]
        top = fsum(w for e, w in parts if e)
        bottom = fsum(w for _, w in parts)
        return top, bottom, top / bottom

    command = dict(
        question="Does weighting matter?",
        baseline=dict(label="a", **language["selection"]),
        alternatives=[dict(label="b", sample_ref=language["sample_ref"], weighting="members")],
        bootstrap_replicates=0,
    )
    compare = sensitivity(service, owner, study, command)
    assert compare["comparison"]["question_version"] == 1
    for equal, estimate in [(True, compare["baseline"]), (False, compare["alternatives"]["b"])]:
        a, b = raw("EA031-4", equal), raw("EA031-2", equal)
        assert estimate["estimate"] == pytest.approx(a[2] - b[2])
        for group in estimate["groups"]:
            top, bottom, _ = raw(group["group"], equal)
            assert group["weight_denominator"] == pytest.approx(bottom)
            assert group["weighted_numerator"] == pytest.approx(top)
    with pytest.raises(InvalidInputError, match="direction"):
        sensitivity(service, owner, study, dict(command, contrast=reverse["target"]["contrast"]))
    flip = sensitivity(
        service, owner, study, dict(command, baseline=dict(label="a", **reverse["selection"]))
    )
    assert flip["baseline"]["estimate"] == pytest.approx(-compare["baseline"]["estimate"])
    reading = dict(
        view="table",
        **language["selection"],
        column_ids=[scale, outcome],
        cell=["EA031-4", "GB415-1"],
        metric="row_proportion",
    )
    cell = ok(client.post(root + "/samples/read", json=reading))
    assert cell["comparison"] == compare["comparison"]
    assert cell["selected_cell"]["row_proportion"] == pytest.approx(raw("EA031-4", True)[2])
    loc = SampleReading.model_validate(cell["sample_reading"])
    assert (
        read_sample_location(service, owner, study, language["sample_ref"], loc)["comparison"]
        == cell["comparison"]
    )
    (mount,) = resolve_files(
        service, owner, study, [CommonSampleInput(**language["mount"])], tmp_path / "inputs"
    )
    assert mount.provenance["comparison"] == cell["comparison"]
    assert mount.provenance["sample_reading"]["design"] == language["selection"]["design"]
    assert mount.provenance["weighting"] == "equal_language"
    from grammosaic.research.contribution_readings import exposure_axis

    with pytest.raises(InvalidInputError, match="jointly"):
        exposure_axis(json.loads((tmp_path / "inputs" / language["mount"]["name"]).read_text()))
    exposure = (
        "Sensitivity only, treat the matched environments as equal influences on the log odds"
    )
    assumed = ok(
        client.post(
            root + "/samples/form", json=dict(request, uses=[dict(spec, joint_exposure=exposure)])
        )
    )["uses"][0]
    assert assumed["sample_ref"] == language["sample_ref"]
    file = CommonSampleInput(**assumed["mount"])
    (mounted,) = resolve_files(service, owner, study, [file], tmp_path / "exposure")
    data = json.loads((tmp_path / "exposure" / file.name).read_text())
    assert mounted.provenance["comparison"]["joint_exposure"] == exposure
    assert data["outcome_support"] == language["outcome_support"]
    axis, y = exposure_axis(data)
    assert len(axis.keys) == 317 and len(y) == len(axis.units) == 268
    assert axis.project([1] * 317) == pytest.approx([1] * 268)
    assert axis.expectations(
        [[0] * 317], family="bernoulli", interpretation="joint_exposure"
    ).shape == (1, 268)
    data["members"][-1]["observation_ids"][outcome] = "different"
    data["members"].append(
        {**data["members"][-1], "society_key": "other", "observation_ids": {outcome: "new"}}
    )
    with pytest.raises(InvalidInputError, match="one identified"):
        exposure_axis(data)
    other = save(client, root, {"kind": "question", "text": "其他测量？"})
    plan = dict(
        kind="comparison",
        name="试算",
        reason="核对重复计数",
        target="有区分的语言比例",
        design=language["selection"]["design"],
        question_id=question["id"],
        baseline=dict(label="按语言"),
        alternatives=[dict(label="按行")],
    )
    save(client, root, {"kind": "question", "text": "另一个时间段呢？"}, question)
    assert save(client, root, plan)["compared_question_version"] == 1
    from tests.fixtures.workspace import op

    assert (
        client.post(
            root + "/inquiry", json=op(content=dict(plan, question_id=other["id"]))
        ).status_code
        == 400
    )
    stale = dict(request, preview_id=frozen["preview_id"])
    assert client.post(root + "/samples/form", json=stale).status_code == 409
