"""Check actual documentation links without depending on installed research assets."""

from scripts.check.docs import check, references


def test_markdown_links_ignore_code_and_preserve_explicit_anchors(tmp_path):
    path = tmp_path / "note.md"
    path.write_text(
        '<a id="glossary"></a>\n\n# Glossary\n\n'
        "[jump](#glossary)\n\n`[not a link](absent.md)`\n\n"
        "```markdown\n[not a link](also-absent.md)\n```\n\n"
        "| Field | Source |\n|---|---|\n| value | [source](source.md#definition) |\n"
    )
    ids, links = references(path)
    assert set(ids) == {"glossary", "glossary-1"}
    assert links == ["#glossary", "source.md#definition"]


def test_documentation_check_reports_missing_files_and_anchors(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Instructions\n")
    guide = tmp_path / "docs/design/guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text('# Guide\n\n<a id="definition"></a>\n')
    entry = tmp_path / "README.md"
    entry.write_text("[guide](docs/design/guide.md#definition)\n")
    assert check(tmp_path) == []

    entry.write_text(
        "[missing anchor](docs/design/guide.md#absent)\n"
        "[missing file](docs/absent.md)\n"
    )
    errors = check(tmp_path)
    assert len(errors) == 2
    assert any("missing anchor" in error for error in errors)
    assert any("missing link" in error for error in errors)
