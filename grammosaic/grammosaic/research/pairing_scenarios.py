"""Save and compare explicitly selected pairings over an immutable common sample."""

import json
import zlib
from collections import Counter, defaultdict
from hashlib import sha256
from math import fsum
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from grammosaic.data.exploration.formation import language_level_counts
from grammosaic.data.exploration.pairing import ambiguous_language_sources
from grammosaic.data.exploration.sampling import UNRESOLVED_REASONS
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import ConflictError, InvalidInputError, NotFoundError
from grammosaic.platform.contracts import Model
from grammosaic.research.common_samples import formation_rows, materialize
from grammosaic.storage.workspace import PairingScenarioPage, PairingScenarioRow

_PAGE_SIZE = 128
_LANGUAGE = "original_language_record"
_UNCERTAIN_LINK = {"coordinate_unresolved", "unresolved_glottocode"}


class PairingChange(Model):
    society_key: str = Field(min_length=1, description="Original D-PLACE society object key.")
    language_key: str | None = Field(
        description="Original key in the baseline language source, or null to leave it unpaired."
    )
    basis: str = Field(
        min_length=1,
        max_length=2000,
        description="Reason for this assignment or for withholding it.",
    )


class PairingScenarioEvaluate(Model):
    sample_ref: str = Field(min_length=1, description="Original unrestricted paired sample.")
    based_on: str | None = Field(
        default=None,
        description="Inherit other assignments from this alternative for the same sample.",
    )
    exact_only: bool = Field(
        default=False,
        description="Compare the baseline with only its fixed exact Glottocode assignments.",
    )
    changes: list[PairingChange] = Field(default_factory=list)

    @model_validator(mode="after")
    def selection(self):
        if "/" in self.sample_ref:
            raise ValueError("Select the original unrestricted paired sample.")
        if self.based_on and self.exact_only:
            raise ValueError("An exact-only comparison uses the original sample.")
        if bool(self.changes) == self.exact_only:
            raise ValueError("Select explicit changes or a fixed exact-only comparison.")
        if len({c.society_key for c in self.changes}) != len(self.changes):
            raise ValueError("Specify at most one change per society.")
        if any(not c.basis.strip() for c in self.changes):
            raise ValueError("Supply a reason for each change.")
        return self


