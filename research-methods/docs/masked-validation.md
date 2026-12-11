# Masked prediction comparison

Use `research_methods.compare_masked_predictions` to measure how well auxiliary
values predict a known target under specified group splits. Freeze the target,
analysis unit, auxiliaries and group definitions before comparing scores.

```python
from research_methods import compare_masked_predictions

result = compare_masked_predictions(
    rows,
    target_kind="numeric",
    predictor_kinds={"word_order": "categorical", "elevation": "numeric"},
    seed=42,
)
```

Supply one row per target observation. A row has a string `unit_id`, a
`target`, a `predictors` mapping keyed by the declared auxiliary names, and
string or null `family` and `area` labels. Values are finite numbers for
`numeric` and typed scalar categories for `categorical`. Use null for
unavailable values. Empty group labels must be converted to null upstream. Equal
records for a unit are counted once. Conflicting records raise an error so that
duplicated targets cannot be assigned to both training and test. Additional row
fields, including weights, are ignored. If multiple pairings supply different
auxiliary values to one target unit, settle the unit and pairing policy upstream
without using the withheld outcomes.

## Splits

- `within_group` uses family by default. Set `within_group_key="area"` to use
  area. Within each group, a seed and stable hash of each unit ID determine two
  alternating partitions. Each partition is masked in turn and training uses
  the other partition from that group. A singleton is retained as an unsupported
  fold.
- `held_out_family` masks all known targets in one family at a time. Training
  uses known targets from the other labeled families.
- `held_out_area` applies the same rule across areas.

A known-target unit is tested at most once per protocol. Units with unknown
labels are listed separately for the protocols that need those labels. Actual
missing targets are reported separately and are excluded from fitting and
scoring. The seed affects within-group partitions. The grouped holdouts are
fully enumerated and deterministic.

## Predictions and scores

The baseline uses the training median for a numeric target and the training
class frequencies for a categorical target. The auxiliary model uses the same
summaries among the five nearest training units, including all ties at the
cutoff. Each pair's distance is the mean over available, varying auxiliaries.
Numerical distances use training ranges with test values clipped to those
ranges. Categorical distances are zero for a match and one otherwise. A
category absent from training does not contribute a distance. An auxiliary
missing in either member of a pair also does not contribute. A test unit gets
an auxiliary prediction only when at least one training unit has a comparable
value. Constants cannot define distances. All training ranges, categories,
target summaries and neighbor predictions are recomputed per fold.

Numerical predictions are scored by mean absolute error (MAE). Categorical
predictions are scored by modal accuracy and the multiclass Brier score (sum of
squared class-probability errors, range zero to two, lower is better). For a
true class absent from the training distribution, its forecast probability is
zero. A modal tie uses stable ordering by category type and value. The scores
pool individual held-out units equally. When a numeric error overflows the
finite number range, the corresponding MAE is null and the individual
predictions remain available.

Compare `paired_baseline` and `paired_informative` because their denominators
are identical. `baseline_on_all_supported` summarizes performance over all
units for which the baseline is available. Each protocol and fold reports
counts, both scored denominators, and unsupported reasons. An empty comparison
has null metrics. The fold distributions and individual predictions expose
variability across held-out groups and support further calibration checks.
Independent-unit confidence intervals are omitted because units in the same
family or area and folds with overlapping training sets can be dependent.

## Audit the comparison

Each fold records its group, partition, test unit IDs, training count, usable
auxiliaries, observed targets, predictions, contributing neighbors and
distances. To reconstruct training membership for a fold, select the test-unit
IDs from the other partition of the same group or from all the other groups,
as indicated by the protocol's `training_membership` rule.

Set `include_neighbors=False` to omit neighbor lists, which can be large when
many observations tie. Each prediction still reports the contributing neighbor
count and the distance cutoff. With the frozen inputs and reconstructed
training partition, recompute distances using that fold's training ranges and
categories. Every comparable unit whose distance is at or below the cutoff
contributed to the prediction. A null cutoff indicates there were no neighbors.
The compact option preserves predictions, scores, and denominators.

An improvement measures prediction of the observed targets under the recorded
masking protocol. Missing targets may come from a different population, use
different measurements, or have less auxiliary coverage. Apply the results
to that population only after assessing those differences. The caller is
responsible for excluding auxiliaries derived from the target, handling
shared measurement ancestry, and preparing group labels and auxiliary values
without introducing information from masked outcomes. The comparison does
not fill missing values or estimate the effect of imputing them.

## Method references

Group holdouts assess transfer under the dependence structure represented by the split. [Roberts et al. (2017)](https://doi.org/10.1111/ecog.02881).

The mixed profile distance uses quantitative differences and categorical mismatches on comparable features. Training ranges, handling of unsupported comparisons and the neighbor rule are defined in this implementation. [Gower (1971)](https://doi.org/10.2307/2528823).

The multiclass Brier score evaluates the full forecast probability vector against the observed class. [Gneiting & Raftery (2007)](https://doi.org/10.1198/016214506000001437).
