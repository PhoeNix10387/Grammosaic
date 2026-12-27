"""Installed material scope choices and compilation for frozen scientific inputs."""

import sqlite3

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import MaterialScope

UNKNOWN = "__unknown__"


class MaterialScopeNode(Model):
    id: str
    name: str
    parent_id: str | None


class MaterialScopeOptions(Model):
    nodes: list[MaterialScopeNode]
    areas: list[str]


def classification_nodes(assets):
    return {
        row["glottocode"]: {**row, "sections": {"core": {"name": row["name"]}}}
        for row in assets.connections.classification_nodes()
    }


def _areas(assets):
    return {row["Area"] for row in assets.connections.areas()}


def scope_options(assets):
    nodes = classification_nodes(assets)
    areas = _areas(assets)
    return MaterialScopeOptions(
        nodes=[
            MaterialScopeNode(
                id=code,
                name=node["sections"]["core"].get("name") or code,
                parent_id=(node.get("ancestors") or [None])[-1],
            )
            for code, node in sorted(nodes.items())
        ]
        + [MaterialScopeNode(id=UNKNOWN, name="未知分类", parent_id=None)],
        areas=sorted({*areas, UNKNOWN}),
    )


def research_scope_options(service):
    """Read the shared source directory without loading scientific preparations."""
    foundation = service.evidence.foundation
    options = getattr(foundation, "_material_scope_options", None)
    if options is None:
        connections = foundation.connections
        options = MaterialScopeOptions(
            nodes=[
                MaterialScopeNode(
                    id=row["glottocode"],
                    name=row["name"] or row["glottocode"],
                    parent_id=row["parent_id"],
                )
                for row in sorted(
                    connections.classification_nodes(), key=lambda row: row["glottocode"]
                )
            ]
            + [MaterialScopeNode(id=UNKNOWN, name="未知分类", parent_id=None)],
            areas=sorted({*(row["Area"] for row in connections.areas()), UNKNOWN}),
        )
        foundation._material_scope_options = options
    return options


def classification_labels(service, codes: set[str]) -> dict[str, str]:
    """Read only requested display names. The saved codes remain authoritative."""
    requested = codes - {UNKNOWN}
    if not requested:
        return {}
    foundation = service.evidence.foundation
    try:
        foundation.check()
        with foundation.open("glottolog") as reader:
            rows = reader.table("nodes", ["glottocode", "name"], {"glottocode": sorted(requested)})
            return {row["glottocode"]: row["name"] for row in rows if row["name"]}
    except (OSError, ValueError, KeyError, sqlite3.Error):
        # A detached source directory must not prevent reading an archived version.
        return {}


def normalize_scope(assets, scope: MaterialScope) -> MaterialScope:
    """Normalize each union by its actual classification ancestry, retaining the rule."""
    if scope.kind == "language":
        included = scope.family_roots
        excluded = scope.excluded_family_roots
        requested = set(included or []) | set(excluded)
        if not requested:
            return scope.model_copy(
                update={
                    "family_roots": None if included is None else [],
                    "excluded_family_roots": [],
                }
            )
        nodes = classification_nodes(assets)
        if requested - {*nodes, UNKNOWN}:
            raise InvalidInputError("材料范围包含未安装的 Glottolog 分类节点")

        def prune(values):
            selected = set(values)
            return sorted(
                code
                for code in selected
                if not (
                    code != UNKNOWN and selected.intersection(nodes[code].get("ancestors") or [])
                )
            )

        return scope.model_copy(
            update={
                "family_roots": None if included is None else prune(included),
                "excluded_family_roots": prune(excluded),
            }
        )
    included = scope.society_areas
    excluded = scope.excluded_society_areas
    requested = set(included or []) | set(excluded)
    if requested:
        areas = _areas(assets)
        if requested - {*areas, UNKNOWN}:
            raise InvalidInputError("材料范围包含未安装的社会 Area")
    return scope.model_copy(
        update={
            "society_areas": None if included is None else sorted(set(included)),
            "excluded_society_areas": sorted(set(excluded)),
        }
    )