class PairingScenarioRead(Model):
    scenario_ref: str = Field(min_length=1)
    view: Literal["overview", "members", "changes", "groups", "reweighted"] = "overview"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class _Endpoints:
    def __init__(self, service, study, sample, candidates):
        self.columns = sample["columns"]
        # A fixed list may retain just one same-code anchor. It cannot make
        # an unresolved crosswalk in its parent population unique.
        self.language_exclusions = defaultdict(set)
        for row in candidates:
            if not (language := row["language_key"]):
                continue
            for cause in row["exclusions"]:
                column = cause["column_id"]
                if column and self.columns[column]["unit"] == _LANGUAGE:
                    self.language_exclusions[language, column].add(cause["reason"])
        self.applicable = {}
        self.source = {}
        self.sources = {}
        self.linkable = {}
        self.originals = {}
        self.locations = {}
        for column, definition in self.columns.items():
            enumerated = {
                row["object_key"]: row
                for row in formation_rows(service, study, sample, "enumerated_population", column)
            }
            applicable = self.applicable[column] = {
                key: row for key, row in enumerated.items()
                if row.get("applicability") != "not_applicable"
            }
            source = self.source[column] = defaultdict(list)
            for row in formation_rows(service, study, sample, "source_records", column):
                source[row["object_key"]].append(row)
            self.sources[column] = {
                key.partition(":")[0] for key in enumerated.keys() | source.keys()
            }
            self.linkable[column] = defaultdict(set)
            for key, row in enumerated.items():
                if row["glottocode"]:
                    self.linkable[column][row["glottocode"]].add(key)
            for key, rows in source.items():
                row = rows[0]
                if definition["unit"] == _LANGUAGE and row["family_root"] is not None:
                    self.originals[key] = row
                elif definition["unit"] != _LANGUAGE and row["society_area"] is not None:
                    self.locations[key] = row
                if row["glottocode"] and not any(
                    reason["reason"] == "outside_material_scope" for reason in row["exclusions"]
                ):
                    self.linkable[column][row["glottocode"]].add(key)
            for key, row in applicable.items():
                if definition["unit"] == _LANGUAGE:
                    self.originals.setdefault(key, row)
                else:
                    self.locations.setdefault(key, row)

    def assess(self, language_key, society_key, language_source, language_glottocode):
        availability = {}
        matched = {}
        language_columns = {
            column for column, definition in self.columns.items() if definition["unit"] == _LANGUAGE
        }
        cross_source = len(set().union(*(self.sources[c] for c in language_columns))) > 1
        for column, definition in self.columns.items():
            use_language = definition["unit"] == _LANGUAGE
            identity = language_key if use_language else society_key
            keys = {identity} if identity is not None else set()
            if use_language and identity and language_source not in self.sources[column]:
                keys = self.linkable[column][language_glottocode]
            matched[column] = keys
        # A Glottocode can identify multiple originals across the language columns.
        # Do not resolve a tie separately within each column.
        keys_by_source = defaultdict(set)
        if cross_source and language_glottocode:
            for column in language_columns:
                for key in self.linkable[column][language_glottocode] | matched[column]:
                    keys_by_source[key.partition(":")[0]].add(key)
        ambiguous = ambiguous_language_sources(keys_by_source, language_source)
        for column, keys in matched.items():
            inherited = self.language_exclusions.get((language_key, column), set())
            if "ambiguous_language_identity" in inherited or len(keys) > 1 or (
                cross_source
                and self.columns[column]["unit"] == _LANGUAGE
                and any(key.partition(":")[0] in ambiguous for key in keys)
            ):
                availability[column] = dict(
                    status="ambiguous_language_identity",
                    exclusions=sorted(inherited | {"ambiguous_language_identity"}),
                    object_keys=sorted(keys),
                    applicable=None,
                    records=[
                        row for key in sorted(keys) for row in self.source[column].get(key, ())
                    ],
                )
                continue
            key = next(iter(keys), None)
            applicable = self.applicable[column].get(key)
            original = self.source[column].get(key, [])
            if applicable is None:
                causes = inherited | {e["reason"] for row in original for e in row["exclusions"]}
                status = (
                    "outside_material_scope"
                    if "outside_material_scope" in causes
                    else "outside_saved_measurement_scope"
                    if "outside_saved_measurement_scope" in causes
                    else "not_applicable"
                    if original and all(row["status"] == "not_applicable" for row in original)
                    else "no_corresponding_object"
                    if "no_corresponding_object" in causes
                    else "missing_glottocode"
                    if column in language_columns
                    and language_key
                    and not key
                    and not language_glottocode
                    else "no_observation"
                )
                availability[column] = dict(
                    status=status,
                    exclusions=sorted(causes),
                    object_key=key,
                    applicable=False,
                    records=original,
                )
                continue
            records = applicable["records"]
            causes = {e["reason"] for e in applicable["exclusions"]}
            if len(records) > 1:
                status = "multiple_observations"
            elif not records:
                status = next(iter(causes)) if len(causes) == 1 else "no_observation"
            else:
                # The frozen exclusions preserve the saved measurement scope after adoption.
                status = (
                    "outside_saved_measurement_scope"
                    if "outside_saved_measurement_scope" in causes
                    else "outside_category_selection"
                    if records[0]["status"] == "usable" and not records[0]["selection_eligible"]
                    else records[0]["status"]
                )
            availability[column] = dict(
                status=status,
                exclusions=sorted(causes),
                object_key=key,
                applicable=True,
                records=records,
            )
        return availability

    def member(self, language_key, society_key, availability, qualification, objects):
        records = {column: entry["records"][0] for column, entry in availability.items()}
        return {
            "language_key": language_key,
            "society_key": society_key,
            "language_name": objects.get(language_key, {}).get("name")
            or self.originals.get(language_key, {}).get("label"),
            "society_name": objects.get(society_key, {}).get("name")
            or self.locations.get(society_key, {}).get("label"),
            "qualification": qualification,
            "object_keys": {column: row["object_key"] for column, row in records.items()},
            "observation_ids": {column: row["observation_id"] for column, row in records.items()},
            "values": {column: row["value"] for column, row in records.items()},
        }


