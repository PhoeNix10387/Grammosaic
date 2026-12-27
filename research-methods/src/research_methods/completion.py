"""One target per eligible observation, sampled before expansion to analysis members."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import Any

from .holdouts import Holdout
from .imputation import donor_sets
from .measurement_values import Scalar, _category, _finite, _value
from .method_references import method_references
from .sampling import frame_records

_INELIGIBLE = {"inapplicable", "unresolved", "excluded", "conflict", "unpaired"}


@dataclass(frozen=True)
class Draw:
    """Only changes to the original data. Failed repetitions keep their place."""

    values: dict[str, Scalar] = field(default_factory=dict)
    donors: dict[str, str] = field(default_factory=dict)
    error: str | None = None


@dataclass(frozen=True)
class Scenario:
    population: Population
    method: str
    details: dict
    repetitions: tuple[Draw, ...] = ()
    unsupported: dict[str, str] = field(default_factory=dict)
    chances: dict[str, float] = field(default_factory=dict)
    cells: dict[str, int] = field(default_factory=dict)
    references: tuple[str, ...] = ()

    @property
    def completed_keys(self):
        if self.method in ("observed", "weighted"):
            return ()
        return tuple(k for k in self.population.missing if k not in self.unsupported)

    @property
    def method_references(self):
        return method_references(*self.references)

    def original_values(self, repetition=0):
        """View one set, keeping units without support explicitly missing."""
        draw = self.repetitions[repetition] if self.repetitions else None
        if draw and draw.error:
            raise ValueError(draw.error)
        return {
            k: v if v is not None or draw is None else draw.values.get(k)
            for k, v in self.population.values.items()
        }


def typed_identity(value):
    """Compare nested original inputs without equating boolean and numeric codes."""
    if isinstance(value, Mapping):
        return {_category(k): typed_identity(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return tuple(map(typed_identity, value))
    return _category(value)


@dataclass(frozen=True, eq=False)
class Population:
    """The declared observation frame. Row positions include ineligible records."""

    rows: tuple[dict, ...]
    positions: dict[str, int]
    values: dict[str, Scalar | None]
    exclusions: dict[str, str]
    kind: str
    levels: tuple[Scalar, ...]
    target: str
    key: str

    def __eq__(self, other):
        if not isinstance(other, Population):
            return NotImplemented
        if self is other:
            return True
        return typed_identity(vars(self)) == typed_identity(vars(other))

    @classmethod
    def from_rows(cls, rows, *, kind, levels=(), target="target", key="unit_id", status="status"):
        """With no status column all rows are declared eligible, including null targets."""
        if kind not in ("binary", "categorical", "ordinal", "numeric"):
            raise ValueError("Use binary, categorical, ordinal or numeric")
        levels = tuple(_value(v, "categorical", "level") for v in levels)
        if (
            (kind == "numeric" and levels)
            or (kind == "binary" and len(levels) != 2)
            or (kind != "numeric" and len(levels) < 2)
            or len({_category(v) for v in levels}) != len(levels)
            or None in levels
        ):
            raise ValueError("Declare distinct original levels for a discrete target")
        if hasattr(rows, "itertuples"):
            rows = frame_records(rows)
        data = tuple(dict(row) for row in rows)
        has_status = status is not None and any(status in r for r in data)
        positions, values, exclusions = {}, {}, {}
        for i, row in enumerate(data):
            k = row.get(key)
            if not isinstance(k, str) or not k.strip() or k in positions:
                raise ValueError("Supply a unique original observation key before expansion")
            positions[k] = i
            state = row.get(status) if has_status else None
            if state in _INELIGIBLE:
                exclusions[k] = state
                continue
            if target not in row:
                raise ValueError(f"Missing column {target!r} on {k!r}")
            v = _value(row[target], kind, target)
            if has_status and state != ("missing" if v is None else "observed"):
                raise ValueError(f"Resolve status and target for {k!r}")
            if v is not None and levels and _category(v) not in set(map(_category, levels)):
                raise ValueError(f"Unknown original target code on {k!r}")
            values[k] = v
        return cls(data, positions, values, exclusions, kind, levels, target, key)

    @property
    def missing(self):
        return tuple(k for k, v in self.values.items() if v is None)

    @property
    def observed(self):
        return tuple(k for k, v in self.values.items() if v is not None)

    def row(self, key):
        return self.rows[self.positions[key]]

    def event_partition(self, event, inapplicable=()):
        """Typed membership for one event, a comparison set and optional inapplicable codes."""
        if self.kind == "numeric" or isinstance(event, str) or isinstance(inapplicable, str):
            raise ValueError("Declare sequences of event and excluded codes for a discrete outcome")
        events, excluded = [set(map(_category, x)) for x in (event, inapplicable)]
        domain = set(map(_category, self.levels))
        if (
            not events
            or not events | excluded <= domain
            or events & excluded
            or not domain - events - excluded
        ):
            raise ValueError(
                "Use distinct declared event, other applicable, and inapplicable codes"
            )
        return events, excluded

    def event_bounds(
        self, *, event, inapplicable=(), missing_applicability, members=None, target, assumptions
    ):
        """Attainable event proportion in one fixed group. No missing value is inserted.

        Choose which observed codes cannot enter this question. For unrecorded
        values, specify "known", "unknown", or the keys of unresolved eligibility.
        """
        from .identification import Unknown, ratio_bounds

        events, excluded = self.event_partition(event, inapplicable)
        population = list(self.positions if members is None else members)
        if len(set(population)) != len(population) or not set(population) <= self.positions.keys():
            raise ValueError("Identify each original group member once")
        present = set(population)
        gaps = present.intersection(self.missing)
        if isinstance(missing_applicability, str):
            if missing_applicability not in ("known", "unknown"):
                raise ValueError("Specify known or unknown applicability of missing records")
            unresolved = gaps if missing_applicability == "unknown" else set()
        else:
            unresolved = set(missing_applicability)
            if not unresolved <= gaps:
                raise ValueError("Applicability may be uncertain only for gaps in this group")
        roles = {k: [] for k in ("event", "other", "inapplicable", "eligibility", "missing")}
        facts = []
        for key, i in self.positions.items():
            if key not in present:
                continue
            if key in self.exclusions:
                role = self.exclusions[key]
            elif key in gaps:
                role = "eligibility" if key in unresolved else "missing"
                facts.append(
                    Unknown(key, role, (0, 1, None) if role == "eligibility" else (0, 1), [i])
                )
            else:
                code = _category(self.values[key])
                role = (
                    "event" if code in events else "inapplicable" if code in excluded else "other"
                )
            roles.setdefault(role, []).append(i)
        n = len(roles["event"])
        result = ratio_bounds(
            facts,
            lambda k, v: (0, 0) if v is None else (v, 1),
            offset=(n, n + len(roles["other"])),
            target=target,
            assumptions=assumptions,
        )
        result.frame_roles["rate"] = {k: tuple(v) for k, v in roles.items()}
        return result

    def complete_case(self):
        return Scenario(self, "observed", {})

    def weighted(
        self, *, chances: Mapping[str, float] | None = None, by: Sequence[str] | None = None
    ):
        """Observation probabilities known externally or estimated in declared strata."""
        if (chances is None) == (by is None):
            raise ValueError("Supply either observation chances or stratum names")
        cells = {}
        if by is not None:
            if isinstance(by, str) or self.target in by:
                raise ValueError("Name observed, pre-outcome fields in by")
            labels = {}
            for k in self.values:
                group = tuple(_value(self.row(k).get(f), "categorical", f) for f in by)
                if None in group:
                    raise ValueError("Resolve missing inclusion strata before weighting")
                label = tuple(map(_category, group))
                cells[k] = labels.setdefault(label, len(labels))
            n = Counter(cells.values())
            m = Counter(cells[k] for k in self.observed)
            chances = {k: m[c] / n[c] for k, c in cells.items()}
        p, unsupported = {}, {}
        for k, v in self.values.items():
            probability = _finite(chances[k], "chance") if k in chances else None
            if probability is None or probability == 0:
                if v is not None and probability == 0:
                    raise ValueError("A recorded observation cannot have zero chance")
                unsupported[k] = "unknown_chance" if probability is None else "zero_chance"
            elif not 0 < probability <= 1 or not isfinite(1 / probability):
                raise ValueError("Observation chances must be invertible and at most one")
            else:
                p[k] = probability
        return Scenario(
            self,
            "weighted",
            {"estimated_by": None if by is None else list(by)},
            chances=p,
            cells=cells,
            unsupported=unsupported,
            references=("observation-weighting",),
        )

    def check_predictors(self, predictors):
        if self.target in predictors or self.key in predictors:
            raise ValueError("Do not predict the target from itself or its observation key")
        for key in predictors:
            if any(key not in self.row(k) for k in self.values):
                raise ValueError(
                    f"Missing auxiliary column {key!r}. Use null for unavailable values"
                )

    def donors(self, predictors, *, event=None, **options):
        """Retain donor draws independently of the downstream estimand."""
        self.check_predictors(predictors)
        if self.levels and event is None:
            event = self.levels[-1]
        if event is not None and _category(event) not in set(map(_category, self.levels)):
            raise ValueError("Use an original level for the sensitivity event")
        split_keys = set()
        if options.get("selection_design") is not None:
            inner = Holdout.model_validate(options["selection_design"])
            split_keys.update(inner.blocks + inner.within + inner.purge_links)
            if split_keys & {self.target, "target", "predictors"}:
                raise ValueError("Use grouping fields independent of the target")
            split_keys -= {"unit_id", "area", "family"}
        inputs = [
            dict(
                **{name: self.row(k)[name] for name in split_keys},
                unit_id=k,
                target=v,
                family=self.row(k).get("family"),
                area=self.row(k).get("area"),
                predictors={f: self.row(k)[f] for f in predictors},
            )
            for k, v in self.values.items()
        ]
        result = donor_sets(
            inputs, target_kind=self.kind, predictor_kinds=predictors, event=event, **options
        )
        support = result["support"]
        mixed = support["missing_with_both_event_states_unit_ids"]
        details = dict(
            predictors=predictors,
            selection=result["selection"],
            requested=options.get("imputations", 30),
            selection_mode=options.get("selection", "prespecified"),
            required_predictors=list(options.get("required_predictors", ())),
            selection_design=inner.model_dump()
            if options.get("selection_design") is not None
            else None,
            seed=options.get("seed", 0),
            donor_group=result["donor_group"],
            assumptions=result["assumptions"],
            event=event,
            mixed_event_units=mixed,
            omitted_support=support["without_support_on_omitted_predictors"],
        )
        unsupported = {r["unit_id"]: r["reason"] for r in support["unsupported_missing"]}
        scenarios = []
        for scenario in result["scenarios"] or [{}]:
            draws = tuple(
                Draw(
                    {r["unit_id"]: r["value"] for r in d["draws"]},
                    {r["unit_id"]: r["donor_unit_id"] for r in d["draws"]},
                )
                for d in scenario.get("datasets", [])
            )
            shift, tilt = (
                scenario.get("sensitivity_shift", 0),
                scenario.get("sensitivity_log_odds", 0),
            )
            changed = len(mixed) if tilt else len(self.missing) - len(unsupported) if shift else 0
            scenarios.append(
                Scenario(
                    self,
                    "donor",
                    dict(details, shift=shift, log_odds=tilt, adjustable=changed),
                    draws,
                    unsupported,
                    references=(
                        "hot-deck",
                        "bayesian-bootstrap",
                        *(["blocked-validation"] if options.get("selection_design") else []),
                        *(["imputation-shift"] if shift else []),
                        *(["delta-adjustment"] if tilt else []),
                        *(
                            ["nested-selection"]
                            if details["selection"]["procedure"] == "training_ranked"
                            else []
                        ),
                    ),
                )
            )
        return _paired_sensitivity(scenarios)

    def conditional(self, predictors, **options):
        """Fit one conditional outcome distribution and return paired scenarios."""
        from .conditional import conditional_draws

        return conditional_draws(self, predictors, **options)

    def completions(self, draws, *, details: Mapping[str, Any], unsupported=None, references=()):
        """Import externally generated draws or explicit failures. Never change observed values."""
        unsupported = dict(unsupported or {})
        if not unsupported.keys() <= set(self.missing):
            raise ValueError("Only missing observations can lack support for completion")
        expected = set(self.missing).difference(unsupported)
        repetitions = []
        for draw in draws:
            if isinstance(draw, Draw) and draw.error:
                if draw.values or draw.donors:
                    raise ValueError("A failed repetition must not contribute values")
                repetitions.append(draw)
                continue
            if set(draw) != expected:
                raise ValueError("Supply exactly the supported missing keys in each repetition")
            values = {k: _value(v, self.kind, "draw") for k, v in draw.items()}
            if any(
                v is None or (self.levels and _category(v) not in set(map(_category, self.levels)))
                for v in values.values()
            ):
                raise ValueError("Each imputed value must respect the target domain")
            repetitions.append(Draw(values))
        if expected and len(repetitions) < 2:
            raise ValueError("Multiple imputation requires repeated completions")
        return Scenario(
            self,
            "external",
            dict(details),
            tuple(repetitions),
            unsupported,
            references=tuple(references),
        )


def _paired_sensitivity(scenarios):
    """Describe actual changes under the paired random numbers used by both generators."""
    if len(scenarios) != 2:
        return scenarios
    reference, alternative = scenarios
    by_unit = Counter()
    repetitions = failed = 0
    for a, b in zip(reference.repetitions, alternative.repetitions, strict=True):
        if a.error or b.error:
            failed += 1
            continue
        changed = [k for k, v in a.values.items() if _category(v) != _category(b.values[k])]
        repetitions += int(bool(changed))
        by_unit.update(changed)
    counts = dict(by_unit=dict(by_unit), repetitions=repetitions, failed_pairs=failed)
    return [
        reference,
        replace(alternative, details={**alternative.details, "changed_draws": counts}),
    ]
