"""Synthetic host failures and delegated retries retain their actual meaning."""

import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from grammosaic.app.preparations.review import FrozenAccessError
from grammosaic.app.relationships.service import RelationshipService
from grammosaic.assistant.tools.contracts import Model
from grammosaic.assistant.tools.dispatcher import ResearchTools
from grammosaic.assistant.tools.types import Invocation, Tool
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import (
    AssetChangedError,
    ConflictError,
    InvalidAuthorizationError,
    StaleVersionError,
)
from tests.fixtures.assistant.native import response as native_response


class Value(Model):
    number: int


def synthetic_tools(handler):
    tools = object.__new__(ResearchTools)
    tools.retrieval = None
    tools.check = lambda ctx: None
    tools.check_source = lambda name, arguments=None: None
    tools.resource_versions = lambda: {}
    tools.tools = {"synthetic": Tool("synthetic", "Synthetic", Value, Value, handler)}
    return tools


def dispatch(handler, arguments):
    tools = synthetic_tools(handler)
    ctx = Invocation("owner", "research", {"evidence": "synthetic"})
    return tools.call(ctx, "synthetic", arguments)


def test_input_and_host_contract_errors_are_different():
    assert dispatch(lambda *a: {"number": 1}, {"number": "bad"}).error.code == "invalid_input"
    result = dispatch(lambda *a: {"number": "bad"}, {"number": 1})
    assert result.error.code == "internal_error"
    assert "number" in result.error.message


@pytest.mark.parametrize("error", [ValueError, RuntimeError, KeyError, OSError])
def test_unclassified_host_failure_is_not_a_model_reference_error(error):
    def fail(*args):
        raise error("private runtime path")

    result = dispatch(fail, {"number": 1})
    assert result.error.code == "internal_error"
    assert "private runtime path" not in result.error.message


@pytest.mark.parametrize("error", [AssetChangedError, FrozenAssetChangedError])
def test_changed_asset_has_typed_reference_feedback(error):
    def fail(*args):
        raise error("Frozen asset changed")

    result = dispatch(fail, {"number": 1})
    assert result.error.code == "invalid_reference"
    assert result.data == {"public_error": "data_asset_changed"}


@pytest.mark.parametrize("error", [FrozenAssetChangedError, ValueError])
def test_research_exploration_preserves_asset_and_host_error_identity(monkeypatch, error):
    from contextlib import nullcontext

    from grammosaic.research.workspace import ResearchService

    service = object.__new__(ResearchService)
    service.database = NS(session=lambda: nullcontext(object()))
    service.owned = Mock(return_value=NS(payload={}))
    service.preparations = NS(assets=NS(ready=lambda: object()))
    service.evidence = object()
    service.exploration_assets = lambda: object()
    monkeypatch.setattr(
        "grammosaic.research.measurement_interpretations.exploration_inputs", lambda *_: []
    )
    monkeypatch.setattr("grammosaic.research.transforms.saved_products", lambda *_: {})

    def fail(*args, **kwargs):
        raise error("synthetic read failure")

    monkeypatch.setattr("grammosaic.research.material_description.describe_materials", fail)
    expected = AssetChangedError if error is FrozenAssetChangedError else ValueError
    with pytest.raises(expected) as failure:
        service.read_exploration("owner", "research", {"variables": ["material:synthetic"]})
    assert type(failure.value) is expected
    if error is FrozenAssetChangedError:
        assert isinstance(failure.value.__cause__, FrozenAssetChangedError)


def test_document_id_from_another_reader_is_recoverable():
    from research_literature.errors import LiteratureDocumentNotFound

    def fail(*args):
        raise LiteratureDocumentNotFound("not selected")

    result = dispatch(fail, {"number": 1})
    assert result.error.code == "not_found"
    assert "original reader" in result.error.message


def test_authorization_error_has_typed_feedback():
    def fail(*args):
        raise InvalidAuthorizationError("Current request excludes execution")

    assert dispatch(fail, {"number": 1}).error.code == "invalid_authorization"


