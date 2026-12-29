"""Evidence for joining a frozen sample to a different installed release.

The original members, weights, observations and decisions remain the authority. These
private indexes only verify facts that a later operation must fetch from the installation.
"""

import json
import zlib
from collections import defaultdict
from weakref import WeakKeyDictionary

from research_data.observation_context import society_context
from research_data.tool_response import json_safe

from grammosaic.data.sources.frozen import identity
from grammosaic.errors import ConflictError
from grammosaic.storage.workspace import SampleFormationPage

_STAGE = "relationship_dependencies"
# Cache only public digests during the lifetime of one pinned installation.
_indexes = WeakKeyDictionary()


def _read_endpoints(connections, keys, *, trees):
    """Fingerprint only requested paths, not unrelated leaves or source file versions."""
    rows = connections.attributes(sorted(keys)) if keys else []
    refs = {
        item["reference_id"]
        for row in rows
        if (item := row["evidence"]["reference"]) and row["source"] != "dplace"
    }
    nodes = {}
    if trees and refs:
        nodes = {n["node_id"]: n for n in connections.phylogeny(sorted(refs))["nodes"]}
    links, relationships = {}, {}
    for row in rows:
        key = row["object_id"]
        evidence = row["evidence"]
        links[key] = identity(
            [
                row["glottocode"],
                row["geography"],
                evidence["lineage"],
                (row["language_reference"] or {}).get("source_level"),
            ]
        )
        if not trees:
            continue
        ref = evidence["reference"] or {}
        node = ref.get("node_id") if row["source"] != "dplace" else None
        path = []
        while node is not None:
            branch = nodes[node]
            path.append(branch)
            node = branch["parent_id"]
        relationships[key] = identity([row, path])
    return links, relationships


def _endpoints(connections, keys, *, trees):
    links, records = _indexes.setdefault(connections, ({}, {}))
    missing = keys - (records if trees else links).keys()
    if missing:
        fresh, paths = _read_endpoints(connections, missing, trees=trees)
        links.update(fresh)
        records.update(paths)
    return (
        {k: links[k] for k in keys},
        {k: records[k] for k in keys} if trees else {},
    )


def _profile(assets, source, collection, societies):
    """A new alternative at a retained society matters even when the winner is unchanged."""
    if not societies:
        return {}, set()
    connections = assets.connections
    profile = connections.decisions(source, collection, object_ids=sorted(societies))
    with assets.open("dplace") as reader:
        context = {
            f"dplace:{collection}:{row['society_id']}": json_safe(society_context(row))
            for row in reader.table("societies", filters={"society_collection_id": collection})
        }
    candidates = defaultdict(list)
    languages = set()
    for candidate in connections.candidates(source, collection, sorted(societies)):
        society = candidate["society_object_id"]
        if society in societies:
            candidates[society].append(candidate)
            languages.add(candidate["language_object_id"])
    decisions = {}
    for row in profile["matches"]:
        key = row["society_object_id"]
        if key in societies:
            decisions[key] = identity(
                [
                    profile["selection_rule"],
                    row,
                    context[key],
                    sorted(candidates[key], key=lambda c: c["candidate_id"]),
                ]
            )
    return decisions, languages


def dependency_page(assets, sample, ledger):
    """Write a private compressed index alongside, never into, the public formation pages."""
    keys = {k for m in sample["members"] for k in m["object_keys"].values()}
    decisions = {}
    if match := sample["matching"]:
        societies = {r["society_key"] for r in ledger["pairing_societies"]}
        decisions, languages = _profile(
            assets, match["language_source"], match["society_collection_id"], societies
        )
        keys.update(societies | languages)
        keys.update(r["object_key"] for r in ledger["enumerated_population"])
    if not keys:
        return None
    links, relationships = _endpoints(assets.connections, keys, trees=True)
    assets.check()
    content = {"decisions": decisions, "links": links, "relationships": relationships}
    return _STAGE, "", 0, zlib.compress(json.dumps(content, separators=(",", ":")).encode())


def saved_dependencies(session, study, sample_ref):
    root = sample_ref.partition("/")[0]
    row = session.get(SampleFormationPage, (study, root, _STAGE, "", 0))
    return row.rows if row else None


def _decode(data):
    try:
        return json.loads(zlib.decompress(data))
    except (zlib.error, ValueError) as exc:
        raise ConflictError("样本中的配对核对依据损坏，请查阅原表。") from exc


def _compare(saved, current, keys, subject):
    for key in sorted(keys):
        if key not in saved or key not in current:
            raise ConflictError(f"缺少 {key} 的{subject}依据，无法跨版本核对。原样本仍可查阅。")
        if saved[key] != current[key]:
            raise ConflictError(f"{key} 的{subject}已有变化，请重新核对。原样本仍可查阅。")


def verify(assets, proof, societies, languages, *, source=None, collection=None, trees=False):
    if not proof:
        raise ConflictError("No saved relationship evidence for comparison across releases.")
    proof = _decode(proof)
    try:
        assets.check()
        candidates = set()
        if source:
            decisions, candidates = _profile(assets, source, collection, societies)
            _compare(proof["decisions"], decisions, societies, "固定配对或候选范围")
        wanted = societies | languages
        links, relationships = _endpoints(assets.connections, wanted | candidates, trees=trees)
        if source:
            _compare(proof["links"], links, wanted | candidates, "配对端点、地理或分类")
        if trees:
            _compare(proof["relationships"], relationships, wanted, "地理、分类或谱系")
        assets.check()
    except (KeyError, TypeError, ValueError) as error:
        raise ConflictError(
            "当前安装缺少原配对或谱系依据，无法确认一致。原样本仍可查阅。"
        ) from error


def verify_sample(service, study, assets, sample, societies, languages, *, trees=False):
    if assets.id == sample["read_assets_id"]:
        return
    with service.database.session() as session:
        proof = saved_dependencies(session, study, sample["sample_ref"])
    # A tree join uses the actual retained endpoints, not their rejected alternatives.
    match = {} if trees else sample["matching"] or {}
    verify(
        assets,
        proof,
        societies,
        languages,
        trees=trees,
        source=match.get("language_source"),
        collection=match.get("society_collection_id"),
    )
