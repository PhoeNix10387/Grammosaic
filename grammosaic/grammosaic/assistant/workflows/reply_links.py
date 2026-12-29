"""Bind issued aliases to their originals at delivery, before the thread advances."""

import re
from functools import cache

from markdown_it import MarkdownIt
from sqlalchemy import select

from grammosaic.assistant.tools.types import ToolFailure
from grammosaic.errors import NotFoundError
from grammosaic.platform.prose import reply_citations
from grammosaic.research.cited_objects import cited_objects
from grammosaic.research.evidence_readings import citation_location, resolve
from grammosaic.research.path import PathTarget
from grammosaic.storage.workspace import CommonSampleRow, PairingScenarioRow, SampleDesignRow

_PARSER = MarkdownIt()


def _script_link(value, pointer):
    """A script can be saved but never run, or used by several different runs."""
    if not isinstance(value, dict):
        return None
    if "diff" in value:
        # Keep the ordered pair for the comparison itself. An explicit
        # endpoint still opens just that edition, even after another edit.
        if pointer in {"/data/value/revision", "/data/value/from_revision"}:
            revision = value.get(pointer.rsplit("/", 1)[1])
        elif pointer in {"", "/data", "/data/value", "/data/value/diff"}:
            old, new = value.get("from_revision"), value.get("revision")
            if all(isinstance(v, str) and v for v in (old, new)):
                return {"kind": "script_revision", "id": new, "from_revision": old}
            return None
        else:
            return None
    elif "files" in value:
        match = re.fullmatch(r"/data/value/files/(\d+)(/(?:name|revision))?", pointer)
        if not match:
            return None
        item = value["files"][int(match[1])]
        revision = item.get("revision") if isinstance(item, dict) and item.get("name") else None
    elif value.get("name") and pointer in {
        "", "/data", "/data/value", "/data/value/revision", "/data/value/name", "/data/value/text",
    }:
        revision = value.get("revision")
    else:
        return None
    if isinstance(revision, str) and revision:
        return {"kind": "script_revision", "id": revision}
    return None


_REPORT_READS = {"workspace.report.generate", "workspace.report.read"}


def _published_edition(receipt, study):
    # A draft and its eventual publication can have the same ID.
    if receipt.get("tool") not in _REPORT_READS or receipt.get("status") != "ok":
        return None
    edition = (receipt.get("data") or {}).get("value")
    if (
        isinstance(edition, dict)
        and edition.get("publication") == "published"
        and edition.get("research_id") == study
        and isinstance(edition.get("id"), str)
        and edition.get("id")
        and edition.get("report_id", edition["id"]) == edition["id"]
    ):
        return edition["id"]
    return None


def _scenario_links(session, study, aliases):
    """An alternative belongs to one frozen sample, independent of current adoption."""
    if not aliases:
        return {}
    parents = dict(session.execute(
        select(PairingScenarioRow.ref, PairingScenarioRow.sample_ref).where(
            PairingScenarioRow.research_id == study,
            PairingScenarioRow.ref.in_(set(aliases.values())),
        )
    ).all())
    return {
        alias: {"kind": "common_sample", "id": parents[ref], "scenario_ref": ref}
        for alias, ref in aliases.items() if ref in parents
    }


def _whole_scenario(value, pointer):
    if pointer not in {"", "/data", "/data/value"} or not isinstance(value, dict):
        return None
    ref = value.get("scenario_ref")
    if not isinstance(ref, str) or not ref:
        return None
    if value.get("view", "overview") == "overview" and value.get("sample_ref"):
        return ref
    # The workbench shows all changes. Keep pages, individual fields and
    # other views at the precise position the assistant actually read.
    if (
        value.get("view") in {"changes", "differences"}
        and value.get("offset") == 0
        and len(value["items"]) == value.get("total")
    ):
        return ref
    return None


