# ruff: noqa: F401,F811
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError

from grammosaic.app.storage import CodeFileRevisionRow, CodeRunRow
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError, StaleVersionError
from grammosaic.research import code_workspace as workspace
from tests.fixtures.workspace import clients, create


@pytest.fixture
def study(clients):
    a, b, _ = clients
    owner, foreign_owner = [c.get("/api/auth/me").json()["id"] for c in (a, b)]
    return (
        a.app.state.research,
        owner,
        create(a)["id"],
        foreign_owner,
        create(b)["id"],
    )


def test_edit_creates_immutable_revisions_and_snapshot_pins_all_scripts(study):
    service, owner, research, *_ = study
    args = service, owner, research
    original = workspace.save_file(*args, "main.py", text="import helper\nprint(helper.VALUE)\n")
    helper = workspace.save_file(*args, "helper.py", text="VALUE = 1\n")
    snapshot = workspace.WorkspaceSnapshot(
        entry="main.py", files={"main.py": original["revision"], "helper.py": helper["revision"]}
    )

    changed = workspace.save_file(
        *args, "helper.py", base_revision=helper["revision"], old_text="1", new_text="2"
    )
    assert changed["revision"] != helper["revision"]
    assert helper["generation"] == 1
    assert helper["parent_revision"] is None
    assert changed["generation"] == 2
    assert changed["parent_name"] == "helper.py"
    assert changed["parent_revision"] == helper["revision"]
    assert workspace.list_files(*args) == [changed, original]
    assert workspace.read_file(*args, "main.py", start_line=2, line_count=1)["text"] == (
        "print(helper.VALUE)\n"
    )
    assert workspace.read_file(*args, "helper.py", helper["revision"])["text"] == "VALUE = 1\n"
    assert workspace.read_file(*args, "helper.py")["text"] == "VALUE = 2\n"
    assert workspace.resolve_snapshot(*args, snapshot) == (
        {"main.py": "import helper\nprint(helper.VALUE)\n", "helper.py": "VALUE = 1\n"},
        None,
    )


def test_forks_keep_run_provenance_and_require_study_access(study):
    service, owner, research, foreign_owner, foreign_research = study
    args = service, owner, research
    run_id, operation_id = uuid4().hex, uuid4().hex
    helper = workspace.save_file(*args, "helper.R", text="VALUE <- 1\n")
    previous_entry = workspace.save_file(*args, "original.R", text="source('helper.R')\n")
    original_snapshot = {
        "entry": "original.R",
        "files": {"original.R": previous_entry["revision"], "helper.R": helper["revision"]},
    }
    with service.database.session() as session:
        session.add(
            CodeRunRow(
                id=run_id,
                operation_id=operation_id,
                research_id=research,
                payload={
                    "code": "source('helper.R')\n",
                    "language": "r",
                    "workspace_snapshot": original_snapshot,
                },
            )
        )
        session.commit()

    imports = workspace.save_file(*args, "analysis.R", from_run_id=run_id)
    assert imports["workspace_snapshot"] == original_snapshot
    assert imports["source_run_id"] == run_id
    assert imports["parent_name"] == previous_entry["name"]
    assert imports["parent_revision"] == previous_entry["revision"]
    copied = workspace.save_file(
        *args, "replication.R", from_name="analysis.R", from_revision=imports["revision"]
    )
    assert copied["source_run_id"] == run_id
    assert copied["parent_name"] == "analysis.R"
    assert copied["parent_revision"] == imports["revision"]
    assert workspace.read_file(*args, "replication.R")["text"] == "source('helper.R')\n"
    with pytest.raises(NotFoundError):
        workspace.save_file(
            service, foreign_owner, foreign_research, "analysis.R", from_run_id=run_id
        )
    with pytest.raises(NotFoundError):
        workspace.list_files(service, foreign_owner, research)
    with pytest.raises(NotFoundError):
        workspace.read_file(*args, "replication.R", imports["revision"])
    workspace.save_file(service, foreign_owner, foreign_research, "analysis.R", text="")
    with pytest.raises(NotFoundError):
        workspace.resolve_snapshot(
            service,
            foreign_owner,
            foreign_research,
            workspace.WorkspaceSnapshot(
                entry="analysis.R", files={"analysis.R": imports["revision"]}
            ),
        )


def test_fork_from_historical_script_preserves_ancestry_without_a_run(study):
    service, owner, research, *_ = study
    args = service, owner, research
    original = workspace.save_file(*args, "main.py", text="value = 1\n")
    workspace.save_file(
        *args, "main.py", base_revision=original["revision"], old_text="1", new_text="2"
    )
    fork = workspace.save_file(
        *args, "fork.py", from_name="main.py", from_revision=original["revision"]
    )
    assert fork["source_run_id"] is None
    assert fork["generation"] == 1
    assert workspace.read_file(*args, "fork.py")["text"] == "value = 1\n"
    assert workspace.read_file(*args, fork["parent_name"], fork["parent_revision"])["text"] == (
        "value = 1\n"
    )


def test_literal_edits_reject_overlapping_matches_and_competing_writers(study):
    service, owner, research, *_ = study
    args = service, owner, research
    original = workspace.save_file(*args, "main.py", text="a = 'aaa'\n")
    with pytest.raises(InvalidInputError):
        workspace.save_file(
            *args, "main.py", base_revision=original["revision"], old_text="aa", new_text="b"
        )
    with pytest.raises(ConflictError):
        workspace.save_file(*args, "main.py", text="duplicate")

    def edit(value):
        try:
            return workspace.save_file(
                *args, "main.py", base_revision=original["revision"], old_text="aaa", new_text=value
            )
        except StaleVersionError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit, ("first", "second")))
    assert [result for result in results if result] == workspace.list_files(*args)
    assert results.count(None) == 1


def test_withdrawn_revisions_keep_snapshot_but_yield_active_head(study):
    service, owner, research, *_ = study
    args = service, owner, research
    original = workspace.save_file(*args, "main.py", text="value = 1\n")
    withdrawn = workspace.save_file(
        *args, "main.py", base_revision=original["revision"], old_text="1", new_text="2"
    )
    with service.database.session() as session:
        session.get(CodeFileRevisionRow, withdrawn["revision"]).withdrawn = True
        session.commit()
    assert workspace.list_files(*args) == [original]
    assert workspace.read_file(*args, "main.py", withdrawn["revision"])["text"] == "value = 2\n"
    assert workspace.read_file(*args, "main.py")["text"] == "value = 1\n"
    saved = workspace.save_file(
        *args, "main.py", base_revision=original["revision"], old_text="1", new_text="3"
    )
    assert workspace.list_files(*args) == [saved]


@pytest.mark.parametrize(
    "name", ["../main.py", "x/sub/main.py", "x/../main.py", "/main.py", r"x\main.py", ".hidden.py", "main.txt"]
)
def test_workspace_requires_scoped_safe_script_names(study, name):
    service, owner, research, *_ = study
    with pytest.raises(InvalidInputError):
        workspace.save_file(service, owner, research, name, text="")
    with pytest.raises(ValidationError):
        workspace.WorkspaceSnapshot(entry=name, files={name: "saved"})
