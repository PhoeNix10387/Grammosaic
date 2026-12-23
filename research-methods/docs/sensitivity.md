# Sample sensitivity and repeated designs

## 互斥、联动与暂不对应

`research_methods.linkage.Linkage(baseline, choices, forbidden=...)` 接收每个原始记录对应的对象或空值。每个选择有若干选项，一个选项可同时调整多条记录。未涉及的部分沿用原对应。`None` 表示暂不对应。同一记录受多项条件影响时列在同一选择中，跨选择的不可共存条件通过 `(选项组合, 理由)` 指定。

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

每次回调拿到一套完整配法。按当前成员重建分摊、对照和估计。返回文字表示可行但无法估计的原因，另可用 `reject(links)` 指出不可行原因。仅遍历全部可行组合且量均有定义时，`result.bounds` 返回该假设下的界。传入 `draws` 和 `seed` 时只给出实际见到的值，均匀搜索频率不代表配法概率。

有外部校准依据时，`AssignmentLaw(probabilities, basis, reliability).average(result)` 计算每套配法下同一目标量的期望，概率键为按选择声明顺序排列的选项元组。正概率的配法缺失估计时返回其概率质量，保留无法合并的结论。方法不自动给出抽样区间。记录连接的不确定性传播参见 [Sadinle（2018）](https://doi.org/10.1214/18-AOAS1178)。

### 对应和社会缺失同时存在时

`plan.propagate(resolve, target=..., assumptions=...)` 先确定配法。回调 `resolve(links)` 对当前用到的社会构造 `identification.configurations` 等方法的结果，目标相同，允许内层的未知项和假设不同。可行但无对照时返回理由。每个具体观测只生成一份值，随后才展开到各项贡献。采用原观测的权重时须在展开后核对贡献总量。外层 `trials` 与内层 `result.cases` 分别保留选择和无法估计的原因。任一层只探索了部分可能值时，`summary()` 只列见到的范围。若某区失去一侧，固定两区平均缺乏支持，仍有对照的地区平均属于另一目标。

在配法和每种配法下的未知量都具有明确的有限联合分布时，`outer_law.mixture(result, conditional=...)` 按先配法、后条件取值的顺序计算。外层与内层均使用 `AssignmentLaw`，各说明概率来源与可靠性。条件分布按外层选项元组索引，各分布用本层未知量的选项元组作键。没有活跃缺口的一种配法只有一个空取值 `{(): 1}`。每个可行状态均须出现，含零概率状态。搜索的次数、配法的条数、匹配算法给出的距离均不提供此类概率。

返回 `within_variance`（配法给定时方差的加权平均）、`between_variance`（配法条件均值之间的方差）及两者之和 `input_variance`。它们只反映声明的离散输入分布。对总体抽样的误差、模型后验的不确定性和多重插补的推断方差需另行计算。只要无法估计的状态具有正概率，保留其总质量 `undefined_probability`，总体均值与方差留空。

## 直接对照与资料集中

`research_methods.contrast_support.observed_sides(arms, observations, contrast=(reference, comparison), minimum=1)` 用原始结局标识分别计数，列出两侧共用的原件。若两侧集合为 A、B，最多可组成的互不复用观测的对数为 `min(|A|, |B|, floor(|A ∪ B| / 2))`。这里只要求两侧为不同原件，不要求指定的两条记录还满足其他配对限制。多个位置可能引用同一原件。能参与至少一种配法的位置由 `positions` 给出。它们不能视为同等数目的独立证据。

`concentration(groups, weights=...)` 按实际权重计算最大组的份额及未知归属的份额，未分类成员仍在分母内。`work_overlap(works, observations)` 接受每行的文献集合和原始观察标识。返回每篇文献涉及的不同观察数及相应的行。一本书可涉及多个观察，一项观察也可引用多本书，不把引用次数相加作为样本量。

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

`group_contrasts(rows, strata=..., contrast=(reference, comparison), statistic="mean", category=None, minimum=1, weighting="size")` in the same module accepts fixed-statistic rows plus stratum columns. Strata are intersections in the given order. Within a group the estimate uses the supplied row weights. 默认以各侧贡献单位判断支持。若同一观测被多行或两侧共用，指定 `observation="观测键所在列"`。此时按可以同时分配给两侧的不同原始观测检查 `minimum`。该检查不改变原贡献权重。对于指定质量的组，只要有一个正质量组缺失或不满足对照条件，`estimate` 即不可估计。`missing_strata` 列出这些组，`supported_estimate` 只针对有资料的部分重算。 An observed zero and an absent comparison group give different results.

Read the unstratified contrast (`all`), pooling retained rows (`pooled`) and averaging the supported within-group contrasts (`estimate`) separately. The latter gives each group mass equal to its contributing row count under `size`, one under `equal`, or a supplied nonnegative mass keyed by stratum tuple. Only groups with positive mass enter the pooled and standardized results. `unknown_rows` and the original positions in every group preserve exclusions and side-specific support. A row count measures languages only with one row per language.

`group_deletions(result, sizes=(1, 2))` enumerates every single and paired omission from positive-mass groups, renormalizing remaining masses. Attempts give omitted strata and zero-based rows, estimate, change and failure reason. An optional `recalculate(remaining_positions)` can refit on retained support. Specify the search range before inspecting influential omissions. A count of reversals describes the search and carries no probability interpretation.

## Stratified random draws

`paired_draws(frame, estimators={"a": fn_a, "b": fn_b}, baseline="a", target="…", **design)` 将相同的抽取和纳入规则用于多个方法。每次接纳后，各回调均得到同一组从零开始的行号。在同一目标、方向和尺度上返回估计值，或返回原因字符串或 None。若某方法没有可用的对照，不为它再抽一份。各方法的 `series` 保留完整抽取过程，各 `comparisons` 同时给出接纳数、双方均可计算的次数、每次差值及可配对差值的均值。若失败集中在特定地区或语系，该均值仅适用于共同可估的抽取。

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


### 固定分组下的比例差

`Population.event_bounds(event=[...], inapplicable=[...], members=..., missing_applicability="unknown", target=..., assumptions=...)` 使用同一份原始名录和离散编码。传入该组原始单位的键。已声明码表中除事件和不适用编码外的适用取值留在分母。已有范围排除、身份冲突等继续排除。缺失项若可能不适用，允许分子和分母同时不增加。已知适用时用 `"known"`，只对部分缺口不能确定时传入该组适用性未知的键。范围以每个原始单位一次、固定分组为条件。复杂权重需用 `ratio_bounds` 明确给出每种取值的贡献。

`ratio_difference(reference=r, comparison=c, target=..., assumptions=...)` 返回比较组减参照组的范围。两组的未知取值必须可以自由组合。此时差值下界为比较组最小值减参照组最大值，上界反之。两端都保留各侧达到该值的分子、分母和具体选择。任何组合内有一侧分母为零时，结果注明条件，不把可算组合的极值称为完整范围。两个组若受同一笔未知记录、互斥配对或共同总量约束，须改用联合计算。见[补证计划](verification.md)。
