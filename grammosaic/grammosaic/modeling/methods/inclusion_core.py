"""One authoritative maximum-inclusion language state rule."""

import math
from collections import Counter

from grammosaic.data.measurements.semantics import compile_value_interpretation
from grammosaic.data.samples.coordinates import valid_area_point
from grammosaic.data.samples.measurement_metadata import numeric_measurement


def usable_records(variable):
    read = compile_value_interpretation(variable.description, variable.interpretations)
    result = {}
    for record in variable.records:
        if record.object_id in result:
            raise ValueError("Multiple observations require resolution")
        result[record.object_id] = record
    return {
        k: r
        for k, r in result.items()
        if r.value_present
        and r.value is not None
        and r.value != ""
        and read(value=r.value, code=r.code, physical_state="present").semantic == "substantive"
    }


def language_states(
    source,
    catalog,
    retained,
    *,
    y_id,
    usable_society_ids=None,
    y_codes=None,
    x_ids=None,
    y_records=None,
    require_spatial=True,
    require_phylogeny=True,
):
    """One state per source-usable Y language; fixed assignments are never recomputed."""
    variables = {v.description.id: v for v in source.variables}
    y = usable_records(variables[y_id]) if y_records is None else y_records
    if usable_society_ids is None:
        ids = x_ids
        if not ids:
            raise ValueError("Inclusion requires explicit X variables or usable society IDs")
        available = []
        for vid in ids:
            variable = variables[vid]
            records = usable_records(variable)
            if numeric_measurement(variable.description, variable.interpretations):
                records = {sid: r for sid, r in records.items() if math.isfinite(float(r.value))}
            available.append(set(records))
        x = set.intersection(*available)
    else:
        x = usable_society_ids
    code_prefix = y_id.rsplit(":", 1)[-1]
    y_codes = y_codes or {code_prefix + "-0": 0, code_prefix + "-1": 1}
    if len(y_codes) != 2 or set(y_codes.values()) != {0, 1}:
        raise ValueError("Inclusion requires one source binary event and complement")
    languages = {lang.object_key: lang for lang in source.population.languages}
    societies = {s.object_key: s for s in source.population.societies}
    objects = catalog.select([*languages, *societies])
    paired, eligible = Counter(), Counter()
    for pair in source.matching.societies:
        lk, sk = pair.language_object_key, pair.society_object_key
        if lk is None:
            continue
        paired[lk] += 1
        if societies[sk].object_id in x:
            eligible[lk] += 1
    reference_kinds = (
        {row["reference_id"]: row["kind"] for row in catalog.header["references"]}
        if catalog.header.get("version") == "foundation-analysis-context-v1"
        else {}
    )
    rows = []
    for lk, language in sorted(languages.items()):
        if language.object_id not in y:
            continue
        record = y[language.object_id]
        if record.code not in y_codes:
            raise ValueError("Unexpected usable Y code")
        context = objects[lk]
        point, phy = context.get("analysis_point", {}), context.get("phylogeny", {})
        if (
            require_spatial
            and (
                point.get("state") != "valid"
                or valid_area_point(point.get("latitude"), point.get("longitude")) is None
            )
        ) or (require_phylogeny and not phy.get("reference_id")):
            raise ValueError(f"Unknown language position or phylogeny: {language.object_id}")
        included = bool(eligible[lk])
        if included != (lk in retained):
            raise ValueError(
                "Maximum source-valid inclusion differs from saved relationship-model sample"
            )
        rows.append(
            dict(
                language_object_key=lk,
                language_id=language.object_id,
                language_name=context.get("name"),
                family_root=context.get("classification", {}).get(
                    "language_classification_root_code"
                ),
                y_code=record.code,
                y=y_codes[record.code],
                included=int(included),
                paired_societies=paired[lk],
                usable_societies=eligible[lk],
                latitude=float(point["latitude"]) if require_spatial else None,
                longitude=float(point["longitude"]) if require_spatial else None,
                coordinate_method=point.get("method"),
                phylogeny_reference_id=phy.get("reference_id"),
                phylogeny_reference_kind=reference_kinds.get(
                    phy.get("reference_id"), phy.get("reference_kind")
                ),
                language_phylogeny=phy,
                language_glottocode=context.get("glottocode"),
                donor_glottocode=phy.get("donor_glottocode"),
            )
        )
    if not retained <= {r["language_object_key"] for r in rows}:
        raise ValueError("Saved sample is outside effective Y population")
    return rows
