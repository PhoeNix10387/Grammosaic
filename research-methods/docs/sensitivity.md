# Sample sensitivity and repeated designs

## A fixed statistic on aligned records

`research_methods.sensitivity.compare_sensitivity` compares a baseline with named alternatives using one fixed target. It estimates a weighted mean or the weighted proportion of a fixed category code. An optional two-group contrast subtracts the reference group's estimate from the comparison group's estimate. Every scenario uses the same statistic, category code, and group codes. Scenario estimates and differences are descriptive and conditional on the supplied observations, assignments, and weights.

Supply observed values and nonnegative finite weights for explicit unit identities. The unit key must survive changes to pairings, values, and weights. For a single usable row per language, the language may be the unit key. If a language appears in several units, supply distinct stable unit keys and use the same language identifier to cluster them. Supply an assignment key when a change in the underlying pair should be visible even if the paired target value stays the same. The reported assignment changes require known assignment keys on both sides. A missing value or zero weight cannot contribute to an estimate. Unknown or unselected groups cannot contribute to a group contrast. A fixed category that occurs zero times still has an estimated proportion of zero when the group has positive observed weight.

For each alternative, the support lists show shared units, units unique to either scenario, and changed assignments, values, groups, and weights on shared units. The engine retains every supplied unit in those lists, including units that contribute no weight. The change in the estimate follows these steps.

1. Start with the estimate for the full baseline.
2. Restrict the baseline to shared unit keys.
3. On shared units replace values and group labels, then weights. Also evaluate the reverse order.
4. Add units unique to the alternative under its own values, groups and weights.

Write `E(v,w)` for the shared-record estimate including group labels in v. The two bridges are `E(new,old)` and `E(old,new)`. Each available path telescopes from the full baseline to the full alternative. The change attributed to replacing values and groups under new weights minus that change under old weights is `interaction_delta`. A reassignment can change the code, group and weight together. Neither order identifies its causal effect.

Each order has its own step estimates and support status. The net membership contribution combines removal and addition. Shared identities can still lack support for a group. A missing bridge can leave one path available. Disjoint samples may have estimable endpoints with no common-member decomposition.

Each group estimate reports the count of observed values, the subset with positive weights, and the sum of their weights. For proportions, it also reports the unweighted count of observed values matching the fixed code and the sum of those event weights. Zero-weight values count toward the unweighted totals. For means, the weighted numerator is the sum of the products of each value and its weight. Weighted totals are null if floating-point arithmetic cannot represent them as finite numbers. The scale-normalized estimate can still be available.

With a positive bootstrap replicate count, draw languages with replacement from the union of contributing languages for each baseline–alternative comparison. A draw gives every record for a language the same multiplicity in both scenarios. The result records the seed, confidence level, requested and successful replicate counts, the number of languages in the union (`clusters`) and the counts within each sample (`endpoint_clusters`).

Each endpoint needs at least two contributing languages and two estimable draws for its percentile interval. The difference needs both samples to meet the language requirement and at least two jointly estimable draws. A successful draw means the statistic could be computed. Even many successful draws cannot establish replication within a sample containing only one language. The language counts apply to each sample as a whole. Inspect support within individual contrast groups separately. If many draws fail, the interval is conditional on the groups represented in the retained draws.

A change in language cluster for a shared unit leaves point estimates available and makes the paired bootstrap unavailable. Missing language identifiers on contributing rows also preclude this bootstrap. Variability covers language-level resampling of the supplied scenarios. Genealogical and geographic dependence, uncertainty about which scenario is appropriate, and uncertainty in learned weights or pairings require other inputs or methods. The engine supplies no test of statistical significance.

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

`group_contrasts(rows, strata=..., contrast=(reference, comparison), statistic="mean", category=None, minimum=1, weighting="size")` in the same module accepts fixed-statistic rows plus stratum columns. Strata are intersections in the given order. Within a group the estimate uses the supplied row weights. The minimum applies separately to contributing units on each side. An observed zero and an absent comparison group give different results.

