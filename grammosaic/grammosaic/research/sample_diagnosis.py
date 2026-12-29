"""Read candidate losses and within-group support from a single frozen sample."""

from collections import Counter, defaultdict
from itertools import combinations

from grammosaic.data.exploration.formation import (
    language_level_counts,
    language_object_level,
    scoped_language_key,
)
from grammosaic.data.exploration.measurement_reading import display_codes
from grammosaic.data.observation_units import LANGUAGE, SOCIETY
from grammosaic.errors import InvalidInputError
from grammosaic.research.common_samples import formation_rows, materialize
from grammosaic.research.sample_filters import AuditQuery
from grammosaic.research.sample_support import (
    direct_support,
    evidence_concentration,
    outcome_variation,
)

GROUP_SOURCES = {
    "family_root": "Glottolog classification root of the language endpoint",
    "language_area": "AUTOTYP Area assigned at the language endpoint",
    "society_area": "AUTOTYP Area assigned at the society endpoint",
    "language_key": "Original language key or frozen cross-source join anchor",
    "source": "Sources of the represented endpoints, including their versions",
    "wals_family": "WALS languages.csv Family",
    "wals_macroarea": "WALS languages.csv Macroarea",
    "wals_genus": "WALS languages.csv Genus",
    "wals_parent_id": "WALS languages.csv Parent_ID (immediate parent, check its level)",
}
MISSING = {"no_observation", "source_missing", "unknown", "empty_value", "null_value"}


def _single(column, endpoint):
    return {
        "id": endpoint["id"],
        "site_index": endpoint.get("site_index"),
        "language_key": endpoint["language_key"],
        "society_key": endpoint["society_key"],
        "label": endpoint["label"],
        "exclusions": endpoint["exclusions"],
        "materials": {
            column: {
                "object_keys": [endpoint["object_key"]],
                "records": endpoint["records"],
            }
        },
        "actual_correspondence": None,
        "common_usable": not endpoint["exclusions"],
        "fixed_match": None,
    }


def _code(rows):
    if len(rows) == 1 and rows[0]["status"] == "usable":
        value = rows[0]["value"]
        return str(value) if value is not None else None
    return None


def _condition(probe, materials):
    """A proxy does not turn an unobserved value into an attestation or a confirmed absence."""
    if probe is None:
        return None
    target = materials[probe.target]["records"]
    actual = {row["status"] for row in target}
    other = _code(materials[probe.indicator]["records"])
    positive = other in probe.supporting_codes
    negative = other in probe.contrary_codes
    if "usable" in actual:
        return "conflict" if negative or "not_applicable" in actual else "attested"
    if "not_applicable" in actual:
        return "conflict" if positive else "not_applicable"
    return "supported" if positive else "contrary" if negative else "unknown"


def _one(values):
    known = {v for v in values if v is not None}
    return next(iter(known)) if len(known) == 1 else None


def _attributes(row, columns, endpoints):
    languages, societies, sources = {}, {}, set()
    for column, material in row["materials"].items():
        for key in material["object_keys"]:
            endpoint = endpoints[column].get(key)
            if not endpoint:
                continue
            collection = languages if columns[column]["unit"] == LANGUAGE else societies
            collection[key] = endpoint
            for record in endpoint["records"]:
                source = record["source"]
                sources.add(source["source"] + "@" + str(source.get("version") or "?"))
    # For mixed language sources the pairing anchor determines the spatial location.
    language = scoped_language_key(row)
    anchor = languages.get(language)
    points = [anchor] if anchor else list(languages.values())
    groups = {
        "family_root": _one(e["family_root"] for e in points),
        "language_area": _one(e["society_area"] for e in points),
        "society_area": _one(e["society_area"] for e in societies.values()),
        "language_key": language,
        "source": " + ".join(sorted(sources)) or None,
    }
    for field in ("family", "macroarea", "genus", "parent_id"):
        groups["wals_" + field] = _one(
            (e.get("source_groups") or {}).get("wals.languages." + field)
            for e in languages.values()
        )
    coords = {}
    for name, entries in (("language", points), ("society", list(societies.values()))):
        positions = {(e.get("longitude"), e.get("latitude")) for e in entries}
        if len(positions) == 1:
            lon, lat = positions.pop()
            if lon is not None and lat is not None:
                coords[name] = [lon, lat]
    paths = [e["classification_path"] for e in points if e.get("classification_path")]
    path = paths[0] if paths and all(p == paths[0] for p in paths) else []
    attrs = {
        "language_object_level": language_object_level(anchor or row) if language else None,
        "classification_path": path,
        "glottolog_pseudo_root_id": path[0]["id"] if path and path[0].get("pseudo_root") else None,
        "family": groups["family_root"],
        "family_name": _one(e.get("family_name") for e in points),
        "language_area": groups["language_area"],
        "society_area": groups["society_area"],
        "positions": coords,
        "glottocode": _one(e.get("glottocode") for e in points),
    }
    return groups, attrs


