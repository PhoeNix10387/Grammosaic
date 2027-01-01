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

For a binary outcome, label the score in both the text and the downloadable
table. If the observed event has forecast probability 0.7, its squared error
is 0.09. The other category contributes another 0.09, so the table's
`brier_score` is 0.18 for that observation. With the same rows, weights and
complementary probabilities, the two-category sum is exactly twice the
[event score](auxiliary-prediction.md). This conversion does not extend to
three or more categories. Report any change of scale explicitly.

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

## Defining an application independently of the algorithm

`research_methods.auxiliary_support.Auxiliary` describes the rationale, kind, availability, relation to the target, group and upstream names of a candidate. `eligible_auxiliaries(nominations, target)` returns usable kinds and reasons for excluded names, including indirect derivations of the target. Use `sources` for upstream column names. A cycle excludes each member (`circular_lineage`). A dependency on an undeclared column needs verification (`unresolved_source`). Both exclusions propagate to downstream candidates (`unresolved_upstream`). Independent branches may share an eligible ancestor. Document primary materials and bibliographic evidence in the rationale and source records. Use `purge_links` for shared works. A publication need not be a candidate variable.

These are scientific declarations. Recorded ancestry cannot rule out an equivalent code supplied by a different source. `training_similarity` reports potential reconstruction within the training sample. It does not select candidates. `profile_support(records, unit=..., target=..., kinds=...)` reports coverage, observed domains, new levels, and nearest joint distances for observed and eligible missing units. Each coordinate has equal weight. Continuous differences use the observed range, and constant or categorical coordinates use mismatch. Distances may exceed one and require a complete profile. The reference for a known unit excludes itself.

`research_methods.holdouts.split_records` operates once per original target before pair or weight expansion. A `Holdout(name=..., blocks=..., within=..., folds=...)` uses whole groups of the first blocked variable. Each additional block removes training rows sharing that value with the held-out set. Multiple `within` fields require an observed training peer from the same joint cell. Without blocks the primary unit is the record, allocated within each cell. Omit folds for leave-one-group-out (or one record per cell), or provide at least two for grouped partitions. The split, overlap checks and scoring convert NumPy scalars to their native Python representations. Group names consisting only of whitespace are unresolved. String, integer, floating and boolean codes remain distinct. Block ordering uses the seed and identity, independent of outcome values and input order. Missing outcomes, unresolved split keys and lack of training peers are separate reasons for exclusion. Optional audit keys reveal overlap without filtering rows. Cross-area language overlap can be appropriate for predicting another society of a known language, but provides no test of transfer to a new language.

A multi-valued relation belongs in `purge_links`. For example, `Holdout(name="new region", blocks=["area"], purge_links=["works", "languages"])` removes any training record that shares a work or language with any test record. Supply lists of scalar IDs, serialized as JSON arrays in CSV. Empty or incomplete lists mean unresolved membership. Use work IDs common to all page locators of a publication. The fields have separate namespaces and ID types are preserved. Overlap is direct. Related training records do not propagate exclusions recursively. In a blind procedure these fields stay with the scoring host and cannot be nominated as predictors or audit groups.

Purging uses the original holdout before requiring a training peer. For each scored fold, `part.test` contains the actual targets for prediction. `part.no_training_peer` records originally held-out positions that could have caused a purge but lost their training peers. They are excluded from this fold's training and prediction inputs. Consult `Splits.ineligible` across all folds, including any with no scorable targets.

