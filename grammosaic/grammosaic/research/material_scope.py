"""Installed material scope choices and compilation for frozen scientific inputs."""

from grammosaic.errors import InvalidInputError
from grammosaic.platform.contracts import Model
from grammosaic.research.objects import MaterialScope, PlanScope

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


def execution_scope(assets, scope: PlanScope) -> PlanScope:
    """Compile branch selection to exact codes without losing the unknown population."""
    selected = set(scope.family_roots or [])
    excluded = set(scope.excluded_family_roots or [])
    nodes = classification_nodes(assets) if selected or excluded else {}
    if (selected | excluded) - {*nodes, UNKNOWN}:
        raise InvalidInputError("材料范围包含未安装的 Glottolog 分类节点")
    requested_areas = set(scope.society_areas or []) | set(scope.excluded_society_areas or [])
    areas = _areas(assets) if requested_areas else set()
    if requested_areas - {*areas, UNKNOWN}:
        raise InvalidInputError("材料范围包含未安装的社会 Area")
    if scope.family_roots is None and not excluded:
        return scope.model_copy(deep=True)

    def ancestry(code):
        node = nodes.get(code)
        chain = [*(node.get("ancestors") or []), code] if node else []
        return set(chain) if chain and all(item in nodes for item in chain) else {UNKNOWN}

    def accepted(code):
        chain = ancestry(code)
        return (scope.family_roots is None or bool(chain & selected)) and not (chain & excluded)

    codes = sorted(code for code in nodes if accepted(code))
    if scope.glottocodes is not None:
        codes = sorted(code for code in scope.glottocodes if accepted(code))
    elif accepted(None):
        # The scientific reader resolves this marker only for classification-unknown objects.
        codes.append(UNKNOWN)
    return scope.model_copy(
        update={
            "family_roots": None,
            "excluded_family_roots": None,
            "glottocodes": codes,
        }
    )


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