def evidence_links(study, text, handles, lookup, *, issued=None, service=None):
    """Resolve only issued links with one identifiable destination in this study."""
    if not text or "[" not in text or not handles.locations:
        return {}

    @cache
    def read(root):
        result = lookup(root)
        if not result or result.get("research_id") != study or result.get("result_ref") != root:
            raise NotFoundError("The original reading is unavailable in this study.")
        return result

    # Report tools expose both a receipt and a publication ID. Resolve either
    # through the issued receipt. Never interpret a bare ID as a database key.
    citations = dict(reply_citations(text))
    unresolved = {
        href for href in citations
        if href not in handles.locations and href and not any(c in href for c in ":/#?")
    }
    editions = {}
    if unresolved and issued:
        for ref, reading in issued.items():
            if ref not in handles.references:
                continue
            identity = _published_edition(reading, study)
            if identity in unresolved:
                editions[identity] = ref
                unresolved.remove(identity)
                if not unresolved:
                    break
    targets = {}
    scenarios = {}
    for href in citations:
        alias = href.partition("#")[0] in handles.locations
        ref = handles.decode(href) if alias else editions.get(href)
        if not ref or ref == href:
            continue
        try:
            original, address = citation_location(read(ref.partition("#")[0]), read, ref)
            if not alias and _published_edition(original, study) != href:
                continue
            root, _, pointer = address.partition("#")
            if pointer and pointer != "/data" and not pointer.startswith("/data/"):
                continue
            resolve({root: original}, address)
            tool = original.get("tool")
            if tool in {"code.workspace", "code.edit"}:
                if original.get("status") == "ok" and (
                    target := _script_link(original["data"]["value"], pointer)
                ):
                    targets[href] = target
                continue
            if tool in _REPORT_READS:
                if pointer in {
                    "", "/data", "/data/value", "/data/value/id",
                    "/data/value/report_id", "/data/value/title",
                } and (identity := _published_edition(original, study)):
                    targets[href] = {"kind": "report", "id": identity}
                continue
            if tool in {"knowledge.find", "knowledge.read", "knowledge.rows", "knowledge.retain"}:
                # Persist only an opaque link. Opening it performs a fresh
                # account check; it is never a study basis for a report.
                item = original["data"]["value"]
                if tool in {"knowledge.find", "knowledge.retain"}:
                    if not (hit := re.match(r"^/data/value/items/(\d+)(?:/|$)", pointer)):
                        continue
                    item = item["items"][int(hit[1])]
                if item.get("collection") == "personal":
                    targets[href] = {"kind": "personal_note", "id": item["id"]}
                    continue
            locations = cited_objects(original, pointer)
            if tool == "code.artifact" and len(locations) > 1 and pointer in {
                "", "/data", "/data/value", "/data/value/results", "/data/value/results/items",
            }:
                # One navigation target only for the complete, verified reading.
                # Claims still cite the individual records via cited_objects.
                value = original["data"]["value"]
                results = value.get("results") or {}
                if (
                    not value.get("comparison") and not results.get("unreadable")
                    and results.get("file_item_count") == len(locations)
                    and all(
                        t.kind == "code" and t.id == value["run_id"]
                        and t.artifact_name == value["name"] and t.pointer == f"/items/{i}"
                        for i, t in enumerate(locations)
                    )
                ):
                    targets[href] = {
                        "kind": "code", "id": value["run_id"], "artifact_name": value["name"],
                    }
                continue
            if (
                tool in {"exploration.pairing", "exploration.pairing_compare"}
                and locations
                and (scenario := _whole_scenario(original["data"]["value"], pointer))
            ):
                scenarios[href] = scenario
            if tool in {"knowledge.compare", "knowledge.contrast"}:
                # The frozen comparison is the natural destination. Its input
                # columns remain dependencies, not competing link destinations.
                saved = [t for t in locations if t.kind == "observation" and t.id == root]
                if saved:
                    locations = saved
        except (NotFoundError, ToolFailure, KeyError, IndexError, TypeError, ValueError):
            # A dangling citation must not prevent the rest of an answer from being read.
            continue
        if len(locations) == 1:
            location = locations[0]
            targets[href] = PathTarget(
                kind="evidence", id=location.id, location=location
            ).model_dump(mode="json", exclude_none=True)
    if scenarios and service is not None:
        with service.database.session() as session:
            targets.update(_scenario_links(session, study, scenarios))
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
        targets.update(_scenario_links(
            session, study, {alias: alternatives[alias] for alias in tokens & alternatives.keys()}
        ))
    return targets
