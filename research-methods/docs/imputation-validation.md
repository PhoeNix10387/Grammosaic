# Masked validation of donor imputation

`research_methods.validate_imputation` fits the same donor recipe used by [multiple imputation](imputation.md). Supply the same rows, target kind, predictor kinds, donor grouping, selection rule and seed. Actual missing targets contribute to the population counts. Only known outcomes can be held out and scored.

```python
from research_methods import validate_imputation

check = validate_imputation(
    rows, target_kind="categorical", event="present",
    predictor_kinds={"aux": "categorical"}, donor_group="none", seed=42,
)
```

## Partitions and support

- **Within family** splits each family into two deterministic partitions and trains on the other partition of the same family. A singleton has no within-family training data.
- **Held-out family** predicts each family using the remaining labelled families.
- **Held-out area** predicts each area using the remaining labelled areas.

Each protocol identifies its unknown group labels and its held-out units. Predictors, numeric cutoffs and feasible donor cells are learned in the training fold. With `training_ranked` the shared selector uses an internal holdout of that training fold; each outer fold reports its selected predictors. A change to the recipe informed by outer test outcomes requires fresh independent validation.

The naive comparator is the marginal distribution of the training outcomes. Compare `paired_donor` and `paired_baseline` on the same test units. `baseline_on_all_supported` also includes cases only the naive method could score. Protocol, group and fold summaries give masked, scored and unsupported counts and reasons. A strict same-family donor requirement prevents prediction into a wholly unseen family. Zero denominators yield no score.

## Shared observations across groups

Use `purge_links=["works", "languages"]` when the rows carry lists of original works and linked language keys. The same [link rules](masked-validation.md#defining-an-application-independently-of-the-algorithm) apply to every protocol. A training record sharing any declared identifier with a test record is removed. The host records `purged_unit_ids` per fold. Their sum counts appearances across folds. A known target with an unresolved required link is excluded from these checks before splitting, with the affected fields in `unknown_links`. Always compare the number of known outcomes with tested and jointly scored units.

With `selection="training_ranked"` these same links also restrict the three inner folds. A supplied `selection_design` can impose additional blocking but must include the same link fields. Use the corresponding selection design when fitting the final donor recipe. Each outer fold retains its selection diagnostics. The folds measure transfer under the declared relations. Unlisted links may still induce dependence.

## Reading the scores

Numeric predictions use the empirical median, mean absolute error in original units, and empirical coverage between the 5th and 95th predictive percentiles. Categorical predictions report accuracy, multiclass Brier score and coverage of a 90% predictive set, including tied boundary categories. Reliability bins (width 0.1) give counts, mean probability and observed frequency for the top label and, when supplied, the focal event. Score aggregation weights each original held-out unit equally. The masked prediction concerns an individual recorded outcome. The Rubin interval supplied by the imputation method concerns an estimated population mean or share. Evidence from recorded units supports extrapolation only to the extent that their conditions represent the unrecorded units.

## Method references

Entire-family and entire-area holdouts test transfer to unseen groups. The precise folds and donor restrictions belong to the study. [Roberts et al. (2017)](https://doi.org/10.1111/ecog.02881).

The Brier score evaluates categorical probability predictions. The prediction scores evaluate known held-out units, while pooled intervals describe the uncertainty of the analysis estimate. [Gneiting & Raftery (2007)](https://doi.org/10.1198/016214506000001437), [Rubin (1987)](https://doi.org/10.1002/9780470316696).

Use `brier_score` for the full distribution and `event_brier_score` for a
specified event. With two categories these scores have a [factor of
two](masked-validation.md) on the same predictions and scoring population.
With more categories, the event score alone cannot distinguish how probability
was distributed across the other categories.

See [auxiliary event comparisons](auxiliary-prediction.md) for a fixed baseline, strict selection and per-record fallback on shared outer folds.