For [refitting with explicit training data](prediction.md#refit-with-explicit-training-data), pass the complete `Splits` object to `refit_folds`. It binds input positions to the original unit identifiers. A test-fold label alone loses exclusions. `Splits.skipped` records folds with no supported test case for auditing without scheduling a prediction worker.

### Check the rosters used in a particular fold

Call `audit_holdout` on the scoring host with the original unit IDs recorded during execution. The frame can omit outcomes. Keep one row per original unit, including those excluded by the planned split. Use `train` for the fitted sample, `test` for all attempted predictions including failures, and `tuning` for the union of units consulted in preprocessing, selection or tuning. A unit may occur in both training and tuning. Supply each ID once per roster. Use `tuning=[]` when no such selection took place. An unavailable roster is `None`, the default for tuning. Retain the execution record supporting each roster. If the only evidence is which records were released to a worker, describe the check as an audit of access. A worker might have used a smaller sample.

```python
from research_methods.holdouts import Holdout, audit_holdout

rows = [
    dict(id="a", family="A", works=["first"]),
    dict(id="b", family="B", works=["second"]),
    dict(id="c", family="C", works=["first", "third"]),
]
design = Holdout(name="new family and works", blocks=["family"], purge_links=["works"])
check = audit_holdout(rows, unit="id", design=design, train=["b"], test=["a"], tuning=["c"])
assert check["status"] == "violated"
assert check["tuning"]["links"]["works"]["shared"][0]["value"] == "first"
```

Read `train` and `tuning` separately. Both must exclude the test units, each blocked level, and any shared endpoint in a required link field. For interpolation, `within` requires one distinct fitted peer in the same joint cell. A tuning record alone cannot supply this peer. Use `audit` for additional grouping columns and `audit_links` for descriptive overlap, such as common publications permitted by a within-family design. A shared publication may indicate dependence even if observations differ. For cross-column exposure, pool work IDs across the target and all consulted auxiliaries, including candidates screened out. Use the same ID namespace on both sides. A partial list such as `["first", None]` preserves a known match and records uncertainty about the rest.

The status concerns the declared restrictions only. A known violation takes precedence over unresolved checks. Inspect both `violations` and `unresolved`. Missing rosters, empty training or test samples, unmatched IDs and insufficient evidence for required conditions prevent a `consistent` result. Each audited field retains known matches and units with incomplete keys. Optional `planned_train` and `planned_test` ID lists give additions and omissions in `differences`. Explain changes to eligibility or denominators separately. Agreement with recorded restrictions cannot establish independence from unrecorded sources, rule out earlier access, or establish predictive skill.

## An externally scored prediction procedure

```python
from secrets import token_bytes

from research_methods.blind_prediction import PredictionStudy, release, score_cases, summarize
from research_methods.holdouts import split_records

study = PredictionStudy(
    unit="society", target="outcome", kind="ordinal", levels=["low", "medium", "high"],
    auxiliaries=[dict(name="x", kind="numeric", rationale="Earlier local measure",
                       available="at_prediction", relation="distinct")],
    designs=[dict(name="Unseen area and language", blocks=["area", "language"])],
    audit=["area", "language"], strategy="fixed", seed=27,
)
rows = study.prepare(records)
plan = split_records(rows, unit=study.unit, target=study.target, design=study.designs[0],
                     audit=study.audit, seed=study.seed)
cases = []
for i, part in enumerate(plan.partitions):
    key = token_bytes(32)  # Retain with the fold's private evaluation records for replay.
    train_order, training = release(study, rows, part, seed=study.seed+i, order_key=key)
    model, selected = train(training)
    order, inputs = release(study, rows, part, seed=study.seed+i, selected=selected,
                            order_key=key)
    cases.extend(score_cases(study, rows, part, order, forecast(model, inputs)))
summary = summarize(study, cases)
```

The caller provides `train` and `forecast`. The package does not sandbox callbacks. The host must withhold records, original positions, earlier scores, files, tools and conversation state from both phases. In the workbench, `code.execute` with `assessment` runs a frozen script in separate processes for each phase and each fold. The fitting phase receives training labels, anonymized grouping identifiers and usable candidate data. Only the selected measurements reach prediction.

Local identifiers are scoped to a phase. `release` orders distinct original units using an evaluator-held key and the phase, independently of input sorting and the model's public `seed`. Without an explicit `order_key` the default lasts for the evaluator process. Keep both position mappings and any replay keys on the scoring host. Send only the request to each worker. The workbench reproduces order within a study using the random identifier of its first revision, the design position and the fold index. This protects against recovering file order from the request seed. An author with prior knowledge of the test labels or identifying predictors can still bias a procedure.

Save the selected set, inner search and tuning criteria, and all held-out failures. For `training_selection` the outer test evaluates the entire frozen selection procedure, starting with the provided candidate universe. If outcomes influenced the shortlist, even an honest inner search gives exploratory results.

Compare the mean paired reduction in loss. Positive values favor the candidate procedure. The reference is the training median for absolute error, or training frequencies for the sum of squared category errors (all categories) and the unscaled sum of squared cumulative errors (all ordered thresholds except the last). For ordered outcomes see [Epstein on ranked probability scores](https://journals.ametsoc.org/view/journals/apme/8/6/1520-0450_1969_008_0985_assfpf_2_0_co_2.xml). A missing or invalid forecast has no paired score. Retain the reference loss on all predictable cases as well as the paired subset, counts of failures and the ineligible population. Transfer to the truly missing cases, interval calibration and identification require additional arguments.

Method references are available through `PredictionStudy.references` and the [method registry](../src/research_methods/method_references.json). See [Roberts et al. on structured validation](https://doi.org/10.1111/ecog.02881), [Kapoor and Narayanan on leakage](https://doi.org/10.1016/j.patter.2023.100804) and [Varma and Simon on selection bias](https://doi.org/10.1186/1471-2105-7-91).

### Restoring a comparison on recorded observations

An individual prediction score and the recovery of a group contrast measure different properties. In a `PredictionStudy` specify `recovery` as a list of scoring targets. The fields for these targets stay on the scoring host unless separately supplied as candidate inputs or audit fields.

```python
from research_methods.recovery import RecoveryFrame, RecoveryTarget, recovery_summary

comparison = RecoveryTarget(name="Difference in observed shares",
    event=["yes"], group="group", comparison=["A"], reference=["B"], weight_by=["group"])
check = RecoveryFrame(study, study.prepare(records), comparison)
one_mask = check.evaluate(cases)  # score_cases for a single partition
summary = recovery_summary([one_mask])
```

Each original has a unique position and key. The reference population consists of recorded outcomes in the specified groups, including observations purged only from the training set. For each partition, keep all unmasked values unchanged. Restore the held-out part using candidate forecasts, or training-set frequencies or median. A refusal on a needed unit prevents a complete estimate. The observed comparator drops the masked outcomes. Optional weighting uses the original stratum size divided by the remaining known count. A stratum with no responses prevents this adjustment. See [Seaman and White (2013)](https://doi.org/10.1177/0962280210395740).

For numeric means omit event levels. With categorical forecasts the numerator sums probabilities for the declared event. Excluding specific inapplicable codes uses the ratio of expected counts. This is distinct from the average of estimates from separately drawn data sets. Keep each mask's numerator and denominator. Score only one change at a time on a common mask. An accurate summary can conceal large and opposite subgroup errors.

`absolute_error_change` is candidate minus comparator on paired successes. The workbench displays the reduction, with the opposite sign. Independent repeated masks can use `independent=True` to report Monte Carlo errors conditional on that fixed population. Folds from one partition do not provide independent replications. For coefficients, run the intended estimator on each recovered set. Evaluate intervals against known parameters from independent generated samples with [calibration](completion.md), following [Morris, White and Crowther (2019)](https://doi.org/10.1002/sim.8086).
