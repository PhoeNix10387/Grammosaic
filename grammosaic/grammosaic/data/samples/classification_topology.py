"""Read Glottolog classification for a frozen wide view; never a numerical BM tree."""

from typing import Literal

from pydantic import Field

from grammosaic.platform.contracts import Model

VERSION = "glottolog-classification-topology-v1"


class ClassificationNode(Model):
    id: str
    glottocode: str
    parent_id: str | None
    name: str | None
    level: str | None
    ancestor_only: bool
    pseudo_root: bool | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="For a root with a known Glottolog language_types.ini, is it a pseudo-family?",
    )


class ClassificationEdge(Model):
    parent_id: str
    child_id: str


class ClassificationLanguage(Model):
    language_id: str
    object_key: str
    name: str | None
    glottocode: str | None
    node_id: str | None
    state: Literal["mapped", "missing_glottocode", "node_not_found", "incomplete_path"]
    missing_node_ids: list[str]


def _id(code):
    return "glottolog:" + code


def classification_closure(nodes, language_objects, *, pseudo_roots=None):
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
                pseudo_root=code in pseudo_roots
                if parent is None and pseudo_roots is not None
                else None,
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