@pytest.mark.parametrize(
    ("error", "code"), [(ConflictError, "conflict"), (StaleVersionError, "stale_version")]
)
def test_state_conflicts_are_classified_by_binding_and_keep_detail(error, code):
    diagnostic = "Check the original code run status before saving a chart."

    def fail(*args):
        raise error(diagnostic)

    result = dispatch(fail, {"number": 1})
    assert result.error.code == code
    assert result.error.message == diagnostic


def test_pending_frozen_preparation_gives_status_feedback():
    def fail(*args):
        raise FrozenAccessError("preparation_not_ready")

    result = dispatch(fail, {"number": 1})
    assert result.error.code == "conflict"
    assert "Read its current status" in result.error.message
    assert result.data["public_error"] == "preparation_not_ready"


def test_native_loop_repairs_a_mixed_scope_conflict():
    from grammosaic.assistant.workflows.runner import ResearchAgent, TaskRequirements
    from grammosaic.research.materials import derive_scope

    materials = [
        {
            "name": f"Material {index}",
            "measurement": {"id": f"grambank:GB00{index}", "sha256": "synthetic"},
            "scope": {"kind": "language", "family_roots": [f"clade{index}"]},
        }
        for index in (1, 2)
    ]

    def check_scope(ctx, args):
        derive_scope(materials[: args.number])
        return {"number": args.number}

    research = {"evidence": "synthetic"}
    tools = synthetic_tools(check_scope)
    tools.service = NS(assistant_state=lambda *_: research)
    ctx = Invocation("owner", "research", research)
    agent = ResearchAgent(tools, ctx, TaskRequirements(allowed_tools=["synthetic"]))
    requests = []

    async def respond(**kwargs):
        requests.append(kwargs["input"])
        count = len(requests)
        if count <= 2:
            return native_response(
                {
                    "step": {
                        "kind": "tool",
                        "name": "synthetic",
                        "arguments": {"number": 3 - count},
                    }
                }
            ), {}
        return native_response({"step": {"kind": "answer", "text": "One scope was read."}}), {}

    result = asyncio.run(agent.run(NS(respond=respond), {}))
    assert result["text"] == "One scope was read."
    feedback = next(item for item in requests[1] if item.get("type") == "function_call_output")
    error = json.loads(feedback["output"])["error"]
    assert error["code"] == "conflict"
    assert "同侧材料范围不一致" in error["message"]
    assert "Material 1, Material 2" in error["message"]
    assert [entry["result"]["status"] for entry in ctx.trace] == ["error", "ok"]


@pytest.mark.parametrize("field", ["variables", "sample_variables"])
@pytest.mark.parametrize("bad_id", ["grambank:GB059", "material:foreign", "draft:removed"])
def test_unknown_exploration_material_is_correctable_without_losing_owned_or_version_checks(
    monkeypatch,
    field,
    bad_id,
):
    from contextlib import nullcontext

    from grammosaic.assistant.tools.contracts import ObjectOutput
    from grammosaic.assistant.tools.handlers.workspace import ExplorationRead
    from grammosaic.research.workspace import ResearchService

    material = {
        "id": "material:current",
        "measurement": {"id": "grambank:GB059", "sha256": "synthetic"},
        "name": "Current material",
        "scope": {"kind": "language"},
    }
    research = {"evidence": "original-evidence"}
    service = object.__new__(ResearchService)
    service.get = lambda *_: research
    service.database = NS(session=lambda: nullcontext(object()))
    service.owned = Mock(return_value=NS(payload={"materials": [material], "trial": None}))
    service.preparations = NS(assets=NS(ready=lambda: object()))
    service.evidence = object()
    service.exploration_assets = lambda: object()
    monkeypatch.setattr("grammosaic.research.transforms.saved_products", lambda *_: {})
    monkeypatch.setattr(
        "grammosaic.research.measurement_interpretations.store_for", lambda *_: object()
    )
    monkeypatch.setattr(
        "grammosaic.research.measurement_interpretations.saved_reading",
        lambda *_: NS(measurement=NS(id=material["measurement"]["id"])),
    )
    read = Mock(
        side_effect=lambda assets, evidence, query, inputs, products, **kw: {
            "variables": [reading.measurement.id for _, reading in inputs]
        }
    )
    monkeypatch.setattr("grammosaic.research.material_description.describe_materials", read)

    tools = object.__new__(ResearchTools)
    tools.service = service
    tools.resource_versions = lambda: {}
    tools.tools = {
        "exploration.read": Tool(
            "exploration.read",
            "Synthetic owned exploration",
            ExplorationRead,
            ObjectOutput,
            lambda ctx, args: {
                "value": service.read_exploration(ctx.owner, ctx.research_id, args.query)
            },
        ),
    }
    ctx = Invocation("owner", "research", dict(research))
    query = {"variables": [material["id"]], field: [bad_id]}
    failed = tools.call(ctx, "exploration.read", {"query": query})
    assert failed.status == "error" and failed.error.code == "invalid_input"
    assert failed.error.message == "Material is not in this research"
    assert service.owned.call_args.args[1:] == ("owner", "research")
    read.assert_not_called()
    assert not ctx.cancelled.is_set()
    corrected = tools.call(ctx, "exploration.read", {"query": {"variables": [material["id"]]}})
    assert corrected.status == "ok"
    assert corrected.data["value"]["variables"] == [material["measurement"]["id"]]

    research["evidence"] = "original-evidence"
    service.owned.side_effect = InvalidAuthorizationError("Foreign research")
    denied = tools.call(ctx, "exploration.read", {"query": {"variables": [material["id"]]}})
    assert denied.error.code == "invalid_authorization"