def _weight(members):
    languages = Counter(row["language_key"] for row in members.values())
    for row in members.values():
        row["weight"] = 1 / languages[row["language_key"]]


def _review_members(baseline, scenario, positions):
    """Only a changed language and its other societies can redistribute contributions.

    Keep both position systems. A selected table row uses its index in that table,
    while a contributor to an estimate always refers to the unrestricted parent.
    """
    changed = {language for language, _ in baseline.keys() ^ scenario.keys()}
    exact = [
        key for key, member in baseline.items() if member["qualification"] == "exact_glottocode"
    ]
    exact_positions = {key: i for i, key in enumerate(exact)}
    for key in sorted(baseline.keys() | scenario.keys()):
        if key[0] not in changed:
            continue
        member = baseline.get(key) or scenario[key]
        yield {
            "original_index": positions.get(key),
            "exact_index": exact_positions.get(key),
            "exact": member["qualification"] == "exact_glottocode",
            "in_scenario": key in scenario,
            **{
                k: member[k]
                for k in ("language_key", "society_key", "language_name", "society_name", "values")
            },
        }


def _counts(members, originals):
    """Use only the jointly usable anchors and their frozen source-declared levels."""
    rows = list(members)
    languages = {row["language_key"] for row in rows}
    return dict(
        count=len(rows),
        language_count=len(languages),
        **language_level_counts(originals.get(key, {"language_key": key}) for key in languages),
        society_count=len({row["society_key"] for row in rows}),
        total_weight=fsum(row["weight"] for row in rows),
    )


def _before(row, member):
    match = row.get("fixed_match") or {}
    state = match.get("state")
    if member is not None:
        status = "included"
    elif state in _UNCERTAIN_LINK or row["common_usable"] is None:
        status = "uncertain"
    elif row["actual_correspondence"]:
        status = "unavailable"
    else:
        status = "unpaired"
    return dict(
        status=status,
        member=member,
        assignment=match or None,
        exclusions=row["exclusions"],
        actual_correspondence=row["actual_correspondence"],
    )


def _pair_states(before, after):
    if before is None and after is None:
        return "excluded"
    if before is None:
        return "added"
    if after is None:
        return "removed"
    return "reweighted" if before["weight"] != after["weight"] else "unchanged"


def _groups(endpoints, baseline, scenario, language_source):
    def by(dimension, key):
        if dimension == "family_root":
            return endpoints.originals.get(key, {}).get("family_root")
        return endpoints.locations.get(key, {}).get("society_area")

    result = []
    for dimension, pair_key, unit in (
        ("family_root", "language_key", "original_language"),
        ("society_area", "society_key", "original_society"),
    ):
        population = defaultdict(set)
        for column, applicable in endpoints.applicable.items():
            is_language = endpoints.columns[column]["unit"] == _LANGUAGE
            if is_language != (unit == "original_language"):
                continue
            for key in applicable:
                if not is_language or key.partition(":")[0] == language_source:
                    population[by(dimension, key)].add(key)
        sides = []
        for members in (baseline, scenario):
            grouped = defaultdict(list)
            for member in members.values():
                grouped[by(dimension, member[pair_key])].append(member)
            sides.append(grouped)
        for group in sorted(
            population.keys() | sides[0].keys() | sides[1].keys(),
            key=lambda k: (k is None, k or ""),
        ):
            rows = []
            eligible = population[group]
            for grouped in sides:
                items = grouped[group]
                covered = {row[pair_key] for row in items}
                rows.append(
                    dict(
                        **_counts(items, endpoints.originals),
                        covered_in_population=len(covered & eligible),
                        covered_outside_population=len(covered - eligible),
                        fraction=len(covered & eligible) / len(eligible) if eligible else None,
                    )
                )
            result.append(
                dict(
                    dimension=dimension,
                    group=group,
                    population_unit=unit,
                    enumerated_population=len(eligible),
                    baseline=rows[0],
                    scenario=rows[1],
                    changed=rows[0] != rows[1],
                )
            )
    # Put the affected populations on the first page, retaining zero-support groups.
    return sorted(result, key=lambda row: not row["changed"])


