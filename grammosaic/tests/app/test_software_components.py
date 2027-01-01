"""Use the actual project interpreter, package paths and R bindings for the examples."""

import pytest
from research_methods.method_references import method_references, reference_by_url

from grammosaic.research import code
from grammosaic.research.software_components import components
from tests.fixtures.analysis_runs import wait_for_code
from tests.fixtures.research_archives import packed, send
from tests.fixtures.workspace import clients as clients
from tests.fixtures.workspace import create, op


def examples(query="", limit=5):
    offset = 0
    results = []
    while offset is not None:
        page = components(query, offset=offset, limit=limit)
        results.extend(page["results"])
        offset = page["next_offset"]
        assert offset is None or offset == len(results)
    assert len(results) == page["total"]
    return results


def test_find_components_by_language_method_and_dependency():
    items = examples(limit=2)
    assert items == examples(limit=5)
    assert len(components(limit=20)["results"]) <= 5
    assert examples("research-methods") == items
    assert len({x["call"] for x in items}) == len(items)
    assert {x["language"] for x in items} == {"r", "python"}
    for item in items:
        assert item in examples(item["call"])
        assert item["diagnostic"]
        for source in item["method_references"]:
            assert source == reference_by_url(source["url"])
    (cluster,) = examples("Python standard error")
    assert cluster["call"] == "research_methods.dependence.inference.ClusterDesign"
    assert cluster["method_references"] == method_references("cluster-variance")
    (features,) = examples("feature_partitions")
    assert features["call"] == "research_methods.feature_support.feature_partitions"
    (audit,) = examples("audit_holdout")
    assert examples("CLDF source") == [audit]
    assert audit["requires"] == ["research-methods", "research-data"]
    assert audit["method_references"] == method_references(
        "blocked-validation", "prediction-leakage", "nested-selection"
    )
    (support,) = examples("group_deletions")
    assert support["method_references"] == method_references(
        "direct-standardization", "rate-decomposition"
    )
    (mesh,) = examples("R fmesher")
    assert mesh["call"] == "spherical_spde"
    assert "RESEARCH_METHODS_R" in mesh["example"]
    assert not examples("python fmesher")
    assert not examples("unlisted_call")
    assert components(offset=len(items))["next_offset"] is None
    with pytest.raises(ValueError):
        components(limit=0)


@pytest.mark.parametrize(
    "language, argv, extension, expected",
    [
        (
            "python",
            ["python", "-c", 'import glob, runpy\nfor f in glob.glob("*.py"): runpy.run_path(f)'],
            "py",
            ["0.75 0.1875 2", "1.5 0.5", "violated [{'value': 'w'"],
        ),
        (
            "r",
            ["sh", "-ec", 'for file in *.R; do Rscript --vanilla "$file"; done'],
            "R",
            ["9 5 9", '"warning"'],
        ),
    ],
)
def test_examples_run_independently_in_a_direct_project_command(
    clients,
    language,
    argv,
    extension,
    expected,
):
    client, _, _ = clients
    rid = create(client)["id"]
    scope = client.app.state.research, client.get("/api/auth/me").json()["id"], rid
    items = examples(language)
    assert items and all(x["language"] == language for x in items)
    files = [(f"{i}.{extension}", x["example"].encode()) for i, x in enumerate(items)]
    response = send(client, rid, packed(*files))
    assert response.status_code == 200, response.text
    project = response.json()["project"]
    run = code.execute(
        *scope,
        op(
            title="Component examples",
            language=language,
            project=dict(project_id=project["id"], revision=project["revision"], argv=argv),
        ),
    )
    result = wait_for_code(scope, run)
    assert result.status == "succeeded", (result.error, result.stderr)
    for output in expected:
        assert output in result.stdout
