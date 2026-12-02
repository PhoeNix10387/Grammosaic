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
    guide = tmp_path / "docs/implementation/guide.md"
    guide.parent.mkdir(parents=True)
    guide.write_text('# Guide\n\n<a id="definition"></a>\n')
    entry = tmp_path / "README.md"
    entry.write_text("[guide](docs/implementation/guide.md#definition)\n")
    assert check(tmp_path) == []

    entry.write_text(
        "[missing anchor](docs/implementation/guide.md#absent)\n"
        "[missing file](docs/absent.md)\n"
    )
    errors = check(tmp_path)
    assert len(errors) == 2
    assert any("missing anchor" in error for error in errors)
    assert any("missing link" in error for error in errors)


def test_four_project_checkout_checks_authored_docs_without_reading_source_snapshots(tmp_path):
    app = tmp_path / "grammosaic"
    app.mkdir()
    (app / "AGENTS.md").touch()
    (app / "README.md").touch()
    (tmp_path / "README.md").write_text("[guide](research-literature/docs/reading.md)")
    for name in ("research-data", "research-literature", "research-methods"):
        project = tmp_path / name
        project.mkdir()
        (project / "pyproject.toml").touch()
        (project / "README.md").touch()
    notes = tmp_path / "research-literature/docs"
    notes.mkdir()
    guide = notes / "reading.md"
    guide.write_text("[local run](../../grammosaic/runtime/example.md)")
    source = tmp_path / "research-data/databases/wals/original/upstream"
    source.mkdir(parents=True)
    (source / "README.md").write_text("[upstream link](not-installed.md)")
    assert check(app) == [
        "research-literature/docs/reading.md: missing link ../../grammosaic/runtime/example.md"
    ]
    guide.write_text("[workbench](../../grammosaic/README.md)")
    assert check(app) == []


def test_local_records_are_checked_separately(tmp_path):
    (tmp_path / "AGENTS.md").touch()
    (tmp_path / "README.md").touch()
    archive = tmp_path / "runtime/development/project-records"
    archive.mkdir(parents=True)
    (archive / "verification.md").write_text("[result](missing.json)")
    assert check(tmp_path) == []
    assert len(check(tmp_path, records=True)) == 1
