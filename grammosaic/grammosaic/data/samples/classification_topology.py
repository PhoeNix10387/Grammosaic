"""Read Glottolog classification for a frozen wide view; never a numerical BM tree."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from grammosaic.data.samples.analysis_wide_reader import WideQuery
from grammosaic.data.samples.frozen_review_types import FrozenBinding, ReviewModel
from grammosaic.data.samples.preparation import _identity
from grammosaic.data.samples.preparation_types import SourceIdentity
from grammosaic.data.samples.readable_utils import key
from grammosaic.data.sources.database import SourceDatabase
from grammosaic.data.sources.frozen import FrozenFiles

VERSION = "glottolog-classification-topology-v1"


class ClassificationNode(ReviewModel):
    id: str
    glottocode: str
    parent_id: str | None
    name: str | None
    level: str | None
    ancestor_only: bool


class ClassificationEdge(ReviewModel):
    parent_id: str
    child_id: str


class ClassificationLanguage(ReviewModel):
    language_id: str
    object_key: str
    name: str | None
    glottocode: str | None
    node_id: str | None
    state: Literal["mapped", "missing_glottocode", "node_not_found", "incomplete_path"]
    missing_node_ids: list[str]


class ClassificationTopology(ReviewModel):
    version: Literal["glottolog-classification-topology-v1"] = VERSION
    binding: FrozenBinding
    glottolog_source: SourceIdentity
    glottolog_table_content_id: str
    query: WideQuery
    language_ids: list[str] | None
    reference_languages: int = Field(ge=0)
    language_count: int = Field(ge=0)
    unknown_language_count: int = Field(ge=0)
    nodes: list[ClassificationNode]
    edges: list[ClassificationEdge]
    display_root_ids: list[str]
    missing_node_ids: list[str]
    languages: list[ClassificationLanguage]


def _id(code):
    return "glottolog:" + code


def read_classification_topology(
    reader, query=None, *, language_ids=None, data_root=None
) -> ClassificationTopology:
    """Return only current wide languages and their actual ancestor closure.

    language_ids is an optional read-only intersection, not a change to the
    analysis sample. None keeps the full view, [] keeps no languages.
    """
    if not getattr(reader, "is_analysis_wide", False):
        raise ValueError("Classification topology requires the single-wide reader")
    binding = reader.binding()
    if binding.state != "verified" or reader.catalog is None:
        raise ValueError("Verified original catalog binding required")
    query, _, rows = reader.selected_rows(query)
    available = {row["language_id"] for row in reader.table.rows}
    if language_ids is not None:
        if (
            not isinstance(language_ids, list)
            or any(not isinstance(lid, str) or lid not in available for lid in language_ids)
            or len(language_ids) != len(set(language_ids))
        ):
            raise ValueError("Unique original wide language IDs required")
        language_ids = sorted(language_ids)
    selected = {row["language_id"] for row in rows}
    if language_ids is not None:
        selected.intersection_update(language_ids)
    catalog = reader.catalog.header
    if catalog.get("version") == "foundation-analysis-context-v1":
        nodes = {n["glottocode"]: n for n in catalog["classification_nodes"]}
        contexts = reader.catalog_contexts()
        language_keys = {o.object_id: o.object_key for o in reader.source.population.languages}
        closure = classification_closure(
            nodes, {lid: contexts[language_keys[lid]] for lid in selected}
        )
        reader.check()
        return ClassificationTopology(
            binding=binding,
            glottolog_source=SourceIdentity.model_validate(catalog["sources"]["glottolog"]),
            glottolog_table_content_id=key(
                "foundation-classification", catalog["classification_nodes"]
            ),
            query=query,
            language_ids=language_ids,
            reference_languages=reader.header.language_count,
            **closure,
        )
    expected_source = catalog.get("sources", {}).get("glottolog")
    expected_content = (
        catalog.get("source_table_content_ids", {}).get("glottolog", {}).get("languoids")
    )
    if expected_source is None or not expected_content:
        raise ValueError("Original catalog has no bound Glottolog node table")
    if data_root is None:
        from grammosaic.config import ResourceConfig

        data_root = ResourceConfig().data_root
    database = SourceDatabase(Path(data_root) / "databases/prepared/glottolog")
    guard = FrozenFiles({}, extra=(database.path,))
    report = database.description()
    identity = _identity(report)
    if report["database"] != "glottolog" or identity.model_dump(mode="json") != expected_source:
        raise ValueError("Installed Glottolog source differs from the original catalog")
    # The catalog binds this existing table's ordered content, not a new release
    # or a current-code version. Read it once and expose only selected topology.
    records = list(database.records("languoids"))
    guard.check()
    if (
        len(records) != report["tables"]["languoids"]
        or key("languoids", records) != expected_content
    ):
        raise ValueError("Installed Glottolog node content differs from the original catalog")
    nodes = {node["ID"]: node for node in records}
    if len(nodes) != len(records):
        raise ValueError("Repeated original Glottolog node ID")
    contexts = reader.catalog_contexts()
    language_keys = {obj.object_id: obj.object_key for obj in reader.source.population.languages}
    closure = classification_closure(
        nodes,
        {
            lid: {
                **contexts[language_keys[lid]],
                "object_key": language_keys[lid],
                "classification_path": contexts[language_keys[lid]].get("classification_path"),
            }
            for lid in selected
        },
    )
    reader.check()
    guard.check()
    return ClassificationTopology(
        binding=binding,
        glottolog_source=identity,
        glottolog_table_content_id=expected_content,
        query=query,
        language_ids=language_ids,
        reference_languages=reader.header.language_count,
        **closure,
    )


def classification_closure(nodes, language_objects):
    """Actual source-node closure for identity-bearing original language records."""
    languages, included, targets, missing = [], set(), set(), set()
    for lid, obj in sorted(language_objects.items()):
        code = obj.get("glottocode") or None
        node = nodes.get(code)
        state = "missing_glottocode" if code is None else "node_not_found"
        absent = []
        if node is not None:
            chain = [*node["ancestors"], code]
            if len(chain) != len(set(chain)) or (
                "classification_path" in obj and obj["classification_path"] != chain
            ):
                raise ValueError("Original catalog and Glottolog ancestor path differ")
            absent = [ancestor for ancestor in chain if ancestor not in nodes]
            state = "incomplete_path" if absent else "mapped"
            included.update(ancestor for ancestor in chain if ancestor in nodes)
            targets.add(code)
            missing.update(absent)
        languages.append(
            ClassificationLanguage(
                language_id=lid,
                object_key=obj["object_key"],
                name=obj.get("name"),
                glottocode=code,
                node_id=_id(code) if node is not None else None,
                state=state,
                missing_node_ids=[_id(ancestor) for ancestor in absent],
            )
        )
    result_nodes, edges = [], []
    for code in sorted(included):
        node = nodes[code]
        ancestors = node["ancestors"]
        if code in ancestors or len(ancestors) != len(set(ancestors)):
            raise ValueError("Invalid original Glottolog ancestor path")
        for position, ancestor in enumerate(ancestors):
            if ancestor in nodes and nodes[ancestor]["ancestors"] != ancestors[:position]:
                raise ValueError("Inconsistent original Glottolog parent path")
        parent = ancestors[-1] if ancestors else None
        core = node.get("sections", {}).get("core", {})
        result_nodes.append(
            ClassificationNode(
                id=_id(code),
                glottocode=code,
                parent_id=_id(parent) if parent is not None else None,
                name=core.get("name", node.get("name")),
                level=core.get("level", node.get("level")),
                ancestor_only=code not in targets,
            )
        )
        if parent in included:
            edges.append(ClassificationEdge(parent_id=_id(parent), child_id=_id(code)))
    included_ids = {_id(code) for code in included}
    return dict(
        language_count=len(languages),
        unknown_language_count=sum(language.state != "mapped" for language in languages),
        nodes=result_nodes,
        edges=edges,
        display_root_ids=[node.id for node in result_nodes if node.parent_id not in included_ids],
        missing_node_ids=sorted(_id(code) for code in missing),
        languages=languages,
    )
