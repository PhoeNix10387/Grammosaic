# Sample sensitivity

`research_methods.sensitivity.compare_sensitivity` compares a baseline with named alternatives using one fixed target. It estimates a weighted mean or the weighted proportion of a fixed category code. An optional two-group contrast subtracts the reference group's estimate from the comparison group's estimate. Every scenario uses the same statistic, category code, and group codes. Scenario estimates and differences are descriptive and conditional on the supplied observations, assignments, and weights.

Supply observed values and nonnegative finite weights for explicit unit identities. The unit key must survive changes to pairings, values, and weights. For a single usable row per language, the language may be the unit key. If a language appears in several units, supply distinct stable unit keys and use the same language identifier to cluster them. Supply an assignment key when a change in the underlying pair should be visible even if the paired target value stays the same. The reported assignment changes require known assignment keys on both sides. A missing value or zero weight cannot contribute to an estimate. Unknown or unselected groups cannot contribute to a group contrast. A fixed category that occurs zero times still has an estimated proportion of zero when the group has positive observed weight.

For each alternative, the support lists show shared units, units unique to either scenario, and changed assignments, values, groups, and weights on shared units. The engine retains every supplied unit in those lists, including units that contribute no weight. The change in the estimate follows these steps.

1. Start with the estimate for the full baseline.
2. Restrict the baseline to shared unit keys.
3. Use the alternative values and group assignments on the shared units with the baseline weights.
4. Use the alternative weights on those same shared units.
5. Add units unique to the alternative under the alternative values, groups, and weights.

The difference at each step telescopes to the full alternative-minus-baseline difference when all stages are estimable. The net membership change is the sum of steps 2 and 5. The value and group change in step 3 describes observed changes after reassignment and can also reflect other changes made to the scenario inputs. Decomposition depends on this ordering when the changes interact. Overlap means shared unit keys, regardless of whether they have an observed positive-weight value in every stage. A stage with zero weighted support for its statistic or a specified contrast group has no estimate. Disjoint scenarios can have a full difference with no shared-unit decomposition.

Each group estimate reports the count of observed values, the subset with positive weights, and the sum of their weights. For proportions, it also reports the unweighted count of observed values matching the fixed code and the sum of those event weights. Zero-weight values count toward the unweighted totals. For means, the weighted numerator is the sum of the products of each value and its weight. Weighted totals are null if floating-point arithmetic cannot represent them as finite numbers. The scale-normalized estimate can still be available.

With a positive bootstrap replicate count, draw languages with replacement from the union of contributing languages for each baseline–alternative comparison. A draw gives every record for a language the same multiplicity in both scenarios. The result records the seed, confidence level, requested and successful replicate counts, the number of languages in the union (`clusters`) and the counts within each sample (`endpoint_clusters`).

Each endpoint needs at least two contributing languages and two estimable draws for its percentile interval. The difference needs both samples to meet the language requirement and at least two jointly estimable draws. A successful draw means the statistic could be computed. Even many successful draws cannot establish replication within a sample containing only one language. The language counts apply to each sample as a whole. Inspect support within individual contrast groups separately. If many draws fail, the interval is conditional on the groups represented in the retained draws.

A change in language cluster for a shared unit leaves point estimates available and makes the paired bootstrap unavailable. Missing language identifiers on contributing rows also preclude this bootstrap. Variability covers language-level resampling of the supplied scenarios. Genealogical and geographic dependence, uncertainty about which scenario is appropriate, and uncertainty in learned weights or pairings require other inputs or methods. The engine supplies no test of statistical significance.

## Method references

Genealogical and geographic coverage motivate deliberately varied language samples. In a repeated-design comparison, document the frame, sampling unit, allocation and replacement rule. Variation across those draws is conditional on these choices. [Miestamo, Bakker & Arppe (2016)](https://doi.org/10.1515/lingty-2016-0006).

For a bootstrap interval, resample the stated independent units and carry linked records together. This implementation pairs draws across scenarios. Its ordered decomposition of membership, values and weights is defined above. [Davison & Hinkley (1997)](https://doi.org/10.1017/CBO9780511802843).

When sampling randomly within strata, report the allocation and the unit selection probabilities. Equal allocation to unequal-size groups changes the population represented by an unweighted estimate. [Statistics Canada, Probability sampling](https://www150.statcan.gc.ca/n1/edu/power-pouvoir/ch13/prob/5214899-eng.htm).
