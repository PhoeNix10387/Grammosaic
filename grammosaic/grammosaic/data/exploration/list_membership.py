"""Apply a fixed list to a new, independently enumerated observation frame."""

from collections import defaultdict

from grammosaic.data.exploration.coverage import coverage
from grammosaic.data.exploration.measurement_reading import source_code_counts
from grammosaic.data.exploration.sampling import (
    object_source,
    sample_variables,
    select_population_sample,
)
from grammosaic.data.exploration.selected_sites import project_sample, site_objects
from grammosaic.data.exploration.selection import selection_counts
from grammosaic.data.exploration.types import ListMember, MemberListReading, UnmatchedMember
from grammosaic.data.observation_units import LANGUAGE, SOCIETY


def original_member(label, keys, society):
    return ListMember(
        label=label,
        language_keys=sorted(set(keys) - {society}),
        society_key=society,
    )


def match_list(members, sites, *, has_languages, has_societies, sources):
    """Match qualified original keys, never positions, display names, or Glottocodes.

    A new variable can have no value for a *matched* member. That is a missing
    observation in the new sample, not a reason to remove it from this list.
    """
    lookup = defaultdict(set)
    for i, site in enumerate(sites):
        for key in site["object_keys"]:
            lookup[key].add(i)
    mapped, unmatched = set(), []
    for member in members:
        reason = None
        language = (
            {k for k in member.language_keys if k.partition(":")[0] in sources}
            if has_languages
            else set()
        )
        society = member.society_key if has_societies else None
        wanted = language | ({society} if society else set())
        if not wanted or (has_languages and member.language_keys and not language):
            reason = "different_source"
        elif any(k not in lookup for k in wanted):
            reason = "outside_scope"
        else:
            matches = set.intersection(*(lookup[k] for k in wanted))
            if not matches:
                reason = "changed_pair"
            elif len(matches) > 1:
                reason = "ambiguous"
            else:
                index = next(iter(matches))
                site = sites[index]
                # A pair is only portable when the actual endpoints still form the link.
                # A shared code may represent several originals within one source.
                origins = [
                    k.partition(":")[0] for k in site["object_keys"] if k != site["society_key"]
                ]
                if len(origins) != len(set(origins)):
                    reason = "ambiguous"
                else:
                    mapped.add(index)
        if reason:
            unmatched.append(UnmatchedMember(**member.model_dump(), reason=reason))
    return mapped, unmatched


def topology_for_objects(topology, keys):
    """Keep the mounted language bindings and their paths to the displayed roots."""
    languages = [v for v in topology.languages if v.object_key in keys]
    nodes = {n.id: n for n in topology.nodes}
    present = {v.node_id for v in languages if v.node_id is not None}
    kept = set()
    for identity in present:
        while identity in nodes and identity not in kept:
            kept.add(identity)
            identity = nodes[identity].parent_id
    return topology.model_copy(
        update={
            "nodes": [
                v.model_copy(update={"ancestor_only": v.id not in present})
                for v in topology.nodes
                if v.id in kept
            ],
            "edges": [v for v in topology.edges if v.child_id in kept and v.parent_id in kept],
            "languages": languages,
            "language_count": len(languages),
            "unknown_language_count": sum(v.state != "mapped" for v in languages),
            "display_root_ids": sorted(key for key in kept if nodes[key].parent_id not in kept),
            "missing_node_ids": sorted({key for v in languages for key in v.missing_node_ids}),
        }
    )


def restrict_to_list(assets, population, ref, title, members):
    required = sample_variables(population.query)
    sample = select_population_sample(assets, population, population.observations, required)
    sites = sample["sample_sites"]
    columns = [v for v in population.variables if v.column_id in required]
    sources = {object_source(v, population.observations) for v in columns if v.unit == LANGUAGE}
    sources.update(
        o.object_key.partition(":")[0] for o in population.observations if o.unit == LANGUAGE
    )
    selected, unmatched = match_list(
        members,
        sites,
        has_languages=any(v.unit == LANGUAGE for v in columns),
        has_societies=any(v.unit == SOCIETY for v in columns),
        sources=sources,
    )
    keys = site_objects(sites, selected)
    kept = [o for o in population.observations if o.object_key in keys]
    by_column = defaultdict(list)
    for o in kept:
        by_column[o.column_id].append(o)
    variables = []
    for card in population.variables:
        rows = by_column[card.column_id]
        variables.append(
            card.model_copy(
                update={
                    **selection_counts(rows),
                    "scope_object_keys": sorted({o.object_key for o in rows}),
                    "coverage": coverage(rows),
                    "source_code_counts": source_code_counts(rows, card.measurement),
                    "recode_code_ids": list(
                        dict.fromkeys(
                            str(o.value)
                            for o in rows
                            if o.status == "usable" and str(o.value) in card.recode_code_ids
                        )
                    ),
                }
            )
        )
    return population.model_copy(
        update={
            "member_list": MemberListReading(
                ref=ref,
                title=title,
                count=len(members),
                matched=len(members) - len(unmatched),
                unmatched=unmatched,
            ),
            "scope_basis": population.scope_basis
            + " Restricted to matched original members of a fixed list.",
            "restricted_sample": project_sample(sample, selected, allocate=True),
            "variables": variables,
            "observations": kept,
            "formation_source_rows": {
                col: [o for o in rows if o.object_key in keys]
                for col, rows in population.formation_source_rows.items()
            },
            "topology": topology_for_objects(population.topology, keys),
        }
    )
