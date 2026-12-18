"""Bind issued aliases to their originals at delivery, before the thread advances."""

from functools import cache

from markdown_it import MarkdownIt
from sqlalchemy import select

from grammosaic.app.evidence.references import citation_location, resolve
from grammosaic.app.storage import CommonSampleRow, PairingScenarioRow, SampleDesignRow
from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import NotFoundError
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.delivery import reply_citations
from grammosaic.research.path import PathTarget

_PARSER = MarkdownIt()


def evidence_links(study, text, handles, lookup):
    """Resolve only issued links with one identifiable destination in this study."""
    if not text or "[" not in text or not handles.locations:
        return {}

    @cache
    def read(root):
        result = lookup(root)
        if not result or result.get("research_id") != study or result.get("result_ref") != root:
            raise NotFoundError("The original reading is unavailable in this study.")
        return result

    targets = {}
    for href in dict(reply_citations(text)):
        if href.partition("#")[0] not in handles.locations:
            continue
        ref = handles.decode(href)
        if ref == href:
            continue
        try:
            original, address = citation_location(read(ref.partition("#")[0]), read, ref)
            root, _, pointer = address.partition("#")
            if pointer and pointer != "/data" and not pointer.startswith("/data/"):
                continue
            resolve({root: original}, address)
            locations = cited_objects(original, pointer)
        except (NotFoundError, ToolFailure, KeyError, IndexError, TypeError, ValueError):
            # A dangling citation must not prevent the rest of an answer from being read.
            continue
        if len(locations) == 1:
            location = locations[0]
            targets[href] = PathTarget(
                kind="evidence", id=location.id, location=location
            ).model_dump(mode="json", exclude_none=True)
    return targets


def sample_links(service, study, text, handles):
    if not text or not any(prefix in text for prefix in ("sample.", "pairing.", "design.")):
        return {}
    tokens = {
        token.content
        for block in _PARSER.parse(text)
        for token in block.children or ()
        if token.type == "code_inline"
    }
    samples = handles.object_addresses["sample_ref"]
    alternatives = handles.object_addresses["scenario_ref"]
    designs = handles.object_addresses.get("design_ref", {})
    if (
        tokens.isdisjoint(samples)
        and tokens.isdisjoint(alternatives)
        and tokens.isdisjoint(designs)
    ):
        return {}
    targets = {}
    with service.database.session() as session:
        for alias in tokens & samples.keys():
            ref = samples[alias]
            columns = session.scalar(
                select(CommonSampleRow.basis["columns"]).where(
                    CommonSampleRow.research_id == study,
                    CommonSampleRow.ref == ref.removesuffix("/exact_glottocode"),
                )
            )
            if columns:
                targets[alias] = {"kind": "common_sample", "id": ref}
                if len(columns) == 2 and all(c["kind"] != "continuous" for c in columns.values()):
                    targets[alias]["sample_reading"] = {
                        "weighting": "members",
                        "axes": list(columns),
                    }
        for alias in tokens & designs.keys():
            design = session.get(SampleDesignRow, (study, designs[alias]))
            if design:
                joint = design.description["receipt"]["joint"]
                targets[alias] = {
                    "kind": "common_sample",
                    "id": design.joint_ref,
                    "design_ref": design.ref,
                    "sample_reading": {"weighting": joint["weighting"]},
                }
        for alias in tokens & alternatives.keys():
            scenario = alternatives[alias]
            parent = session.scalar(
                select(PairingScenarioRow.sample_ref).where(
                    PairingScenarioRow.research_id == study, PairingScenarioRow.ref == scenario
                )
            )
            if parent:
                targets[alias] = {"kind": "common_sample", "id": parent, "scenario_ref": scenario}
    return targets
