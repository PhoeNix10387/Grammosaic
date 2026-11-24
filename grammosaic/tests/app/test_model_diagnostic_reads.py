"""Owned diagnostic reads reuse original domain values without calculation."""

import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from grammosaic.app.research.discussion_contracts import PredictiveDiscussion
from grammosaic.app.research.discussions import freeze_discussion
from grammosaic.errors import ConflictError
from grammosaic.modeling.methods import additive_service
from research_methods.models.binary.predictive_types import PredictiveCheck
from tests.fixtures.assistant.frozen_reviews import (
    frozen as frozen,
)
from tests.fixtures.data.preparation import sources as sources  # noqa: F401
from tests.fixtures.modeling.additive_owned import additive_owned as additive_owned  # noqa: F401
from tests.fixtures.modeling.predictive_review import request
from tests.fixtures.workspace import clients as clients  # noqa: F401


def test_predictive_saved_read_and_absence_keep_owner_and_result_binding(
    additive_owned, monkeypatch
):
    o = additive_owned
    url = o.root + "/inputs/input-job/predictive/posterior"
    params = {
        "input_id": o.input_id,
        "result_handle": "saved-result",
        "content_result_id": o.result_id,
    }
    absent = o.a.get(url, params=params)
    assert absent.status_code == 200, absent.text
    assert absent.json()["status"] == "not_performed"
    assert absent.json()["value"] is None
    assert o.b.get(url, params=params).status_code == 404
    assert o.a.get(url, params={**params, "content_result_id": "wrong"}).status_code == 409
    # Explicitly synthetic saved summary: exercises the real saved reader, no draws or fit.
    value = request(input_id=o.input_id, result_id=o.result_id)
    directory = o.run_dir / "predictive" / "posterior"
    directory.mkdir(parents=True)
    (directory / "state.json").write_text(
        json.dumps(
            {
                "status": "complete",
                "input_id": o.input_id,
                "result_id": o.result_id,
            }
        )
    )
    (directory / "request.json").write_text(
        json.dumps(
            {
                "kind": value.kind,
                "expected_input_id": value.input_id,
                "expected_result_id": value.result_id,
                "result_directory": str(o.run_dir),
                "draws": value.draw_count,
                "seed": value.seed,
                "replication_law": value.replication_law,
                "replication_version": value.replication_version,
            }
        )
    )
    (directory / "review.json").write_text(value.model_dump_json())
    monkeypatch.setattr(
        additive_service,
        "result_view",
        lambda *a, **k: pytest.fail("Predictive reads must not compose unrelated result views"),
    )
    reads = Counter()
    read_text, read_bytes = Path.read_text, Path.read_bytes

    def count_read(read):
        def wrapped(path, *args, **kwargs):
            if path.parent == directory:
                reads[path.name] += 1
            return read(path, *args, **kwargs)

        return wrapped

    monkeypatch.setattr(Path, "read_text", count_read(read_text))
    monkeypatch.setattr(Path, "read_bytes", count_read(read_bytes))
    response = o.a.get(url, params=params)
    assert response.status_code == 200, response.text
    assert response.json()["value"] == value.model_dump(mode="json")
    assert reads == {"request.json": 1, "state.json": 1, "review.json": 1}
    group = value.groups[0]
    discussion = PredictiveDiscussion(
        kind="predictive",
        input_job_id="input-job",
        input_id=o.input_id,
        prediction_kind="posterior",
        result_handle="saved-result",
        content_result_id=o.result_id,
        group={
            "dimension": group.dimension,
            "variable_id": group.variable_id,
            "value": group.value,
        },
    )
    frozen, view = freeze_discussion(
        o.a.app.state.relationships.research, o.owner, o.research["id"], discussion, {}
    )
    assert frozen["value"] == response.json()
    assert frozen["selected_group_index"] == 0
    assert frozen["changes_scope"] is False
    assert view["analysis_input_id"] == o.input_id
    check = PredictiveCheck(
        check_id="category:x:one:two",
        kind="category_contrast",
        status="available",
        label="One minus two",
        variable_id="x",
        statistic=value.groups[0].event_fraction,
        unit="rate_difference",
        definition="Same-replication difference in observed-design category rates.",
        support={"category_a": "one", "category_b": "two"},
    )
    with_check = value.model_copy(update={"checks": (check,)})
    (directory / "review.json").write_text(with_check.model_dump_json())
    check_discussion = discussion.model_copy(update={"group": None, "check_id": check.check_id})
    frozen_check, _ = freeze_discussion(
        o.a.app.state.relationships.research, o.owner, o.research["id"], check_discussion, {}
    )
    assert frozen_check["selected_check_id"] == check.check_id
    assert frozen_check["selected_group_index"] is None
    assert frozen_check["value"]["value"]["checks"] == [check.model_dump(mode="json")]
    with pytest.raises(ConflictError):
        freeze_discussion(
            o.a.app.state.relationships.research,
            o.owner,
            o.research["id"],
            check_discussion.model_copy(update={"check_id": "another-result-check"}),
            {},
        )
    with pytest.raises(ValidationError):
        PredictiveDiscussion.model_validate({**discussion.model_dump(), "check_id": check.check_id})
    with pytest.raises(ConflictError):
        freeze_discussion(
            o.a.app.state.relationships.research,
            o.owner,
            o.research["id"],
            discussion.model_copy(
                update={"group": discussion.group.model_copy(update={"value": "not-present"})}
            ),
            {},
        )
    state_path = directory / "state.json"
    complete = state_path.read_bytes()
    state_path.write_text(json.dumps({"status": "stopped"}))
    assert o.a.get(url, params=params).status_code == 409
    state_path.write_bytes(complete)
    with (o.run_dir / "result.json").open("ab") as stream:
        stream.write(b"\n")
    assert o.a.get(url, params=params).status_code == 409
