"""Propagate competing record links as whole assignments, without inventing odds."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import fsum, isclose, isfinite

from .identification import RangeResult, Unknown, _selections, configurations
from .method_references import method_references


def _name(key):
    return isinstance(key, str) and bool(key.strip())


class Linkage:
    """One possible endpoint (or no link) per source. Unedited links stay fixed.

    Each named choice can change several sources together. Choices cover
    disjoint sources. Joint restrictions can forbid any combination of options.
    """

    def __init__(self, baseline, choices, *, forbidden=()):
        self.baseline = dict(baseline)
        if not self.baseline or not all(
            _name(k) and (v is None or _name(v)) for k, v in self.baseline.items()
        ):
            raise ValueError("Identify sources and their original links")
        self.choices, self.forbidden = {}, []
        if not choices:
            raise ValueError("Specify the competing assignments")
        touched = set()
        for key, options in choices.items():
            if not _name(key) or not options or not all(map(_name, options)):
                raise ValueError("Name each choice and its options")
            used, changes = set(), {}
            seen = set()
            for option, edits in options.items():
                if not isinstance(edits, Mapping) or edits.keys() - self.baseline.keys():
                    raise ValueError("Use only known source records")
                if not all(v is None or _name(v) for v in edits.values()):
                    raise ValueError("Choose an endpoint or explicitly withhold this link")
                diff = {k: v for k, v in edits.items() if v != self.baseline[k]}
                identity = frozenset(diff.items())
                if identity in seen:
                    raise ValueError("Two options encode the same complete assignment")
                seen.add(identity)
                used.update(diff)
                changes[option] = diff
            if touched & used:
                raise ValueError("Group linked changes to the same source into one choice")
            touched.update(used)
            self.choices[key] = changes
        for when, reason in forbidden:
            if (
                not when
                or not _name(reason)
                or any(k not in self.choices or v not in self.choices[k] for k, v in when.items())
            ):
                raise ValueError("Explain the incompatible combination of named options")
            self.forbidden.append((dict(when), reason))

    def reason(self, selected):
        if self.choices.keys() != selected.keys() or any(
            selected[k] not in options for k, options in self.choices.items()
        ):
            raise ValueError("Select one option for every choice")
        return next(
            (reason for when, reason in self.forbidden if when.items() <= selected.items()), None
        )

    def assignment(self, selected):
        """Reconstruct all links for a named trial, including fixed and withheld records."""
        if reason := self.reason(selected):
            raise ValueError(reason)
        links = self.baseline.copy()
        for factor, option in selected.items():
            links.update(self.choices[factor][option])
        return links

    def _domains(self):
        return tuple(Unknown(k, "pairing", tuple(v)) for k, v in self.choices.items())

    def propagate(self, resolve, *, target, assumptions, reject=None, draws=None, seed=None):
        """Evaluate a conditional domain after each complete assignment.

        resolve(links) returns an identification.RangeResult for the SAME scalar,
        or a reason the assigned sample cannot support it. Neither arbitrary
        combinations of inactive gaps nor probability weights are introduced.
        """
        if not _name(target) or not _name(assumptions):
            raise ValueError("State the common target and the assumptions on the links")
        domains = self._domains()
        trials = []
        for options in _selections(domains, draws, seed):
            selected = dict(zip(self.choices, options, strict=True))
            reason = self.reason(selected)
            if reason is None:
                links = self.assignment(selected)
                if reject:
                    reason = reject(links.copy())
            if reason is not None:
                if not _name(reason):
                    raise ValueError("Explain why this assignment is infeasible")
                trials.append(ConditionalTrial(selected, "excluded", reason))
                continue
            resolved = resolve(links)
            if _name(resolved):
                trials.append(ConditionalTrial(selected, "undefined", resolved))
            elif not isinstance(resolved, RangeResult) or resolved.target != target:
                raise ValueError("Return a conditional range for the same target or give a reason")
            else:
                trials.append(ConditionalTrial(selected, resolved.status, result=resolved))
        return ConditionalRanges(target, assumptions, trials, seed)

    def compare(self, evaluate, *, target, assumptions, reject=None, draws=None, seed=None):
        """Call evaluate(links) once per feasible trial. A string explains a lost contrast."""

        def restriction(selected):
            return self.reason(selected) or (reject(self.assignment(selected)) if reject else None)

        return configurations(
            self._domains(),
            lambda selected: evaluate(self.assignment(selected)),
            reject=restriction,
            target=target,
            assumptions=assumptions,
            draws=draws,
            seed=seed,
        )


@dataclass(frozen=True)
class ConditionalTrial:
    selection: dict[str, str]
    status: str
    reason: str | None = None
    result: RangeResult | None = None


@dataclass(frozen=True)
class ConditionalRanges:
    """Separate nested evidence, including infeasible and unestimable trials."""

    target: str
    assumptions: str
    trials: list[ConditionalTrial]
    seed: int | None

    @property
    def status(self):
        states = {trial.status for trial in self.trials} - {"infeasible", "excluded"}
        if self.seed is not None or "explored" in states:
            return "explored"
        if not states:
            return "infeasible"
        if "unresolved" in states:
            return "unresolved"
        if states == {"undefined"}:
            return "undefined"
        if states & {"conditional", "undefined"}:
            return "conditional"
        low, high = self.extrema()
        return "identified" if low[1].value == high[1].value else "bounded"

    def extrema(self):
        """Observed extrema with trial index and within-trial assumptions preserved."""
        results = [(i, t.result) for i, t in enumerate(self.trials) if t.result]
        low = [(i, r.minimum) for i, r in results if r.minimum]
        high = [(i, r.maximum) for i, r in results if r.maximum]
        return (
            min(low, key=lambda x: x[1].value, default=None),
            max(high, key=lambda x: x[1].value, default=None),
        )

    @property
    def bounds(self):
        if self.status not in {"identified", "bounded"}:
            return None
        return tuple(endpoint.value for _, endpoint in self.extrema())

    def summary(self):
        """Small readout. Inspect trials and inner cases for denominator and support changes."""
        from collections import Counter

        verdict = dict(
            target=self.target,
            assumptions=self.assumptions,
            status=self.status,
            assignments=len(self.trials),
            states=dict(Counter(t.status for t in self.trials)),
            seed=self.seed,
            references=method_references("linkage-uncertainty", "partial-identification"),
        )
        tag = "" if self.bounds else "seen_"
        for key, found in zip(("lower", "upper"), self.extrema(), strict=True):
            if found:
                i, endpoint = found
                verdict[tag + key] = float(endpoint.value)
                verdict[tag + key + "_trial"] = i
        return verdict


@dataclass(frozen=True)
class AssignmentLaw:
    """Joint mass over feasible, complete option tuples in declared factor order."""

    probabilities: Mapping[tuple, float]
    basis: str
    reliability: str

    def __post_init__(self):
        if not _name(self.basis) or not _name(self.reliability):
            raise ValueError("Describe evidence for the joint law and its reliability assessment")
        if (
            not self.probabilities
            or any(
                not isinstance(k, tuple)
                or isinstance(p, bool)
                or not isfinite(p)
                or not 0 <= p <= 1
                for k, p in self.probabilities.items()
            )
            or not isclose(fsum(self.probabilities.values()), 1, rel_tol=0, abs_tol=1e-12)
        ):
            raise ValueError("Give a normalized joint probability for each complete assignment")

    def average(self, result):
        """Expectation of estimates, not an interval, a ratio of means or a fitted mixture."""
        if result.method != "enumeration" or any(x.kind != "pairing" for x in result.unknowns):
            raise ValueError("Use the full enumeration of pairing choices")
        possible = {c.options: c for c in result.cases if c.state != "excluded"}
        if not possible or possible.keys() != self.probabilities.keys():
            raise ValueError("Provide the joint law on exactly the feasible assignments")
        missing = fsum(self.probabilities[k] for k, c in possible.items() if c.value is None)
        return {
            "expectation": None
            if missing
            else fsum(
                self.probabilities[k] * c.value for k, c in possible.items() if c.value is not None
            ),
            "undefined_probability": missing,
            "basis": self.basis,
            "reliability": self.reliability,
            "references": method_references("linkage-uncertainty"),
        }

    def mixture(self, result: ConditionalRanges, *, conditional):
        """Push two explicitly supplied discrete laws through complete enumerations.

        Return the dispersion across possible states of the inputs, not uncertainty
        from having sampled observations. A positive unsupported mass is never
        silently redistributed to favourable assignments.
        """
        if result.seed is not None:
            raise ValueError("Use the full enumeration of pairing choices")
        possible = {
            tuple(t.selection.values()): t
            for t in result.trials
            if t.status not in {"excluded", "infeasible"}
        }
        if not possible or possible.keys() != self.probabilities.keys():
            raise ValueError("Provide the joint law on exactly the feasible assignments")
        active = {
            k for k, t in possible.items() if self.probabilities[k] > 0 and t.result is not None
        }
        if conditional.keys() != active:
            raise ValueError("Supply a conditional law for each active enumeration")
        states = []
        for k, trial in possible.items():
            p = self.probabilities[k]
            if not p:
                continue
            block = dict(assignment=trial.selection, probability=p)
            if trial.result is None:
                states.append(dict(**block, undefined_probability=1.0, reason=trial.reason))
                continue
            law = conditional[k]
            if not isinstance(law, AssignmentLaw) or trial.result.method != "enumeration":
                raise ValueError("Each conditional law requires a full finite enumeration")
            outcomes = {c.options: c.value for c in trial.result.cases if c.state != "excluded"}
            if not outcomes or outcomes.keys() != law.probabilities.keys():
                raise ValueError("Specify exactly the feasible states under this pairing")
            masses = [(law.probabilities[v], x) for v, x in outcomes.items()]
            missing = fsum(q for q, value in masses if value is None)
            detail = dict(
                **block, undefined_probability=missing, basis=law.basis, reliability=law.reliability
            )
            if not missing:
                numeric = [(q, v) for q, v in masses if q]
                mean = fsum(q * v for q, v in numeric)
                detail.update(
                    expectation=mean,
                    variance=fsum(q * (v - mean) ** 2 for q, v in numeric),
                )
            states.append(detail)
        missing = fsum(x["probability"] * x["undefined_probability"] for x in states)
        overall = within = between = total = None
        if not any(x["undefined_probability"] for x in states):
            overall = fsum(x["probability"] * x["expectation"] for x in states)
            within = fsum(x["probability"] * x["variance"] for x in states)
            between = fsum(x["probability"] * (x["expectation"] - overall) ** 2 for x in states)
            total = within + between
        return dict(
            target=result.target,
            basis=self.basis,
            reliability=self.reliability,
            expectation=overall,
            undefined_probability=missing,
            assignments=states,
            within_variance=within,
            between_variance=between,
            input_variance=total,
            references=method_references("linkage-uncertainty", "partial-identification"),
        )
