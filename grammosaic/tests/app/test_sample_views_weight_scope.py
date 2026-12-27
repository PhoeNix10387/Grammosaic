"""Check the saved sampling design and both readers against the original weights."""

import json

from grammosaic.research import code, code_results
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def test_weight_scope_is_available_without_reconstructing_it_from_sampled_rows(clients):
    client, *_ = clients
    scope = client.app.state.research, client.get("/api/auth/me").json()["id"], create(client)["id"]
    script = """
from research_methods.sensitivity import compare_sensitivity
from grammosaic.research.sample_views import write_draws

rows = [
    dict(unit_key=str(i), language_id=language, group=group, value=i, weight=1)
    for i, (language, group) in enumerate(zip("abcdecc", "AABBCDC"))
]
other = [dict(row, weight=w) for row, w in zip(rows[:5], [0.5, 1, 2.5, 3, 1])]
result = compare_sensitivity(rows, {"custom": other}, target_key="measure",
    contrast=("A", "B"), fixed_reference=True, bootstrap_replicates=15, keep_draws=True)
trace = result["alternatives"]["custom"]["bootstrap"]["trace"]
write_draws(trace["frame"], trace["series"], quantity="两组均值差",
            targets={key:"B 减 A" for key in trace["series"]})
"""
    run = code.execute(*scope, code.CodeCommand(**op(title="抽样", language="python", code=script)))
    assert run.status == "succeeded", (run.error, run.stderr)
    reading = code_results.read_results(*scope, run.id, "sampling.science.json")
    assert not reading.unreadable
    base, alt, delta = reading.items
    assert "7 条记录中计入 4 条" in base.scope and "权重合计 4" in base.scope
    assert "3 条属于其他组" in base.scope and "1 种语言" in base.scope
    assert "5 条记录中计入 4 条" in alt.scope and "权重合计 7" in alt.scope
    assert "1 条属于其他组" in alt.scope and "1 种语言" not in alt.scope
    assert "原方案" in delta.scope and "对照方案" in delta.scope
    for item in reading.items:
        assert "只重抽比较组" in item.scope
        assert "不重新分配" in item.weighting and "平分" not in item.weighting
        assert item.values["frame_rows"] == 2
    assistant = code_results.assistant_reading(reading, detailed=True)["items"]
    for item, text in zip(reading.items, assistant, strict=True):
        assert (text["scope"], text["weighting"]) == (item.scope, item.weighting)
    path, _ = code.read_artifact(*scope, run.id, "sampling.sampling.json")
    plan = json.loads(path.read_text())["designs"][2]["design"]
    support = plan["inference"]["support"]
    assert support["baseline"]["weight_scope"]["excluded"]["other_group"] == {
        "rows": 3,
        "weight": 3,
        "shared_languages": 1,
    }
    assert [arm["weight_denominator"] for arm in support["alternative"]["arms"]] == [1.5, 5.5]


def test_equal_counts_share_one_description_without_claiming_the_same_members(tmp_path):
    from research_methods.sensitivity import compare_sensitivity

    from grammosaic.research.sample_views import write_draws

    def sample(keys, scale):
        return [
            dict(unit_key=k, language_id=k[0], group=g, value=i, weight=scale)
            for i, (k, g) in enumerate(zip(keys, "AABBC", strict=True))
        ]

    before = sample(["a", "b", "c", "d", "d2"], 1)
    after = sample(["e", "f", "g", "h", "e2"], 0.5)
    for label, change in [("overlap", False), ("other", True)]:
        if change:
            after[-1]["language_id"] = "i"
        result = compare_sensitivity(
            before,
            {"custom": after},
            target_key="measure",
            contrast=("A", "B"),
            bootstrap_replicates=15,
            keep_draws=True,
        )
        trace = result["alternatives"]["custom"]["bootstrap"]["trace"]
        reading = write_draws(
            trace["frame"],
            trace["series"],
            quantity="差值",
            targets={k: k for k in trace["series"]},
            prefix=label,
            directory=tmp_path,
        )
        delta = reading.items[-1].scope
        assert delta.count("5 条记录中计入 4 条") == (2 if change else 1)
        assert "同一批" not in delta
        assert delta.count("1 种语言") == 1
        if not change:
            assert "原方案权重合计 4，对照方案为 2" in delta