def _candidate(raw, columns, endpoints, audit):
    groups, attributes = _attributes(raw, columns, endpoints)
    language = groups["language_key"]
    if len(columns) == 1:
        connection = "single"
    elif raw["actual_correspondence"]:
        connection = "connected"
    elif raw["society_key"] is None and any(c["unit"] == SOCIETY for c in columns.values()):
        connection = "language_without_society"
    elif language is None and any(c["unit"] == LANGUAGE for c in columns.values()):
        connection = "society_without_language"
    else:
        connection = "unresolved_correspondence"
    materials = raw["materials"]
    absent, missing = set(), set()
    for item in raw["exclusions"]:
        col = item.get("column_id")
        if col and materials[col]["object_keys"]:
            absent.add(col)
            if item["reason"] in MISSING:
                missing.add(col)
    return {
        "id": raw["id"],
        "language_key": language,
        "society_key": raw["society_key"],
        "label": raw["label"],
        "connection": connection,
        "usable": raw["common_usable"] is True,
        "unavailable": sorted(absent),
        "missing": sorted(missing),
        "causes": raw["exclusions"],
        "groups": groups,
        **attributes,
        "condition": _condition(audit.condition, materials),
        "arm": _code(materials[audit.contrast.column_id]["records"]) if audit.contrast else None,
        "outcome": _code(materials[audit.outcome]["records"]) if audit.outcome else None,
        "values": {
            c: _code(materials[c]["records"])
            for c in {f.column_id for f in audit.base_codes + audit.codes}
        },
        "original": raw,
    }


def review_facts(candidate, columns, endpoints):
    """Only the selection fields needed to check a later correspondence decision."""
    from .sample_filters import AuditPosition

    row = _candidate(candidate, columns, endpoints, AuditPosition())
    return {
        **{k: row[k] for k in ("id", "connection", "usable", "unavailable", "groups")},
        "classification_path": [{"id": n["id"]} for n in row["classification_path"]],
        "records": {
            k: [{"value": v.get("value"), "status": v["status"]} for v in material["records"]]
            for k, material in candidate["materials"].items()
        },
    }


def selected_for_review(facts, site, audit):
    """Apply the same selection and complement as the original diagnostic, not a page offset."""
    row = dict(facts, site_index=site)
    row["values"] = {k: _code(records) for k, records in facts["records"].items()}
    row["arm"] = row["values"][audit.contrast.column_id] if audit.contrast else None
    row["condition"] = _condition(
        audit.condition, {k: dict(records=v) for k, v in facts["records"].items()}
    )
    return _in_base(row, audit) and _in_selection(row, audit, audit.members, audit.site_indices)


def _frame(service, study, sample, audit):
    columns = sample["columns"]
    endpoints = {
        col: {
            r["object_key"]: r
            for r in formation_rows(service, study, sample, "enumerated_population", col)
        }
        for col in columns
    }
    _check_columns(audit, columns, endpoints)
    if len(columns) == 1:
        column = next(iter(columns))
        candidates = (_single(column, e) for e in endpoints[column].values())
    else:
        candidates = formation_rows(service, study, sample, "candidate_pairs")
    qualification = sample.get("match_filter")
    for index, raw in enumerate(candidates):
        if qualification and (
            not raw["common_usable"]
            or (raw.get("fixed_match") or {}).get("qualification") != qualification
        ):
            continue
        row = _candidate(raw, columns, endpoints, audit)
        row["site_index"] = index if len(columns) > 1 else raw.get("site_index")
        yield row


def _in_base(row, audit):
    if audit.base == "joint" and not row["usable"]:
        return False
    if audit.base == "corresponding" and row["connection"] not in ("connected", "single"):
        return False
    return (not audit.contrast or row["arm"] in audit.contrast.codes) and all(
        row["values"][f.column_id] in f.codes for f in audit.base_codes
    )


def _in_selection(row, audit, ids, sites):
    selected = (
        (ids is None or row["id"] in ids)
        and (sites is None or row["site_index"] in sites)
        and all(row["values"][f.column_id] in f.codes for f in audit.codes)
        and (
            audit.pattern is None
            or (
                row["connection"] == audit.pattern.connection
                and row["unavailable"] == sorted(audit.pattern.unavailable)
            )
        )
        and (audit.group is None or audit.group == [row["groups"][dim] for dim in audit.by])
        and (
            audit.lineage is None
            or any(n["id"] == audit.lineage for n in row["classification_path"])
        )
        and (not audit.condition_state or row["condition"] == audit.condition_state)
    )
    return not selected if audit.complement else selected


