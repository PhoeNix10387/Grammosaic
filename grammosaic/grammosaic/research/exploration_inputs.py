"""Resolve ordered material columns, fixed pairings and member lists for a single read."""

from dataclasses import dataclass

from grammosaic.data.exploration.types import ListMember, ResolvedPairing
from grammosaic.data.measurements.semantics import code_key
from grammosaic.errors import InvalidInputError
from grammosaic.research.material_versions import (
    MaterialColumn,
    MeasurementReading,
    adopted_reading,
    saved_adoption,
    store_for,
)
from grammosaic.research.materials import require_available, working_copies


@dataclass(frozen=True)
class ExplorationInputs:
    columns: list[tuple[dict, MeasurementReading]]
    pairing: ResolvedPairing | None
    member_list: tuple[str, str, list[ListMember]] | None = None

    def __iter__(self):
        return iter(self.columns)


def exploration_inputs(session, research_id, payload, request):
    """Resolve independent material adoptions before any scientific read or join."""
    from grammosaic.research.pairing_tables import resolve_table

    source = request.pairing_from
    pairing = resolve_table(session, research_id, source) if source else None
    fixed = None
    if ref := request.member_list_ref:
        from grammosaic.research.member_lists import get_list

        saved = get_list(session, research_id, ref)
        fixed = (ref, saved.summary.display_title, saved.members)
    store = store_for(session)
    selected = exploration_columns(store, research_id, payload, request)
    return ExplorationInputs(_read_columns(store, selected, preview=True), pairing, fixed)


def _read_columns(store, columns, *, preview):
    return [
        (
            _preview(column.material, column.adoption) if preview else column.material,
            adopted_reading(store, column.material, column.adoption, column.definition),
        )
        for column in columns
    ]


def exploration_columns(store, research_id, payload, request):
    """Select the same ordered inputs for calculations, attachments and later reads."""
    identities = list(dict.fromkeys([*request.variables, *(request.sample_variables or [])]))
    for field in (request.variables, request.sample_variables or []):
        if len(field) != len(set(field)):
            raise InvalidInputError("同一份材料在展示列或共同样本列中只能各选一次。")
    if request.input_materials is not None:
        supplied = {item.id: item for item in request.input_materials}
        if not set(identities) <= supplied.keys():
            missing = sorted(set(identities) - supplied.keys())
            raise InvalidInputError(
                f"选择的列与工作副本不符。未找到材料 {missing}，"
                f"可选材料为 {list(supplied)}。展示列和共同样本列都要使用材料编号，"
                "同一测量可能对应多份材料。"
            )
        return working_copies(
            store, research_id, payload, identities, [supplied[key] for key in identities]
        )
    by_id = {item["id"]: item for item in payload["materials"]}
    if not set(identities) <= by_id.keys():
        raise InvalidInputError("Material is not in this research")
    materials = [by_id[identity] for identity in identities]
    require_available(payload, materials)
    selected = []
    for material in materials:
        saved = saved_adoption(store, research_id, material)
        if saved is None:
            raise InvalidInputError(
                "Selected material has no saved adoption; select the source measurement as "
                "a material before exploring it. For original public observations use "
                "code.execute files of kind observations with measurement_ids."
            )
        selected.append(MaterialColumn(material, saved))
    return selected


def _preview(material, adoption):
    """Distinguish temporary selections from the adoption they started from."""
    changes = []
    if material["scope"] != adoption.scope:
        changes.append("scope")
    if code_key(material.get("included_codes")) != code_key(adoption.included_codes):
        changes.append("included_codes")
    return {**material, "working_copy_changes": changes} if changes else material


def transform_inputs(session, record, identities, supplied):
    """Bind the ordered inputs once before reducing material IDs to measurement IDs."""
    store = store_for(session)
    columns = working_copies(store, record.id, record.payload, identities, supplied)
    if len({column.adoption.measurement.id for column in columns}) != len(columns):
        raise InvalidInputError(
            "这项加工需要不同的测量。对于同一测量的多份材料，请分别加工或在探索中并列查看。"
        )
    return _read_columns(store, columns, preview=False)