def _encoded(value):
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _save(service, owner, study, overview, pages):
    digest = sha256(_encoded(overview))
    stored = []
    for view, entries in sorted(pages.items()):
        for start in range(0, len(entries), _PAGE_SIZE):
            content = _encoded(entries[start : start + _PAGE_SIZE])
            digest.update(_encoded([view, start, sha256(content).hexdigest()]))
            stored.append(
                dict(research_id=study, view=view, start=start, rows=zlib.compress(content))
            )
    ref = "pairing-scenario:" + digest.hexdigest()
    overview = {
        **overview,
        "scenario_ref": ref,
        "mount": {"kind": "pairing_scenario", "name": "alternative", "scenario_ref": ref},
    }
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        result = session.execute(
            insert(PairingScenarioRow)
            .values(
                research_id=study, ref=ref, sample_ref=overview["sample_ref"], overview=overview
            )
            .on_conflict_do_nothing()
        )
        if result.rowcount and stored:
            session.execute(
                insert(PairingScenarioPage),
                [{**row, "scenario_ref": ref} for row in stored],
            )
        session.commit()
    return overview


def changed_links(members):
    """Rebuild the simultaneous assignments, including explicit withheld links."""
    chosen = {}
    for row in members:
        side = row["scenario"]
        if not side:
            continue
        if side.get("assignment_status"):
            chosen[row["society_key"]] = row["language_key"]
        elif side["status"] == "excluded_non_exact":
            chosen[row["society_key"]] = None
    return chosen


def read_scenario(service, owner, study, query):
    query = PairingScenarioRead.model_validate(query)
    with service.database.session() as session:
        service.require_owner(session, owner, study)
        overview = session.scalar(
            select(PairingScenarioRow.overview).where(
                PairingScenarioRow.research_id == study,
                PairingScenarioRow.ref == query.scenario_ref,
            )
        )
        if overview is None:
            raise NotFoundError(
                "Pairing scenario does not belong to this study or no longer exists."
            )
        if query.view == "overview":
            return overview
        start = query.offset // _PAGE_SIZE * _PAGE_SIZE
        stop = query.offset + query.limit
        parts = session.scalars(
            select(PairingScenarioPage.rows)
            .where(
                PairingScenarioPage.research_id == study,
                PairingScenarioPage.scenario_ref == query.scenario_ref,
                PairingScenarioPage.view == query.view,
                PairingScenarioPage.start >= start,
                PairingScenarioPage.start < stop,
            )
            .order_by(PairingScenarioPage.start)
        ).all()
    rows = [row for part in parts for row in json.loads(zlib.decompress(part))]
    total = overview["pages"][query.view]
    return {
        "scenario_ref": query.scenario_ref,
        "view": query.view,
        "items": rows[query.offset - start : stop - start],
        "total": total,
        "offset": query.offset,
        "next_offset": stop if stop < total else None,
    }


def _installed_evidence(service, study, sample, changes):
    if not changes:
        return {}
    from grammosaic.research.pairing_evidence import read_pairing_evidence

    evidence = {}
    try:
        foundation = service.exploration_assets()
        from .pairing_sources import verify_sample

        verify_sample(
            service, study, foundation, sample,
            {change.society_key for change in changes},
            {change.language_key for change in changes if change.language_key},
        )
        for change in changes:
            evidence[change.society_key] = read_pairing_evidence(
                foundation.root,
                sample["matching"]["matching_id"],
                change.society_key,
                language_object_ids=[change.language_key] if change.language_key else None,
                limit=1 if change.language_key else 20,
            )
        foundation.check()
    except FrozenAssetChangedError as error:
        raise ConflictError(
            "The installation changed while reading alternatives. Reload the source."
        ) from error
    except (KeyError, ValueError) as error:
        raise InvalidInputError(str(error)) from error
    return evidence