def _totals(rows):
    languages = Counter(row["language_key"] for row in rows if row["language_key"])
    societies = {row["society_key"] for row in rows if row["society_key"]}
    return {
        "units": len(rows),
        "languages": len(languages),
        **language_level_counts(rows),
        "societies": len(societies),
        "joint": sum(row["usable"] for row in rows),
        "repeated_languages": sum(n > 1 for n in languages.values()),
        "largest_language_contribution": max(languages.values(), default=0),
        "unknown_family": sum(
            row["language_key"] is not None and not row["family"] for row in rows
        ),
    }


def _groups(rows, base, audit, *, include_empty):
    result = []
    if not audit.by and not audit.contrast:
        return result, 0

    def group_key(row):
        return tuple(row["groups"][dim] for dim in audit.by)

    grouped = defaultdict(list)
    for row in rows:
        grouped[group_key(row)].append(row)
    denominators = Counter(map(group_key, base))
    # A selected event can have zero occurrences in a represented stratum.
    # Inspecting one group (or its complement) still restricts the group list.
    show_base = include_empty and audit.by and audit.group is None
    for key in denominators if show_base else grouped:
        values = grouped[key]
        item = {"group": list(key), "base_units": denominators[key], **_totals(values)}
        if audit.outcome:
            item.update(outcome_variation(values, audit))
        if audit.contrast:
            counts = Counter(r["arm"] for r in values)
            left, right = (counts[k] for k in audit.contrast.codes)
            support = direct_support(values, audit)
            if None in key:
                support.update(supported=False, comparable_rows=0)
            item.update(
                observations=support,
                arms=[left, right],
                support="empty_selection"
                if not values
                else "unknown_group"
                if None in key
                else "one_side"
                if not min(left, right)
                else "singleton_side"
                if min(left, right) == 1
                else "both",
                shared_languages=len(
                    set.intersection(
                        *[
                            {
                                r["language_key"]
                                for r in values
                                if r["arm"] == code and r["language_key"]
                            }
                            for code in audit.contrast.codes
                        ]
                    )
                ),
            )
        result.append(item)
    result.sort(key=lambda item: (-item["units"], str(item["group"])))
    return result, len(denominators)


def _patterns(rows):
    counts = Counter((r["connection"], tuple(r["unavailable"])) for r in rows)
    return [
        {"pattern": {"connection": link, "unavailable": list(cols)}, "units": count}
        for (link, cols), count in counts.most_common()
    ]


def _summary(rows, base, audit, groups):
    missing, overlap, causes, conditions = (Counter() for _ in range(4))
    for row in rows:
        missing.update(row["missing"])
        overlap.update(combinations(row["missing"], 2))
        causes.update({c["reason"] for c in row["causes"]})
        if row["condition"]:
            conditions[row["condition"]] += 1
    result = {
        "base": _totals(base),
        "selected": _totals(rows),
        "connections": dict(Counter(r["connection"] for r in rows)),
        "patterns": _patterns(rows),
        "reasons": dict(causes),
        "missing_by_column": dict(missing),
        "missing_overlaps": [
            {"columns": list(columns), "units": n} for columns, n in overlap.most_common()
        ],
        "group_sources": {key: GROUP_SOURCES[key] for key in audit.by},
        "group_count": len(groups),
    }
    if audit.outcome:
        result["outcome"] = outcome_variation(rows, audit)
    if audit.condition:
        result["conditions"] = dict(conditions)
    if audit.contrast:
        supported = [g for g in groups if g["support"] in {"both", "singleton_side"}]
        result["within_group"] = {
            "codes": list(audit.contrast.codes),
            "groups_by_support": dict(Counter(g["support"] for g in groups)),
            "observed_contrasts": {
                "basis": "distinct_outcome_observations"
                if audit.outcome
                else "distinct_primary_endpoints",
                "groups": sum(g["observations"]["supported"] for g in groups),
                "rows": sum(g["observations"]["comparable_rows"] for g in groups),
                "one_distinct_pair_only": sum(
                    g["observations"]["maximum_disjoint_pairs"] == 1
                    and g["observations"]["supported"]
                    for g in groups
                ),
                "not_supported_among_two_sided": sum(
                    not g["observations"]["supported"] for g in supported
                ),
            },
            "two_sided_groups": len(supported),
            "two_sided_units": sum(g["units"] for g in supported),
            "both_at_least_two_units": sum(g["units"] for g in supported if g["support"] == "both"),
        }
    return result


