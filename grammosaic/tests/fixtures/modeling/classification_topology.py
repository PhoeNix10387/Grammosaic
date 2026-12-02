"""Compact-wide example with a synthetic classification source store."""

import pytest

from grammosaic.data.samples.foundation_context import freeze_foundation_context
from grammosaic.data.samples.preparation_types import SourceIdentity
from tests.fixtures.data.preparation import node
from tests.fixtures.modeling.additive import fixture, slim


@pytest.fixture
def example(tmp_path):
    source, catalog, _, context = fixture(["nominal"])
    records = [
        node("fami0001", "family"),
        node("lang0001", "language", ["fami0001"], name="First language"),
        node("dial0001", "dialect", ["fami0001", "lang0001"]),
        node("lang0002", "language", ["fami0001"]),
        node("isol0001", "language"),
        node("part0001", "language", ["fami0001", "lost0001"]),
    ]
    source.sources["glottolog"] = SourceIdentity(snapshot="fixed", version="fixed")
    codes = [
        "lang0001",
        "lang0001",
        "dial0001",
        "isol0001",
        None,
        "absent01",
        "part0001",
        "lang0002",
    ]
    by_code = {r["ID"]: r for r in records}
    for language, code in zip(source.population.languages, codes, strict=True):
        obj = context[language.object_key]
        obj["glottocode"] = code
        obj["classification_path"] = (
            [*by_code.get(code, {}).get("ancestors", []), code] if code else []
        )
        obj["classification"]["language_classification_root_code"] = (
            "fami0001"
            if code in {"lang0001", "dial0001", "lang0002"}
            else "isol0001"
            if code == "isol0001"
            else None
        )
    frozen = freeze_foundation_context(
        tmp_path / "context",
        objects=list(context.values()),
        sources={k: v.model_dump(mode="json") for k, v in source.sources.items()},
        classification_nodes=[
            dict(glottocode=r["ID"], ancestors=r["ancestors"], **r["sections"]["core"])
            for r in records
        ],
        phylogeny={},
        references=[],
        provenance={},
    )
    return slim(source, frozen)