@pytest.mark.parametrize(
    "status,explicit,delegated,allowed",
    [
        ("failed", False, True, True),
        ("stopped", False, True, False),
        ("failed", False, False, False),
        ("stopped", True, False, True),
    ],
)
def test_retry_authorization_respects_stop_uncertainty(
    monkeypatch, status, explicit, delegated, allowed
):
    monkeypatch.setattr(
        "grammosaic.research.autoresearch.active_for_task", lambda *a: {} if delegated else None
    )
    monkeypatch.setattr(
        "grammosaic.app.research.user_messages.read_user_message",
        lambda *a: NS(text="retry prior check"),
    )
    service = object.__new__(RelationshipService)
    service.research = NS(
        owned=Mock(return_value=object()),
        check_task=Mock(return_value=NS(payload={"user_message_event_id": "event"})),
    )
    args = (object(), "owner", "research", {}, status, "retry prior check" if explicit else None)
    if allowed:
        service._authorize_predictive_retry(*args)
    else:
        with pytest.raises(InvalidAuthorizationError):
            service._authorize_predictive_retry(*args)


def test_application_handles_resolve_frozen_ids_and_preserve_owned_checks():
    service = object.__new__(RelationshipService)
    session = Mock()
    session.get.return_value = NS(
        run_id="original-run",
        payload={
            "input_job_id": "input-job",
            "input_id": "frozen-input",
            "content_result_id": "frozen-result",
        },
    )
    database_session = Mock()
    database_session.__enter__ = Mock(return_value=session)
    database_session.__exit__ = Mock(return_value=False)
    service.database = NS(session=lambda: database_session)
    service.research = NS(require_owner=Mock())
    service._job = Mock(return_value=NS(payload={"input_id": "frozen-input"}))
    service.result = Mock(return_value={"unchanged": "result"})
    service.input = Mock(return_value={"unchanged": "input"})
    assert service.resolve_result("owner", "research", "handle") == {"unchanged": "result"}
    service.research.require_owner.assert_called_once_with(session, "owner", "research")
    service.result.assert_called_once_with(
        "owner", "research", "handle", "frozen-input", "frozen-result"
    )
    assert service.resolve_input("owner", "research", "input-job") == {"unchanged": "input"}
    service.input.assert_called_once_with("owner", "research", "input-job", "frozen-input")
    service._job.side_effect = InvalidAuthorizationError("Foreign research")
    with pytest.raises(InvalidAuthorizationError):
        service.resolve_result("other-owner", "research", "handle")
    assert service.result.call_count == 1


def test_missing_optional_semantic_resource_allows_another_evidence_route():
    from research_literature.errors import SemanticRetrievalUnavailable
    def no_semantic(*args):
        raise SemanticRetrievalUnavailable("No configured retrieval device.")
    result = dispatch(no_semantic, {"number": 1})
    assert result.error.code == "service_unavailable"
    assert "Keyword lookup" in result.error.message and not result.result_ref
