from types import SimpleNamespace

from grammosaic.assistant.tools.handlers.workspace import ExplorationCompare, WorkspaceTools


def test_comparison_overview_does_not_repeat_member_arrays(monkeypatch):
    value = dict(
        basis="language_equal",
        counts={"shared": 1},
        left={},
        right={},
        shared=[{"identity": "l1"}],
        left_only=[],
        right_only=[],
    )
    monkeypatch.setattr(
        "grammosaic.research.sample_comparison.compare_explorations",
        lambda *a: SimpleNamespace(model_dump=lambda **kw: value),
    )
    ctx = SimpleNamespace(owner="owner", research_id="study")
    host = SimpleNamespace(service=object())
    args = ExplorationCompare(left={"variables": ["m1"]}, right={"variables": ["m2"]})
    overview = WorkspaceTools.exploration_compare(host, ctx, args)["value"]
    assert overview["counts"] == {"shared": 1}
    assert not {"shared", "left_only", "right_only"} & overview.keys()
    detail = WorkspaceTools.exploration_compare(
        host, ctx, args.model_copy(update={"detail": "shared"})
    )["value"]
    assert detail["shared"] == value["shared"]
