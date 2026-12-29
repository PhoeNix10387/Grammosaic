"""Join exactly the selected members to the same installed geographic and tree records."""

from collections import Counter

from grammosaic.data.observation_units import LANGUAGE
from grammosaic.data.sources.frozen import FrozenAssetChangedError
from grammosaic.errors import ConflictError, InvalidInputError

from .common_samples import language_source_keys, materialize
from .pairing_scenarios import read_scenario
from .sample_validation_data import scenario_members


def _source(member, column):
    if column:
        return member["object_keys"][column]
    options = language_source_keys(member)
    if len(options) > 1:
        raise InvalidInputError(
            "Choose a language column_id to identify the tree and location source in this join."
        )
    return options[0] if options else None


def _coordinates(obj):
    geo = obj.get("geography") or {}
    if geo.get("coordinate_status") == "valid":
        return float(geo["latitude"]), float(geo["longitude"])
    return None


def _sites(objects, keys):
    points = Counter(_coordinates(objects[k]) for k in keys)
    missing = points.pop(None, 0)
    return dict(
        objects=len(keys),
        missing_coordinates=missing,
        distinct_sites=len(points),
        shared_sites=sum(n > 1 for n in points.values()),
    )


def sample_relationships(
    foundation, sample, members, column, *, inspect=None, mount=False, scenario_ref=None,
    service=None, study=None,
):
    """Keep sample keys and endpoint keys separate, including a borrowed or unavailable tip."""
    if column and sample["columns"].get(column, {}).get("unit") != LANGUAGE:
        raise InvalidInputError("Choose one original language column_id for the site and tree.")
    pairs = [
        dict(
            language_key=m["language_key"],
            language_object=_source(m, column),
            society_key=m["society_key"],
        )
        for m in members
    ]
    languages = {p["language_object"] for p in pairs} - {None}
    societies = {p["society_key"] for p in pairs} - {None}
    if inspect and inspect not in languages | societies:
        raise InvalidInputError(
            "Select an original language or society object in this joint sample."
        )
    try:
        if sample["read_assets_id"] != foundation.id:
            from .pairing_sources import verify_sample

            if service is None:
                raise ConflictError("No saved evidence for this release.")
            verify_sample(service, study, foundation, sample, societies, languages, trees=True)
        connections = foundation.connections
        wanted = sorted(languages | societies)
        read_objects = connections.attributes if mount else connections.objects
        objects = {o["object_id"]: o for o in read_objects(wanted)} if wanted else {}
        references = {k: objects[k].get("language_reference") or {} for k in languages}
        ref_ids = Counter(r["reference_id"] for r in references.values() if r.get("reference_id"))
        summary = dict(
            members=len(pairs),
            languages=_sites(objects, languages),
            societies=_sites(objects, societies),
            language_match_kinds=dict(
                sorted(
                    Counter(
                        r.get("match_kind") or "unavailable" for r in references.values()
                    ).items()
                )
            ),
            distinct_references=len(ref_ids),
            shared_references=sum(n > 1 for n in ref_ids.values()),
            exact_with_coordinates=sum(
                r.get("match_kind") == "exact_leaf" and _coordinates(objects[k]) is not None
                for k, r in references.items()
            ),
        )
        if mount:
            for pair in pairs:
                ref = references.get(pair["language_object"], {})
                pair.update(reference_id=ref.get("reference_id"), match_kind=ref.get("match_kind"))
            value = dict(
                read_assets_id=sample["read_assets_id"],
                relationship_assets_id=foundation.id,
                sample_ref=sample["sample_ref"],
                column_id=column,
                scenario_ref=scenario_ref,
                summary=summary,
                members=pairs,
                objects=objects,
                foundation=connections.provenance(),
                phylogeny=connections.phylogeny(sorted(ref_ids)) if ref_ids else None,
            )
        else:
            request = dict(
                name="relationships.json", kind="phylogeny", sample_ref=sample["sample_ref"]
            )
            if column:
                request["column_id"] = column
            value = dict(summary=summary, mount=request)
            if inspect:
                value["object"], = connections.with_evidence([objects[inspect]])
        foundation.check()
        return value
    except FrozenAssetChangedError as error:
        raise ConflictError(
            "The installation changed while reading relationships. Reload the source."
        ) from error
    except KeyError as error:
        raise InvalidInputError(
            "Choose an original endpoint with installed geographic or reference records."
        ) from error


def mount_relationships(service, owner, study, foundation, item):
    if item.scenario_ref:
        overview = read_scenario(service, owner, study, dict(scenario_ref=item.scenario_ref))
        sample = materialize(service, owner, study, overview["sample_ref"], include_members=False)
        if any(overview[k] != sample[k] for k in ("read_assets_id", "matching")):
            raise InvalidInputError("Pairing scenario and frozen sample bindings differ.")
        members = scenario_members(service, owner, study, overview)
    else:
        sample = materialize(service, owner, study, item.sample_ref)
        members = sample["members"]
    return sample_relationships(
        foundation, sample, members, item.column_id, mount=True, scenario_ref=item.scenario_ref,
        service=service, study=study,
    )
