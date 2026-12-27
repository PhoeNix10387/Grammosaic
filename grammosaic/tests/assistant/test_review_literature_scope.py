"""Supplied source units remain readable without expanding reviewer authority."""

from types import SimpleNamespace

import pytest

from grammosaic.assistant.tools.handlers.evidence import EvidenceTools
from grammosaic.assistant.tools.types import Invocation, ToolFailure
from grammosaic.assistant.tools.worker_scope import check_worker_call


def receipt(tool, value, **arguments):
    return {"tool": tool, "status": "ok", "input": arguments, "data": {"value": value}}


@pytest.fixture
def review(monkeypatch):
    units = [{"text": "Original passage", "offset": 12}, {"text": "Unprovided passage"}]
    saved = {
        "source": receipt("literature.contents", {"units": units}, document_id="paper"),
        "wrapper": receipt("evidence.result", units[0], result_ref="source#/data/value/units/0"),
        "author": receipt("research.record.read", {"text": "Author inference"}),
        "author-wrapper": receipt(
            "evidence.result", {"text": "Author inference"}, result_ref="author"
        ),
        "other": receipt("literature.contents", {"units": units}, document_id="other"),
    }
    monkeypatch.setattr(
        "grammosaic.research.evidence_readings.read_saved_evidence",
        lambda service, owner, research_id, ref: saved[ref],
    )
    references = ["source#/data/value/units/0", "wrapper", "author", "author-wrapper"]
    ctx = Invocation(
        "owner",
        "study",
        {},
        worker_scope={
            "review_stage": "independent",
            "review": {"facts": {"nodes": {"finding:x": {"evidence_refs": references}}}},
        },
    )
    reader = EvidenceTools()
    reader.service = None
    return ctx, reader


@pytest.mark.parametrize("reference", ["source#/data/value/units/0", "wrapper"])
def test_independent_review_reads_supplied_contents_and_wrappers(review, reference):
    ctx, reader = review
    value = reader._resolve_reference(ctx, reference)
    if reference == "wrapper":
        value = value["data"]["value"]
    assert value["text"] == "Original passage"


@pytest.mark.parametrize("reference", ["source", "source#/data/value/units/1", "other"])
def test_supplied_contents_do_not_grant_parent_sibling_or_other_receipts(review, reference):
    ctx, reader = review
    # Loading the selected unit must not promote its entire source to an issued receipt.
    reader._resolve_reference(ctx, "source#/data/value/units/0")
    with pytest.raises(ToolFailure) as error:
        reader._resolve_reference(ctx, reference)
    assert error.value.code == "invalid_authorization"


@pytest.mark.parametrize("reference", ["author", "author-wrapper"])
def test_supplied_author_explanations_remain_hidden_in_independent_review(review, reference):
    ctx, reader = review
    with pytest.raises(ToolFailure) as error:
        reader._resolve_reference(ctx, reference)
    assert error.value.code == "invalid_authorization"


@pytest.mark.parametrize("stage", ["independent", "informed"])
def test_saved_contents_do_not_authorize_queries_or_mutations(review, stage):
    ctx, _ = review
    registry = {
        name: SimpleNamespace(effect=effect)
        for name, effect in {
            "evidence.result": "read",
            "literature.contents": "read",
            "literature.read": "read",
            "literature.keyword": "read",
            "research.record.save": "research_action",
            "code.execute": "workspace_write",
        }.items()
    }
    ctx.worker_scope.update(allowed_tools=list(registry), review_stage=stage)
    check_worker_call(ctx, registry, "evidence.result", {"result_ref": "wrapper"})
    for name in set(registry) - {"evidence.result"}:
        with pytest.raises(ToolFailure) as error:
            check_worker_call(ctx, registry, name, {})
        assert error.value.code == "invalid_authorization"
