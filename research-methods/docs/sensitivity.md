# Sample sensitivity and repeated designs

## Competing and linked assignments

A language with several candidate societies can have one uncertain link, several concurrent exposures or several documented varieties. A choice among assignments addresses the first case. For the other two, distinguish [joint exposure from repeated measurements](regression.md#original-observations-and-counting-rules) before deciding how to [allocate contributions](#allocating-contributions-and-estimating-a-contrast).

`research_methods.linkage.Linkage(baseline, choices, forbidden=...)` maps each original record to one endpoint or `None` for a withheld link. Each option changes a set of links together. Unedited records keep their baseline assignments. Put all changes affecting the same record under a single choice. Supply incompatible combinations of options and their reasons in `forbidden`.

```python
from research_methods.linkage import Linkage

plan = Linkage(
    {"a": "L", "b": "M", "c": "N"},
    {"source": {"keep": {}, "swap": {"a": "M", "b": "L"}},
     "time": {"include": {}, "set_aside": {"c": None}}},
    forbidden=[({"source": "swap", "time": "include"}, "incompatible time periods")],
)
result = plan.compare(lambda links: sum(v is not None for v in links.values()),
                      target="linked records", assumptions="indicated dates")
```

The callback receives one complete assignment at a time. Rebuild the allocation, contrast and estimate on those members. Return a reason string when a feasible assignment leaves the target undefined. Use `reject(links)` for an inadmissible assignment. `result.bounds` requires complete enumeration and a defined estimate on every feasible case. With `draws` and `seed` the result describes the explored values only.

Given a justified joint law, `AssignmentLaw(probabilities, basis, reliability).average(result)` averages the same target over the full enumeration. Index probabilities by option tuples in choice order, including zero masses for feasible assignments. The result records the mass of undefined estimates. Any positive mass there leaves the expectation unavailable. For the rationale for propagating uncertain links, see [Sadinle (2018)](https://doi.org/10.1214/18-AOAS1178). Matching distances and search frequencies alone supply no assignment probabilities.

### Linkage with incomplete outcomes

`plan.propagate(resolve, target=..., assumptions=...)` fixes each assignment before calling `resolve(links)`. Return an [identification result](#identification-with-unfinished-observations) for the same scalar target or a reason why it lacks support. The active gaps and assumptions can change with the assignment. Give a shared original one value before expanding its contributions and check the resulting total weight. If a required area loses a contrast arm, averaging over the remaining areas would change the target.

Inspect the outer `trials` and, for enumerations, the inner `result.cases`. Partial exploration at either level yields only the extrema seen. With full finite enumerations at both levels, `outer_law.mixture(result, conditional=...)` combines a joint assignment law with an `AssignmentLaw` for each positive-mass assignment having an inner result. Index the conditional laws by outer option tuples. Each law covers all feasible inner tuples, including zero probabilities. A single empty assignment uses `{(): 1}`.

`within_variance` averages the conditional variances, `between_variance` measures dispersion of conditional means and `input_variance` sums them. These concern the specified input laws alone. Sampling, posterior and multiple-imputation uncertainty require separate analyses. Positive `undefined_probability` leaves the marginal mean and variances unavailable.

## Observed support and concentration

`research_methods.contrast_support.observed_sides(arms, observations, contrast=(reference, comparison), minimum=1, require_disjoint=True)` counts distinct known original observations on each side and their overlap. For sets A and B, the maximum number of disjoint pairs is `min(|A|, |B|, floor(|A ∪ B| / 2))` when there are no further pairing constraints. The default requires at least `minimum` such pairs. With `require_disjoint=False` each side must reach the minimum separately and may reuse the other side's observations. The returned `positions` identify rows that could participate in at least one feasible selection. Many positions can identify the same observation.

`concentration(groups, weights=...)` reports the largest group's share and the share of unclassified records, retaining the latter in the denominator. `work_overlap(works, observations)` accepts one collection of works per record and an original observation identity. It reports distinct observations and row positions by work. A work can supply multiple observations and an observation can cite multiple works. Citation counts alone cannot establish the sample size.

## Allocating contributions and estimating a contrast

Give each original record a stable `unit_key`, either a nonempty string or a tuple of nonempty strings. A pair of endpoint keys identifies a particular pairing. A society key alone can track a society through a change of pairing. Preserve source-row identifiers and any other columns needed to check the records. Use `language_id` for the original language, `value` for the outcome and `group` for the contrast code.

```python
from research_methods.contributions import allocate_contributions
from research_methods.sensitivity import estimate_contrast

rows = [
    dict(unit_key=(language, society), language_id=language, group=g, value=y)
    for language, society, g, y in [
        ("L", "s1", "A", 1), ("L", "s2", "B", 1), ("L", "s3", "C", 1),
        ("M", "s4", "A", 0), ("N", "s5", "B", 0),
    ]
]
target = dict(statistic="proportion", category=1, contrast=("B", "A"), observation="language_id")
pairs = allocate_contributions(rows, unit="unit_key")
languages = allocate_contributions(rows, unit="language_id")
by_group = allocate_contributions(rows, unit="language_id", within=("group",))
full = estimate_contrast(languages, **target)

keep = [0, 3, 4]
retained = estimate_contrast(languages, positions=keep, **target)
new = allocate_contributions(rows, unit="language_id", positions=keep)
reallocated = estimate_contrast(new, **target)
```

The comparison is A minus B. Each pair has weight one in `pairs`. In `languages`, L contributes one third to each of A, B and C. C affects allocation despite being outside the contrast. In `by_group`, L contributes one full share within each of its three groups. The two groups share a language. A descriptive point estimate carries no assumption of independence.

For the retained records, L still contributes one third to A. Its event share in A is therefore `(1/3)/(1 + 1/3) = 1/4`. Allocating again on the same three retained records gives L one full share, making the event share in A `1/2`. B has an observed share of zero in both cases. If a side has no positive observed weight its estimate and the contrast are unavailable.

`allocate_contributions` assigns one total share per distinct unit inside each combination of the named `within` columns. It replaces any earlier `weight` and preserves the remaining record fields. Name the unit and partitions using fields other than this reserved output column. Explicitly select the eligible frame before allocation if missing outcomes should receive no share. The allocation columns must identify each selected row's unit and partition. To keep weights after a restriction, pass the original allocation and the retained positions to the estimator.

Positions are distinct zero-based integers in the original frame. An empty selection stays empty. The allocation's `rows` and `members` are parallel sequences in frame order. Save them together. The estimator returns `selected_rows` before checking the contrast, actual `rows`, and `excluded_rows` by reason. Each side retains the contributing positions, event positions for a proportion, `weighted_numerator` and `weight_denominator`. Use these unrounded values for subsequent calculations. The observation column identifies repeated original units. The disjoint-pair check in `observations` describes available support and leaves the unstratified estimate unchanged.

The whole-unit weight follows inverse cluster size as in [Williamson, Datta & Satten (2003)](https://doi.org/10.1111/1541-0420.00005). The within-group weight uses the inverse count at a particular level in a cluster, as in [Huang & Leroux (2011), equation 3](https://doi.org/10.1111/j.1541-0420.2010.01542.x). This implementation applies those weights to observed rows for descriptive summaries. It fits no model, estimates no unobserved unit–group combinations and assigns no probabilities to competing links.

### Equal shares for groups on the same records

Keep one stable `unit_key` per description, even when two descriptions point to one catalogue entry. To compare classifications, first restrict to one explicit set of eligible records and repeat the allocation for each grouping field. Keep unassigned records visible in the coverage accounting. If a grouping requires changing eligibility, report that change separately.

```python
from research_methods import WeightedContingency
from research_methods.contributions import allocate_contributions

rows = [
    dict(unit_key=k, group=g, value=v)
    for k, g, v in [("a", "A", 1), ("b", "A", 0), ("c", "B", 0)]
]
members = allocate_contributions(rows, unit="group")["members"]
table = WeightedContingency((m["group"], m["value"], m["weight"]) for m in members)
mean_share = table.column_totals.get(1, 0) / table.total
rates = [table.cell(g, 1)["row_proportion"] for g in table.row_totals]
majorities = sum(r > 0.5 for r in rates)
```

A contributes one half, B zero. The equal-group mean is 1/4. Neither group has a strict majority. Use all represented groups as the majority denominator and record ties explicitly. A plurality among several codes asks a separate question. For exact ties with equal weights inside each group, compare integer counts. `table.indices(row="B")` recovers the denominator even when `table.indices(row="B", column=1)` is empty. If no eligible groups remain, the mean is undefined. Equal total weight per group makes no claim of independence.

## A fixed statistic on aligned records

`research_methods.sensitivity.compare_sensitivity` compares a baseline with named alternatives using one fixed target. It estimates a weighted mean or the weighted proportion of a fixed category code. An optional two-group contrast subtracts the reference group's estimate from the comparison group's estimate. Every scenario uses the same statistic, category code, and group codes. Scenario estimates and differences are descriptive and conditional on the supplied observations, assignments, and weights.

Supply the original scalar type for both event and group codes. For observed integers `[0, 1]`, specify `category=1`. A selection that matches only the display text of a different type across all supplied scenarios raises an error. If the selected typed event occurs in one scenario and is absent in another, the latter can still have a zero proportion. For example, when comparing `[0, 1]` with `["0", "1"]`, the string event `"1"` has proportions 0 and 0.5 with equal weights. The change in coding is recorded for both shared units. Inspect the measurement definitions before interpreting that difference. Group and stratum membership also preserve the [original code types](measurements.md).

When the coding scheme explicitly defines `""` as an observed outcome such as zero marking, pass `empty_string_is_category=True` to `compare_sensitivity` or `group_contrasts` with `statistic="proportion"`. For equal weights and values `["Y", "", None]`, either `category="Y"` or `category=""` then gives one event in two observations. Pass `None` for missing outcomes in each scenario before comparing editions. The default rejects an empty string as an event or observed outcome. Whitespace-only strings remain invalid outcomes. Unit, language, assignment and group identifiers retain their ordinary validity requirements.

Supply observed values and nonnegative finite weights for explicit unit identities. The unit key must survive changes to pairings, values, and weights. For a single usable row per language, the language may be the unit key. If a language appears in several units, supply distinct stable unit keys and use the same language identifier to cluster them. Supply an assignment key when a change in the underlying pair should be visible even if the paired target value stays the same. The reported assignment changes require known assignment keys on both sides. A missing value or zero weight cannot contribute to an estimate. Unknown or unselected groups cannot contribute to a group contrast. A fixed category that occurs zero times still has an estimated proportion of zero when the group has positive observed weight.

For each alternative, the support lists show shared units, units unique to either scenario, and changed assignments, values, groups, and weights on shared units. The engine retains every supplied unit in those lists, including units that contribute no weight. The change in the estimate follows these steps.

1. Start with the estimate for the full baseline.
2. Restrict the baseline to shared unit keys.
3. On shared units replace values and group labels, then weights. Also evaluate the reverse order.
4. Add units unique to the alternative under its own values, groups and weights.

Write `E(v,w)` for the shared-record estimate including group labels in v. The two bridges are `E(new,old)` and `E(old,new)`. Each available path telescopes from the full baseline to the full alternative. The change attributed to replacing values and groups under new weights minus that change under old weights is `interaction_delta`. A reassignment can change the code, group and weight together. Neither order identifies its causal effect.

Each order has its own step estimates and support status. The net membership contribution combines removal and addition. Shared identities can still lack support for a group. A missing bridge can leave one path available. Disjoint samples may have estimable endpoints with no common-member decomposition.

Each group estimate reports the count of observed values, the subset with positive weights, and the sum of their weights. For proportions, it also reports the unweighted count of observed values matching the fixed code and the sum of those event weights. Zero-weight values count toward the unweighted totals. For means, the weighted numerator is the sum of the products of each value and its weight. Weighted totals are null if floating-point arithmetic cannot represent them as finite numbers. The scale-normalized estimate can still be available.

### Paired language bootstrap

Pass the weighted records, such as `languages["members"]` above, to `compare_sensitivity`. Supply `target_key`, the statistic, event code if applicable, and contrast. With `bootstrap_replicates=499, seed=0, keep_draws=True`, each entry of `result["alternatives"]` includes a `bootstrap` trace when drawing is possible. For each comparison the procedure samples with replacement from the union of languages contributing to the random arms. All random contributions of a selected language receive the same multiplicity in both scenarios. The contrast is comparison minus reference. The reported change is alternative minus baseline.

- Each random arm at an endpoint needs at least two contributing languages. The change needs that support at both endpoints. Inspect `bootstrap["support"]` for arm counts, shared languages and weight concentration. `clusters` counts the union and `endpoint_clusters` counts each endpoint as a whole. Neither replaces the arm counts.
- Supply `outcome_observation` to identify repeated copies of an original response. An original spanning random language clusters, an active unit switching clusters across scenarios, or a missing active cluster identifier blocks the paired bootstrap. The point estimates remain readable. Without observation IDs, cross-cluster copies may go undetected.
- `fixed_reference=True` requires an explicit contrast. It conditions on the observed first arm in each scenario, resampling only the comparison arm. This answers a conditional question. Give a substantive reason to treat a benchmark as fixed. An arm with one sampled language cannot establish its own sampling variance.

For each endpoint, read `bootstrap["support"][endpoint]["weight_scope"]` before interpreting the arm totals. It partitions the supplied rows by contribution, other or missing group, missing outcome and zero weight, in that order. A fixed arm counts towards the estimate. The `shared_languages` count for each exclusion reason measures overlap with contributing languages. The same language may occur under several reasons. Each arm's `weight_denominator` is its positive contributing mass.

Allocation precedes contrast selection. If a language has three societies and only one is in the comparison, allocating one unit across all three retains one third for that society. Allocating after restricting to the comparison would give it one unit. The estimator preserves the supplied weights. Only the caller can identify which earlier allocation produced them or which records were removed before the call. Cite that allocation separately from the [bootstrap](https://doi.org/10.1017/CBO9780511802843) recorded with the sampling series.

Read `bootstrap["baseline"]`, `["alternative"]` and `["delta"]` individually. Each reports its `successful_replicates`, `observed_range`, `interval` and `interpretation`. The change uses only jointly estimable repetitions. For example, in the [singleton test](../tests/test_resampling_scope.py), 12 rows in one arm refer to one language and the other arm contains 18 languages. The contrast is computable in 323 of 499 repetitions. The missing 176 repetitions omitted the only language on one side. The empirical range is available, but no ordinary sampling interval is supported.

The shared `research_methods.sampling.resampling_interval(estimates, independent_counts=...)` accepts one count per random arm and `None` for failed repetitions. Percentile limits require arm support, at least two usable repetitions and distinct limits. A difference of identical scenarios has interpretation `identity` when evaluated. Use `identical=True` in the standalone function only for an exact identity. Equal empirical percentiles alone give `collapsed_percentiles`. A separate model interval needs its own assumptions, estimator and diagnostics.

When sampling runs and `keep_draws=True`, `bootstrap["trace"]["frame"]` holds aligned random contributions. `trace["series"]` contains the baseline, alternative and change series, including failed draws. A conditional benchmark has its own `trace["fixed"]` records. Keep these with the original scenario tables. The empirical distribution conditions on the supplied assignments and weights and on estimability. It does not cover uncertainty in learned weights or links, or residual [dependence across languages](dependence.md).

## Comparing explicit analysis choices

`research_methods.robustness.Estimand(population, unit, quantity, denominator, event=None, comparison=None, reference=None)` describes what the estimate means. Give both groups for a comparison-minus-reference contrast. A `Scenario(target, settings, estimate, reason=None)` represents a performed calculation or an unavailable estimate and its reason. Settings map decision axes to named conditions.

```python
from research_methods.robustness import Estimand, Scenario, compare_paths

target = Estimand("eligible records", "language", "frequency", "eligible languages", event="present")
cases = {
    name: Scenario(target, {"pairing": pairing, "method": method}, estimate, failure)
    for name, pairing, method, estimate, failure in evaluations
}
comparison = compare_paths(cases, baseline="reference", paths=[
    ["reference", "pairing only", "both"],
    ["reference", "method only", "both"],
])
```

`cases` retains every input. `comparisons` gives changes relative to the baseline and distinguishes changed targets, missing estimates, joint changes and incomplete settings. `paths` contains actual adjacent contrasts. Across paths to the same endpoint with each changed axis switched once, `order_comparisons` gives the second attribution minus the first for each axis. No unperformed combinations are inferred. Matching labels require substantive justification. Give a changed denominator rule or population its own estimand.

## Support within groups

`group_contrasts(rows, strata=..., contrast=(reference, comparison), statistic="mean", category=None, minimum=1, weighting="size", observation=None, require_disjoint=True, positions=None)` in `research_methods.robustness` accepts weighted records or the full output of `allocate_contributions`. With the latter, all positions refer to the original frame. Strata are intersections of the specified columns. Restricting `positions` keeps the previous row weights.

By default support counts distinct `unit_key` records. Supply `observation="language_id"` to count original languages even when several rows reuse the same language. Each side needs at least `minimum` distinct known observations. With `require_disjoint=True` it must also be possible to select that many per side simultaneously without reusing an observation. At `minimum=1`, one language on each side suffices if they differ. With `require_disjoint=False`, one shared language alone can establish both sides. Choose which criterion answers the question. This checks eligibility of the stratum. All contributing rows in an eligible stratum retain their supplied weights, including rows whose observations are shared.

Each stratum reports `all_rows`, contributing `rows`, per-side member positions, `observations` and `exclusion_reason`. The support check reports the counts on each side, distinct total, overlap and maximum number of disjoint pairs. Its `positions` describe possible witnesses to support. A stratum can have a descriptive contrast and still be ineligible for the summary. The top-level `excluded_rows` identifies rows omitted at each stage. When a fixed positive-mass stratum lacks support, `estimate` is unavailable. `missing_strata` identifies these strata and `supported_estimate` reports the result on the supported subset.

Read the unstratified contrast (`all`), pooling retained rows (`pooled`) and averaging the supported within-group contrasts (`estimate`) separately. The latter gives each group mass equal to its contributing row count under `size`, one under `equal`, or a supplied nonnegative mass keyed by stratum tuple. Only groups with positive mass enter the pooled and standardized results. `unknown_rows` and the original positions in every group preserve exclusions and side-specific support. A row count measures languages only with one row per language.

Using the same mass for each side of a stratum gives the difference of two directly standardized averages. See [Anderson & Rosenberg (1998), p. 3](https://wonder.cdc.gov/controller/pdf/nvsr47_03.pdf#page=3) for direct standardization. The analyst chooses the strata, target masses and support criterion.

`group_deletions(result, sizes=(1, 2))` enumerates every single and paired omission from positive-mass groups, renormalizing remaining masses. The default checks single omissions. An unsupported fixed target first requires declaring a different target on supported strata. Attempts give omitted strata and zero-based rows, estimate, change and failure reason. An optional `recalculate(remaining_positions)` can refit on retained support. Specify the search range before inspecting influential omissions. A count of reversals describes the search and carries no probability interpretation.

## Comparing observed compositions

To check whether the choice of common stratum shares changes a contrast, pass the result of [group_contrasts](#support-within-groups) to `compare_compositions`.

```python
from research_methods.robustness import compare_compositions, group_contrasts

analysis = group_contrasts(rows, strata=["family"], contrast=("x", "y"),
                           statistic="proportion", category=1, observation="language_id")
comparison = compare_compositions(analysis)
```

Read `analysis["all"]["estimate"]` alongside `comparison["pooled"]`. The latter keeps the original row weights on just the groups with support and positive target mass. Inspect the excluded groups, rows and reasons in `analysis`. With no such support all common estimates are null. A missing stratum with positive fixed target mass requires an explicit change of target before proceeding.

Each entry in `comparison["estimates"]` averages the same within-stratum differences (y minus x). The observed shares use each side's positive contributing weight in the stratum divided by that side's total weight on retained strata. The original target masses determine eligibility only.

| Common weights for both sides | Share given to each stratum |
| --- | --- |
| `reference` or `comparison` | Its observed share on side x or side y, respectively |
| `combined` | Its weight across both sides divided by the total across both, assuming comparable weight units |
| `symmetric` | The arithmetic mean of its two observed shares, giving each side half the weight |
| `equal` | One divided by the number of retained strata |

For example, suppose two strata have differences of +0.5 and −0.5. Their respective weights are 2 and 6 on side x, 6 and 3 on side y. Standardizing to x gives −1/4 and to y gives +1/6. The combined estimate is −1/34, the symmetric estimate is −1/24 and equal weights give zero. Inspect the signed `estimate`, `shares` and original `rows` in each entry of `comparison["groups"]` to find opposing differences.

The two entries in `comparison["symmetric"]` add to the pooled difference up to numerical precision. `within` is the symmetric estimate above. For `composition`, multiply each stratum's difference in observed shares (y minus x) by the average of its two side estimates, then sum. Each group retains both terms. This is [Kitagawa's symmetric decomposition (1955)](https://doi.org/10.1080/01621459.1955.10501299) for rates. The same identity holds for weighted means. These are descriptive terms conditional on the supported strata, grouping and weighting choices. They cannot identify historical mechanisms.

If a stratum weight total overflows, rescale all weights by a common factor before calling `group_contrasts`. A pooled difference or composition term beyond the floating-point range is null.

## Stratified random draws

`research_methods.sampling.draw_units` generates the selections. `estimate_draws` computes a statistic on the accepted positions and returns a new `SamplingSeries`, leaving the selection plan intact. `stratified_draws` combines both operations in one call. All records of a sampling unit travel together and must agree on its strata. Use nonempty strings for unit and stratum identifiers, including explicit labels for retained unknown strata.

```python
from statistics import fmean
from research_methods.sampling import draw_units, estimate_draws, frame_records

rows = frame_records(frame)
plan = draw_units(rows, unit="language", strata=["family", "area"],
                  quota=1, repeats=1000, seed=21)
series = estimate_draws(plan, rows, estimate=lambda pos: fmean(rows[i]["event"] for i in pos))
```

This example assumes one numeric event per language. An integer quota applies to every observed stratum. A mapping from tuples to counts must cover all observed groups and can include empty strata or intentional zeros. Without replacement, a shortfall can make a round infeasible (`fail`), include the full group (`census`) or add replacement draws after a census (`supplement`). No positive quota can be filled in an empty group. Under `replacement=True`, selections are independent and uniform within each stratum. A unit in a group of size N allocated k selections has first-order inclusion probability k/N without replacement or 1 − (1 − 1/N)ᵏ with replacement. Census and supplementation include every available unit.

To hold the design fixed after filtering, reuse the original quota mapping, including positive quotas for strata that have lost all candidates. An integer quota alone would omit those strata. For exact replay, keep the generator and seed, the order of the `strata` columns and the original stratum codes and unit identifiers. The sampler visits stratum tuples in sorted order and sorts unit identifiers within each stratum. Relabeling either can change which units a given seed selects.

A named `constraint` with `reject(positions)` and `max_attempts` can reject a proposal with a reason or accept it with `None`. Conditional inclusion probabilities after filtering are generally unknown. An estimator gets zero-based row positions with multiplicity. It returns a finite estimate, a reason or `None`. Failed estimates never trigger a new selection. Inspect `draws` for every attempt, `design` for allocation, generator and seed, `units` for opportunity and realized counts and `summary` for the number proposed, accepted and estimable.

The `positions` argument of [contribution allocation](#allocating-contributions-and-estimating-a-contrast) selects distinct records. For a draw with replacement, retain the multiplicities when computing the statistic. For example, if allocation stays fixed, multiply each selected record's existing weight by its draw count. Turning the draw into a set discards that information.

`frame_records` accepts ordered records or a pandas DataFrame with distinct nonempty string column names. DataFrame nulls become `None`. Positions refer to current row order, so use `iloc` and keep source identifiers in columns. `plan.check_frame(frame)` checks the original columns in order of rows, including code types. New columns are permitted. Passing them to `estimate_draws` binds them to the resulting series. Replacing a source record or reordering the frame requires a fresh calculation. Preserve any external inputs used by a callback separately.

`paired_draws(frame, estimators={"a": fn_a, "b": fn_b}, baseline="a", target=..., **design)` gives each estimator the same accepted positions. Use a common direction and scale. `series` retains each estimator's attempts. Each entry of `comparisons` reports accepted draws, `estimated_together`, paired differences and reasons, and `mean_delta` on joint successes only. If failures concentrate in particular regions or families, this average represents a restricted distribution. Variation across subsets of the recorded frame alone cannot measure coverage bias.

## Method references

Genealogical and geographic coverage motivate deliberately varied language samples. In a repeated-design comparison, document the frame, sampling unit, allocation and replacement rule. Variation across those draws is conditional on these choices. [Miestamo, Bakker & Arppe (2016)](https://doi.org/10.1515/lingty-2016-0006).

For a bootstrap interval, resample the stated independent units and carry linked records together. This implementation pairs draws across scenarios. Its ordered decomposition of membership, values and weights is defined above. [Davison & Hinkley (1997)](https://doi.org/10.1017/CBO9780511802843).

When sampling randomly within strata, report the allocation and the unit selection probabilities. Equal allocation to unequal-size groups changes the population represented by an unweighted estimate. [Statistics Canada, Probability sampling](https://www150.statcan.gc.ca/n1/edu/power-pouvoir/ch13/prob/5214899-eng.htm).

## Checking one source decision at a time

Use `research_methods.identification.one_at_a_time` to ask how a stated estimate would change if one decision were different. Start from the original frame, including records that could enter under an alternative reading. Give one `Unknown` to each decision. Its zero-based `rows` locate affected contributions. For a common conversion rule the options can name whole mappings, applied consistently to all records in scope. Keep the interpretation of any individual record separate from that rule.

Here A supplies two links, each with half its total weight. B contributes a fixed 1 to the left group. The target is the left share minus the right share.

```python
from research_methods.identification import Unknown, one_at_a_time

def contrast(assignment):
    a = assignment["A"]
    if a is None:
        return "No right group after withholding A"
    left = (0.5 * a + 1) / 1.5
    right = (0.5 * a) / 0.5
    return left - right

scan = one_at_a_time(
    [Unknown("A", "conflict", (0, 1, None), rows=(0, 1))],
    contrast, baseline={"A": 0}, target="Left share minus right share",
    assumptions="A has one value across both links. None withholds both.",
)
assert scan["baseline"]["estimate"] == 2 / 3
assert scan["attempts"][0]["estimate"] == 0
assert scan["attempts"][1]["state"] == "undefined"
```

`baseline` must give the original option for every key, matching its type. The evaluator receives a complete assignment for the baseline and each single change. It applies the options, rebuilds membership, weights and denominators, and returns a finite scalar or a reason the estimate is undefined. Save the changing support alongside the result, especially when a comparison loses an entire stratum. With fixed required strata, report an unsupported estimate when one disappears. A comparison over the remaining strata has a different target. Use `reject(assignment)` to return a reason for excluding an inadmissible assignment or `None` to allow it.

The result retains the target, assumptions, baseline assignment and `method_references`. Each entry in `attempts` names the changed key, kind, rows, note, before and after options, estimate, state and reason. `delta` is the new estimate minus baseline, or `None` if either estimate is unavailable. The number of attempts is the sum of the alternative counts. A reversal can motivate a source check. It establishes neither a coding error nor the probability of an alternative. Changes can interact, as emphasized by [Saltelli and Annoni (2010)](https://doi.org/10.1016/j.envsoft.2010.04.012). Use [joint configurations](#identification-with-unfinished-observations) to evaluate specified combinations.

## Identification with unfinished observations

`research_methods.identification` works on a declared frame and an explicit domain. The frame can include objects lacking all measurements. Uncertainty about objects outside it requires a separate coverage assumption. Distinct records of a shared unknown refer to a single key. A criterion imposed after viewing the outcomes is a sensitivity scenario. Record the original criterion as well. These distinctions follow [Manski (2005)](https://doi.org/10.1016/j.ijar.2004.10.006).

```python
from research_methods.identification import Unknown, ratio_bounds

facts = [Unknown(str(i), "missing", (0, 1), rows=[i]) for i in range(60, 100)]
out = ratio_bounds(facts, lambda key, option: (option, 1), offset=(30, 60),
                   target="Proportion with a positive outcome",
                   assumptions="All 100 units eligible, equal weights, no joint restrictions")
assert out.summary()["lower_exact"] == "3/10"
```

- `Unknown(key, kind, options, rows=(), note="")` uses a finite set of distinct scalar alternatives. Reasons are `missing`, `coarsened`, `eligibility`, `pairing`, `conflict` and `frame`. Rows locate original records, starting at zero. A categorical state, including genuine absence, need not be an unknown. `threshold_options(lower, upper, threshold, include_equal=True)` gives admissible sides of a closed measured bin. Excluding equality requires an explicit substantive rationale.
- `configurations(facts, evaluate, target=..., assumptions=..., reject=None, draws=None, seed=None)` calls the optional restriction and the statistic on key-to-option mappings. Return a nonempty reason from the restriction for an inadmissible assignment. Return a reason from the statistic for an admissible assignment on which it is undefined. Reconstruct any assignments, weights, memberships or denominators affected by the scenario here. The full product is enumerated and stored in memory. For exploratory draws specify both a positive count and a seed. These draw uniformly and independently with replacement *before* restrictions. Their frequencies have no substantive probability interpretation.
- `linear_bounds(terms, constant=0, target=..., assumptions=...)` takes pairs of `Interval(key, lower, upper, rows=(), note="", kind="missing")` and a coefficient. Repeated coefficients are summed. Independent closed limits give an attainable extremum in each direction. A missing required limit leaves that direction unresolved. The observed sample range does not justify population limits.
- `ratio_bounds(facts, contribution, offset=(0,0), target=..., assumptions=...)` takes additive numerator and nonnegative denominator contributions from `contribution(key, option)`, summed across all occurrences of the key. Choices must be independent. Combine mutually constrained choices into a single domain or enumerate them. The [Dinkelbach (1967)](https://doi.org/10.1287/mnsc.13.7.492) iteration optimizes the numerator minus a trial ratio times the denominator. Each step optimizes over the finite product with positive denominator. A zero-denominator maximizer requires a positive-mass choice with the least loss in the objective. The optimal residual is exactly zero at termination. Configurations without mass are counted and excluded from the conditional extrema.

`RangeResult.bounds` is present for complete, defined extrema. `minimum` and `maximum` give assignments attaining individual endpoints with any denominator used by the fractional algorithm. The set between two attainable endpoints can contain gaps. A conditional range excludes undefined cases, an explored range only describes the examined assignments. `unresolved(target=..., assumptions=..., needs=[...])` identifies absent conditions. Each case retains its values, state and reason. The summary includes the method, scope, numerical status and rational conversion error where applicable. Large combinatorial counts are represented exactly as products of powers. Float inputs to the two analytical routines are taken at their binary values. Use fractions for exact decimal premises. Enumeration inherits the numerical accuracy of the evaluation function. None of the resulting bounds imply a sampling confidence level.

### A difference of proportions on fixed groups

For a discrete [Population](completion.md#uncertain-applicability), call `p.event_bounds(event=[...], inapplicable=[...], members=..., missing_applicability="unknown", target=..., assumptions=...)` with distinct original member keys. Each eligible original counts once. Observed, applicable codes outside the event remain in the denominator. Existing exclusions stand. Under unknown applicability a gap can add zero to both numerator and denominator. Use `"known"` when applicability is certain or pass the keys of just those gaps whose eligibility is uncertain. Use `ratio_bounds` directly for other weighting rules.

`ratio_difference(reference=r, comparison=c, target=..., assumptions=...)` combines two exact ratio problems whose unknowns can vary independently. The lower endpoint subtracts the reference maximum from the comparison minimum. The upper endpoint reverses the extrema. Both retain the assignments and the numerator and denominator of each arm. A feasible zero denominator makes any remaining range conditional. Shared unknowns, mutually exclusive links and fixed joint totals require a joint calculation. Use the [source-check planner](verification.md) to examine which records could narrow the range.