Read the unstratified contrast (`all`), pooling retained rows (`pooled`) and averaging the supported within-group contrasts (`estimate`) separately. The latter gives each group mass equal to its contributing row count under `size`, one under `equal`, or a supplied nonnegative mass keyed by stratum tuple. Only groups with positive mass enter the pooled and standardized results. `unknown_rows` and the original positions in every group preserve exclusions and side-specific support. A row count measures languages only with one row per language.

`group_deletions(result, sizes=(1, 2))` enumerates every single and paired omission from positive-mass groups, renormalizing remaining masses. Attempts give omitted strata and zero-based rows, estimate, change and failure reason. An optional `recalculate(remaining_positions)` can refit on retained support. Specify the search range before inspecting influential omissions. A count of reversals describes the search and carries no probability interpretation.

## Stratified random draws

抽样总体可以是按顺序排列的记录，也可以是列名唯一的 pandas DataFrame。两种输入都按当前行序从 0 编号。同一个抽样单位的多条记录保留各自的位置。DataFrame 的索引标签不参与定位，需要保留来源行号或语言标识时，请将它们作为列传入。用 `research_methods.sampling.frame_records` 可取得相同顺序的记录，缺失单元为 `None`。使用 DataFrame 计算统计量时，回调收到的位置应交给 `iloc`，不要用索引标签选择。

`research_methods.sampling.stratified_draws` takes records and a sampling unit key. All records for a unit travel together and must share strata. Use nonempty identifiers including explicit labels for unknown strata retained in the design. Document frame exclusions and preserve row order.

```python
from statistics import fmean
from research_methods.sampling import stratified_draws

series = stratified_draws(
    frame, unit="language", strata=["family", "area"], quota=1,
    repeats=1000, seed=21, estimate=lambda pos: fmean(frame[i]["event"] for i in pos),
)
```

This example assumes one numeric event per language. An integer quota applies to every observed stratum. A mapping from tuples to counts must cover all observed groups and can include empty strata or intentional zeros. Without replacement, a shortfall can make a round infeasible (`fail`), include the full group (`census`) or add replacement draws after a census (`supplement`). No positive quota can be filled in an empty group. Under `replacement=True`, selections are independent and uniform within each stratum. A unit in a group of size N allocated k selections has first-order inclusion probability k/N without replacement or 1 − (1 − 1/N)ᵏ with replacement. Census and supplementation include every available unit.

An optional named `constraint` with `reject(positions)` and `max_attempts` allows a rejection reason or `None` for acceptance. After filtering, the conditional inclusion probability is generally unknown. The estimator receives zero-based positions with multiplicity and returns a finite value or a reason. A failed estimate is retained and never retried. `draws` includes every attempt, `design` the allocation, generator and seed, `units` the theoretical proposal opportunity and realized counts, and `summary` the counts of attempts, accepted samples and successful estimates. State how many estimates contributed. Variation across subsets of a recorded frame does not include bias from its coverage.

## Method references

Genealogical and geographic coverage motivate deliberately varied language samples. In a repeated-design comparison, document the frame, sampling unit, allocation and replacement rule. Variation across those draws is conditional on these choices. [Miestamo, Bakker & Arppe (2016)](https://doi.org/10.1515/lingty-2016-0006).

For a bootstrap interval, resample the stated independent units and carry linked records together. This implementation pairs draws across scenarios. Its ordered decomposition of membership, values and weights is defined above. [Davison & Hinkley (1997)](https://doi.org/10.1017/CBO9780511802843).

When sampling randomly within strata, report the allocation and the unit selection probabilities. Equal allocation to unequal-size groups changes the population represented by an unweighted estimate. [Statistics Canada, Probability sampling](https://www150.statcan.gc.ca/n1/edu/power-pouvoir/ch13/prob/5214899-eng.htm).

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
