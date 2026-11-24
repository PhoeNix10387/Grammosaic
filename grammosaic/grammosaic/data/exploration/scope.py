"""Apply each material side’s scope to its original source objects."""

from functools import lru_cache
from pathlib import Path

from grammosaic.data.samples.area_catalog import read_area_catalog
from grammosaic.data.samples.preparation import _identity, _key
from grammosaic.data.samples.preparation_decisions import classification_summary
from grammosaic.data.samples.readable_utils import object_key


def installed_areas(assets):
    assets.check()
    return _installed_areas(assets)


@lru_cache(maxsize=2)
def _installed_areas(assets):
    identity = assets.manifest.get("area_catalog_id")
    if identity is None:
        return {}, set()
    for filename in assets.manifest["dependencies"]:
        path = Path(filename)
        if path.name != "manifest.json":
            continue
        try:
            ledger = read_area_catalog(path.parent)
        except (ValueError, KeyError):
            continue
        if ledger["id"] == identity:
            return {
                (r["target_source"], r["target_table"], r["target_object_id"]): r.get(
                    "prediction_area"
                )
                if r["assignment_state"] == "assigned"
                else None
                for r in ledger["tables"]["assignments"]
            }, {r["area"] for r in ledger["tables"]["representatives"] if r.get("area")}
    raise ValueError("Bound Area catalog is absent from read dependencies")


def scope_members(assets, cards, objects, reports, classification, query, areas):
    def language_ok(code):
        root = classification_summary({"glottocode": code}, classification)[
            "language_classification_root_code"
        ]
        node = classification["languoids"].get(code)
        # An incomplete/unmatched classification remains the explicit unknown group.
        ancestry = {"__unknown__"} if root is None else {*node.get("ancestors", []), code}
        return (
            (query.family_roots is None or bool(ancestry.intersection(query.family_roots)))
            and not ancestry.intersection(query.excluded_family_roots or [])
            and (query.glottocodes is None or code in query.glottocodes)
        )

    def area_ok(area):
        area = area if area is not None else "__unknown__"
        return (query.society_areas is None or area in query.society_areas) and area not in (
            query.excluded_society_areas or []
        )

    result = {}
    for card in cards:
        accepted = set()
        identity = _identity(reports[card.database])
        for identifier, obj in objects[card.database][card.reading.object_table].items():
            key = object_key(
                card.database,
                identity,
                card.reading.object_table,
                identifier,
            )
            if card.database == "dplace":
                keep = (
                    query.society_collection_id is None
                    or _key(obj.get("Contribution_ID")) == query.society_collection_id
                ) and area_ok(areas.get((card.database, card.reading.object_table, identifier)))
            else:
                keep = language_ok(_key(obj.get(card.reading.glottocode_field)))
            if keep:
                accepted.add(key)
        result[card.id] = accepted
    return result
