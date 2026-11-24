import json

import pytest

from research_literature.commands.watch_refinement import discover


def test_only_completed_matching_unclaimed_sources(tmp_path):
    p = tmp_path / "doc"
    p.mkdir()
    (p / "input.json").write_text(
        json.dumps({"document_id": "a", "sha256": "abc", "tier": "advanced"})
    )
    (p / "document.json").write_text(json.dumps({"is_full_document": True, "pages": [{}, {}]}))
    expected = {"a": {"sha256": "abc", "pages": 2}}
    assert discover(tmp_path, expected, set()) == []
    (p / "complete.json").write_text("{}")
    assert discover(tmp_path, expected, {"a"}) == []
    assert discover(tmp_path, expected, set())[0]["document_id"] == "a"
    expected["a"]["pages"] = 3
    with pytest.raises(ValueError, match="page coverage"):
        discover(tmp_path, expected, set())


@pytest.mark.parametrize("state,expected", [("complete", 1), ("stopped", 1)])
def test_terminal_parse_without_outputs_exits(tmp_path, state, expected):
    from types import SimpleNamespace

    from research_literature.commands import watch_refinement

    parse_run = tmp_path / "parse"
    (parse_run / "advanced").mkdir(parents=True)
    manifest = parse_run / "manifest.json"
    manifest.write_text(json.dumps({"files": [{"tier": "advanced", "document_id": "a"}]}))
    (parse_run / "advanced/status.json").write_text(
        json.dumps(
            {
                "state": state,
                "complete": ["a"],
                "failed": [],
                "remaining": 0,
            }
        )
    )
    args = SimpleNamespace(
        run=tmp_path / "watch",
        stage=tmp_path / "stage",
        output=tmp_path / "refined",
        manifest=manifest,
        monitor=None,
        runner=None,
        parse_run=parse_run,
        initial_sources=None,
        selection_baseline=None,
        interval=1,
    )
    assert watch_refinement.main(args) == expected
    assert json.loads((args.run / "attention.json").read_text())["reason"] == (
        "parse_terminal_without_all_refinements"
    )


def test_watch_stop_never_dispatches(tmp_path):
    from types import SimpleNamespace

    from research_literature.commands import watch_refinement

    parse_run = tmp_path / "parse"
    parse_run.mkdir()
    manifest = parse_run / "manifest.json"
    manifest.write_text('{"files": []}')
    run = tmp_path / "watch"
    run.mkdir()
    (run / "STOP").touch()
    args = SimpleNamespace(
        run=run,
        stage=tmp_path / "stage",
        output=tmp_path / "refined",
        manifest=manifest,
        monitor=None,
        runner=None,
        parse_run=parse_run,
        initial_sources=None,
        selection_baseline=None,
        interval=1,
    )
    assert watch_refinement.main(args) == 0
    assert not (run / "complete.json").exists()
