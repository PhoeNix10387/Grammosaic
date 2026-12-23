"""Reconstruct alternative matches in a script from mounted frozen inputs."""

from collections import Counter

from research_methods.linkage import Linkage

from grammosaic.errors import InvalidInputError


class PairingTrials:
    """Recompute membership and descriptive weights after a whole reassignment.

    Withhold existing links directly. New endpoints must come from a saved
    scenario against this original sample, including unsuccessful candidates.
    No study state is changed. Only the named source population is considered.
    """

    def __init__(self, sample, choices, *, scenarios=(), forbidden=()):
        if not sample["matching"] or sample.get("match_filter"):
            raise InvalidInputError("Mount the original paired common sample.")
        self.sample_ref = sample["sample_ref"]
        self.weighting = sample["weighting"]
        baseline, self.records, self.references = {}, {}, {}
        for member in sample["members"]:
            k, v = member["society_key"], member["language_key"]
            if k in baseline:
                raise InvalidInputError("Resolve duplicated society assignments first.")
            baseline[k] = v
            self.records[k, v] = ("included", member)
        touched = {s for options in choices.values() for edits in options.values() for s in edits}
        for alternative in scenarios:
            origin = alternative["overview"]
            if origin["sample_ref"] != self.sample_ref:
                raise InvalidInputError("Only combine alternatives to the same frozen sample.")
            for row in alternative["members"]:
                k, v = row["society_key"], row["language_key"]
                if k not in touched:
                    continue
                if row["baseline"] is not None:
                    if k in baseline and baseline[k] != v:
                        raise InvalidInputError("Inconsistent original assignment.")
                    baseline[k] = v
                    self.records.setdefault(
                        (k, v), (row["baseline"]["status"], row["baseline"]["member"])
                    )
                side = row["scenario"]
                if v is None or not side or side["status"] == "retired_assignment":
                    continue
                if (k, v) not in self.records:
                    self.records[k, v] = side["status"], side["member"]
                    self.references[k, v] = origin["scenario_ref"]
        self.plan = Linkage(baseline, choices, forbidden=forbidden)
        for options in self.plan.choices.values():
            for edits in options.values():
                if any(v is not None and (k, v) not in self.records for k, v in edits.items()):
                    raise InvalidInputError("Mount a saved scenario for the proposed new endpoint.")

    def view(self, links, *, weighting=None):
        """Return a trial on its effective members, with explicit unavailable links."""
        rule = self.weighting if weighting is None else weighting
        if rule not in {"members", "equal_language"} or links.keys() != self.plan.baseline.keys():
            raise InvalidInputError("Give the complete assignment and its counting rule.")
        members, exclusions, used = [], {}, set()
        for k, v in links.items():
            if v is None:
                exclusions[k] = "unpaired" if self.plan.baseline[k] is None else "withheld"
                continue
            if (k, v) not in self.records:
                raise InvalidInputError("Use an endpoint from the original or a mounted trial.")
            status, row = self.records[k, v]
            if (k, v) in self.references:
                used.add(self.references[k, v])
            if row is None:
                exclusions[k] = status
            else:
                members.append(row.copy())
        counts = Counter(row["language_key"] for row in members)
        members.sort(key=lambda row: (row["language_key"], row["society_key"]))
        for row in members:
            row["weight"] = 1 / counts[row["language_key"]] if rule == "equal_language" else 1.0
        return dict(
            sample_ref=self.sample_ref,
            scenario_refs=sorted(used),
            weighting=rule,
            members=members,
            language_count=len(counts),
            society_count=len(members),
            excluded=exclusions,
            assignments=links.copy(),
        )

    def compare(self, evaluate, *, weighting=None, **options):
        """evaluate(view) runs after reweighting, with options forwarded to Linkage.compare."""
        return self.plan.compare(
            lambda links: evaluate(self.view(links, weighting=weighting)), **options
        )

    def propagate(self, resolve, *, weighting=None, **options):
        """Resolve remaining social uncertainties within each reweighted view.

        Use a base sample formed without requiring the uncertain field. Supply
        values on the original society axis inside resolve, then recompute the
        analysis membership, denominators and usable strata for each completion.
        """
        return self.plan.propagate(
            lambda links: resolve(self.view(links, weighting=weighting)), **options
        )