def _dependencies(rows, columns):
    """List shared originals and direct inputs without inferring independence."""
    links = {column: set() for column in columns}
    for column, card in columns.items():
        ref = card.get("source_measurement") or {}
        links[column].add(ref.get("id") or card["measurement_id"])
    for row in rows:
        for column, values in row["original"]["materials"].items():
            for record in values["records"]:
                for direct in record["inputs"]:
                    if not direct.get("roles") or "calculation" in direct["roles"]:
                        links[column].add(direct["measurement_id"])
    return [
        {"columns": [first, second], "shared_measurement_ids": sorted(shared)}
        for first, second in combinations(sorted(columns), 2)
        if (shared := links[first] & links[second])
    ]


def _check_columns(audit, columns, endpoints):
    codes = defaultdict(set)
    for choice in audit.base_codes + audit.codes:
        codes[choice.column_id].update(choice.codes)
    requested = set(audit.pattern.unavailable) if audit.pattern else set()
    if audit.condition:
        requested.add(audit.condition.target)
        codes[audit.condition.indicator].update(
            audit.condition.supporting_codes + audit.condition.contrary_codes
        )
    if audit.contrast:
        if not all(code.strip() for code in audit.contrast.codes):
            raise InvalidInputError("Use nonempty group codes for a contrast.")
        codes[audit.contrast.column_id].update(audit.contrast.codes)
    if audit.outcome is not None:
        requested.add(audit.outcome)
    unknown = (requested | codes.keys()) - columns.keys()
    if unknown:
        raise InvalidInputError(
            f"Unknown column {min(unknown)!r}. Use column IDs from this sample's overview."
        )
    for column, selected in codes.items():
        if columns[column]["kind"] == "continuous":
            raise InvalidInputError(f"Category codes do not apply to continuous column {column}.")
        declared = columns[column].get("categories")
        levels = declared or display_codes(
            (
                record["value"]
                for endpoint in endpoints[column].values()
                for record in endpoint["records"]
                if record["status"] == "usable"
            ),
            column,
        )
        if unknown := selected - levels.keys():
            view = (
                "view=levels"
                if declared
                else "view=formation and stage=enumerated_population on the full sample"
            )
            raise InvalidInputError(
                f"Unknown code {min(unknown)!r} for {column}. "
                f"Read exploration.sample with this column_id and {view}."
            )

    units = {column["unit"] for column in columns.values()}
    if audit.pattern:
        link = audit.pattern.connection
        absent_unit = {
            "language_without_society": SOCIETY,
            "society_without_language": LANGUAGE,
        }.get(link)
        if (link == "single") != (len(columns) == 1):
            width = "one column" if len(columns) == 1 else f"{len(columns)} columns"
            raise InvalidInputError(
                f"Invalid pattern.connection {link!r} for {width}. "
                "'single' is for one column only. "
                "Use 'connected' for columns matched on the same object. "
                "Reuse the exact pattern in the overview."
            )
        if absent_unit and units != {LANGUAGE, SOCIETY}:
            raise InvalidInputError(
                f"Pattern connection {link!r} does not apply here. Read patterns in the overview."
            )
        if any(columns[c]["unit"] == absent_unit for c in audit.pattern.unavailable):
            raise InvalidInputError(
                f"For {link}, unavailable may only list columns on a present endpoint. "
                "Read patterns in the overview."
            )
    for dim in audit.by:
        if dim == "source":
            continue
        unit = SOCIETY if dim == "society_area" else LANGUAGE
        if unit not in units:
            raise InvalidInputError(f"Grouping by {dim} requires a {unit} column.")
        if dim.startswith("wals_"):
            field = "wals.languages." + dim.removeprefix("wals_")
            if not any(
                field in (endpoint.get("source_groups") or {})
                for population in endpoints.values()
                for endpoint in population.values()
            ):
                raise InvalidInputError(f"Grouping by {dim} requires frozen {GROUP_SOURCES[dim]}.")