def _alternative(endpoints, change, evidence, language_source):
    language, society = change.language_key, change.society_key
    if language is None:
        return None, dict(
            status="unpaired",
            assignment_status="withheld",
            member=None,
            endpoint_availability=endpoints.assess(None, society, language_source, None),
        )
    (selected,) = evidence["candidates"]
    candidate = selected["recorded_candidate"]
    objects = {language: selected["language"], society: evidence["society"]}
    availability = endpoints.assess(
        language, society, language_source, objects[language]["glottocode"]
    )
    exclusions = {a["status"] for a in availability.values()} - {"usable"}
    member = None
    if not exclusions:
        status = "included"
        member = endpoints.member(
            language,
            society,
            availability,
            candidate["relationship"] if candidate else None,
            objects,
        )
    elif exclusions <= UNRESOLVED_REASONS:
        status = "uncertain"
    else:
        status = "unavailable"
    return candidate, dict(
        status=status,
        assignment_status="recorded_candidate" if candidate else "unrecorded_proposal",
        member=member,
        endpoint_availability=availability,
    )


def evaluate_scenario(service, owner, study, query):
    query = PairingScenarioEvaluate.model_validate(query)
    sample = materialize(service, owner, study, query.sample_ref, weighting="equal_language")
    if not sample["matching"] or not sample.get("formation"):
        raise InvalidInputError("Select a paired sample with a saved formation ledger.")
    if query.based_on:
        from grammosaic.research.pairing_review import scenario_data

        previous, changes = scenario_data(service, owner, study, query.based_on, "changes")
        if previous["sample_ref"] != query.sample_ref or previous["exact_only"]:
            raise InvalidInputError("只能从同一原样本的逐项改配方案接着改。")
        edits = {c.society_key: c for c in query.changes}
        for row in changes:
            society = row["society_key"]
            if society not in edits:
                edits[society] = PairingChange(
                    society_key=society, language_key=row["after_language_key"], basis=row["basis"]
                )
            elif edits[society].language_key == row["before_language_key"]:
                del edits[society]
        if not edits:
            raise InvalidInputError("已全部还原为固定配对，可直接使用原样本。")
        query = query.model_copy(update={"changes": [edits[key] for key in sorted(edits)]})
    language_source = sample["matching"]["language_source"]
    rows = list(formation_rows(service, study, sample, "candidate_pairs"))
    endpoints = _Endpoints(service, study, sample, rows)
    by_society = {row["society_key"]: row for row in rows if row["society_key"]}
    edits = {change.society_key: change for change in query.changes}
    for society, change in edits.items():
        if society not in by_society:
            raise InvalidInputError(
                f"{society} is outside the original sample's candidate population."
            )
        if change.language_key == by_society[society]["language_key"]:
            raise InvalidInputError(f"Choose a different assignment for {society}.")
    evidence = _installed_evidence(service, study, sample, query.changes)
    baseline = {(row["language_key"], row["society_key"]): row for row in sample["members"]}
    scenario = {key: row.copy() for key, row in baseline.items()}
    before_states = {}
    changed_states = {}
    change_rows = []
    for site_index, row in enumerate(rows):
        key = row["language_key"], row["society_key"]
        society = row["society_key"]
        before = before_states[key] = _before(row, baseline.get(key))
        fixed = row.get("fixed_match") or {}
        if society in edits:
            edit = edits[society]
            after_key = edit.language_key, society
            candidate, after = _alternative(endpoints, edit, evidence[society], language_source)
            basis = edit.basis
        elif (
            query.exact_only
            and society is not None
            and fixed.get("state") == "matched"
            and fixed.get("qualification") != "exact_glottocode"
        ):
            if fixed.get("qualification") is None:
                raise InvalidInputError(
                    "The baseline does not identify its fixed pair qualifications."
                )
            after_key = None, society
            candidate = None
            after = dict(status="excluded_non_exact", member=None)
            basis = "Fixed assignment does not have exact Glottocode qualification."
        else:
            continue
        scenario.pop(key, None)
        if after["member"] is not None:
            scenario[after_key] = after["member"]
        if after_key != key:
            changed_states[key] = dict(status="retired_assignment", member=None)
        changed_states[after_key] = after
        change_rows.append(
            dict(
                society_key=society,
                society_name=(endpoints.locations.get(society) or {}).get("label"),
                before_language_name=(endpoints.originals.get(key[0]) or {}).get("label"),
                after_language_name=(endpoints.originals.get(after_key[0]) or {}).get("label"),
                original_site_index=site_index,
                before_language_key=key[0],
                after_language_key=after_key[0],
                before_included=before["member"] is not None,
                after_included=after["member"] is not None,
                before={**before, "endpoint_records": row["materials"]},
                after=after,
                basis=basis,
                candidate=candidate,
                evidence=evidence.get(society),
            )
        )
    change_rows.sort(key=lambda row: not (row["before_included"] or row["after_included"]))
    _weight(scenario)
    comparisons = []
    for language, society in sorted(
        before_states.keys() | changed_states.keys(), key=lambda key: (key[0] or "", key[1] or "")
    ):
        key = language, society
        before = before_states.get(key)
        after = changed_states.get(key, before)
        comparisons.append(
            dict(
                language_key=language,
                society_key=society,
                baseline=({**before, "member": baseline.get(key)} if before is not None else None),
                scenario=({**after, "member": scenario.get(key)} if after is not None else None),
                membership=_pair_states(baseline.get(key), scenario.get(key)),
            )
        )
    groups = _groups(endpoints, baseline, scenario, language_source)
    positions = {key: i for i, key in enumerate(baseline)}
    for item in change_rows:
        item["original_index"] = positions.get((item["before_language_key"], item["society_key"]))
    weight_changes = [
        {
            "society_key": society,
            "language_key": language,
            "language_name": (endpoints.originals.get(language) or {}).get("label"),
            "society_name": (endpoints.locations.get(society) or {}).get("label"),
            "original_index": positions[language, society],
            "values": baseline[language, society]["values"],
            "before": baseline[language, society]["weight"],
            "after": scenario[language, society]["weight"],
        }
        for language, society in sorted(baseline.keys() & scenario.keys())
        if baseline[language, society]["weight"] != scenario[language, society]["weight"]
    ]
    before_status = Counter(
        state["status"] for (_, society), state in before_states.items() if society
    )
    after_status = Counter(
        state["status"]
        for key in before_states.keys() | changed_states.keys()
        if key[1] is not None
        and (state := changed_states.get(key, before_states.get(key))) is not None
        and state["status"] != "retired_assignment"
    )
    pages = {
        "members": comparisons,
        "changes": change_rows,
        "groups": groups,
        "reweighted": weight_changes,
    }
    overview = dict(
        version="pairing-scenario-v2",
        sample_ref=sample["sample_ref"],
        read_assets_id=sample["read_assets_id"],
        matching=sample["matching"],
        kind="alternative",
        exact_only=query.exact_only,
        based_on=query.based_on,
        weighting="equal_language",
        candidate_societies=len(by_society),
        baseline={
            **_counts(baseline.values(), endpoints.originals),
            "society_status_counts": dict(before_status),
        },
        scenario={
            **_counts(scenario.values(), endpoints.originals),
            "society_status_counts": dict(after_status),
        },
        membership_changes=dict(Counter(row["membership"] for row in comparisons)),
        changed_groups=dict(Counter(row["dimension"] for row in groups if row["changed"])),
        pages={view: len(entries) for view, entries in pages.items()},
    )
    from .pairing_projection import trial_candidate
    from .sample_diagnosis import review_facts

    # Keep a compact filter index in the same immutable object. A live
    # judgment projection never needs to decompress source citations or raw values.
    pages["review_members"] = list(_review_members(baseline, scenario, positions))
    pages["review"] = []
    for change in change_rows:
        raw = by_society[change["society_key"]]
        revised = trial_candidate(raw, change, sample["columns"])
        item = {k: change[k] for k in ("society_key", "original_site_index")}
        for name, candidate in (("before", raw), ("after", revised)):
            item[name] = dict(
                language=candidate["language_key"],
                audit=review_facts(candidate, sample["columns"], endpoints.applicable),
            )
        pages["review"].append(item)
    return _save(service, owner, study, overview, pages)