def _reference_rows(frame, audit):
    """Check each identity in the full frame, even if another restriction removes every row."""
    members = set(audit.members or ())
    sites = set(audit.site_indices or ())
    lineage = audit.lineage
    groups = dict(zip(audit.by, audit.group, strict=True)) if audit.group is not None else {}
    base = []
    for row in frame:
        members.discard(row["id"])
        sites.discard(row["site_index"])
        if lineage is not None and any(n["id"] == lineage for n in row["classification_path"]):
            lineage = None
        for dim in audit.by:
            if dim in groups and groups[dim] == row["groups"][dim]:
                del groups[dim]
        if _in_base(row, audit):
            base.append(row)
    if members:
        raise InvalidInputError(
            f"Unknown candidate ID {min(members)!r}. Read candidate IDs with view=members."
        )
    if sites:
        raise InvalidInputError(
            f"Selected position {min(sites)} is outside this frozen frame. "
            "Read site_index with view=members."
        )
    if lineage is not None:
        raise InvalidInputError(
            f"Unknown lineage {lineage!r}. Read classification_path IDs with view=points."
        )
    if groups:
        dim, key = next(iter(groups.items()))
        raise InvalidInputError(
            f"Unknown {dim} key {key!r}. Read view=groups with only {dim} in by and omit group."
        )
    return base


def _atlas(base, selected):
    """Small visual marks over the whole frame. The paged originals never enter this layer."""
    chosen = {row["id"] for row in selected}
    nodes, points = {}, []
    for row in base:
        path = row["classification_path"]
        for node in path:
            nodes[node["id"]] = node["name"]
        points.append(
            {
                "id": row["id"],
                "label": row["label"],
                "selected": row["id"] in chosen,
                "path": [node["id"] for node in path],
                "positions": row["positions"],
            }
        )
    return {"nodes": nodes, "points": points}


def diagnose_sample(service, owner, study, query: AuditQuery, *, mount=False, atlas=False):
    audit = query.audit
    sample = materialize(
        service,
        owner,
        study,
        query.sample_ref,
        include_members=False,
        include_parent_formation=True,
    )
    if sample["match_filter"] and audit.base != "joint":
        parent = sample["sample_ref"].partition("/")[0]
        raise InvalidInputError(
            "This selection contains complete pairs only. Use base=joint here, "
            f"or sample_ref={parent} to examine losses before selection."
        )
    base = _reference_rows(_frame(service, study, sample, audit), audit)
    ids = set(audit.members) if audit.members is not None else None
    sites = set(audit.site_indices) if audit.site_indices is not None else None
    rows = [row for row in base if _in_selection(row, audit, ids, sites)]
    groups, base_group_count = _groups(rows, base, audit, include_empty=query.view == "groups")
    position = audit.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    result = {
        "sample_ref": query.sample_ref,
        "audit": position,
        "unit": sample["unit"]
        if audit.base != "candidates" or not sample["matching"]
        else "pairs_and_unpaired_endpoints",
        "read_assets_id": sample["read_assets_id"],
        "glottolog_source": sample["formation"].get("glottolog_source"),
        "shared_measurements": _dependencies(rows, sample["columns"]),
        "columns": {
            k: {"name": c["name"], "measurement_id": c["measurement_id"], "unit": c["unit"]}
            for k, c in sample["columns"].items()
        },
        "view": query.view,
        **_summary(rows, base, audit, [group for group in groups if group["units"]]),
    }
    if audit.by:
        result["base_group_count"] = base_group_count
    if sample.get("matching"):
        # A later question decision does not change the table in this frozen sample.
        result["matching"] = sample["matching"]
    if audit.complement:
        result["matched_before_complement"] = len(base) - len(rows)
    if sample["match_filter"]:
        result["match_filter"] = sample["match_filter"]
    works = []
    if audit.contrast:
        result["within_group"]["concentration"], works = evidence_concentration(
            rows, audit, details=query.view == "works"
        )
    elif query.view == "works":
        raise InvalidInputError("Specify the contrast to examine overlap in cited works.")
    if atlas:
        result["atlas"] = _atlas(base, rows)
        result["base_patterns"] = _patterns(base)
    if mount:
        return {
            **result,
            "sample_reading": {"weighting": "members", "audit": position},
            "columns": sample["columns"],
            "rows": rows,
        }
    if query.view != "overview":
        items = {"groups": groups, "works": works}.get(query.view, rows)
        page = items[query.offset : query.offset + query.limit]
        if query.view == "points":
            keys = (
                "id",
                "label",
                "language_key",
                "language_object_level",
                "society_key",
                "positions",
                "classification_path",
                "glottolog_pseudo_root_id",
                "family",
                "family_name",
                "language_area",
                "society_area",
                "connection",
                "unavailable",
            )
            page = [{k: item[k] for k in keys} for item in page]
        if query.view == "members":
            page = [
                {
                    k: v
                    for k, v in item.items()
                    if k not in {"original", "groups", "classification_path"}
                }
                for item in page
            ]
        result.update(rows=page, offset=query.offset, total=len(items))
    return result
