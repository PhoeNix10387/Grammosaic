# Comparing auxiliary measurements for an event

Use `research_methods.auxiliary_prediction` to evaluate a prespecified event on known original units. Each row has one unique string `unit_id`, a scalar `target`, a `predictors` mapping, grouping fields and a `bibliography` mapping from measurement names to lists of work keys. For example, a row could record `target="EA011-1"`, `predictors={"EA005":"EA005-2","GB030":None}` and `bibliography={"EA011":["work1"],"EA005":["work2"]}`.

```python
from research_methods.auxiliary_prediction import compare_auxiliary_predictions
from research_methods.auxiliary_support import Auxiliary
from research_methods.holdouts import Holdout

nominations = {
    name: Auxiliary(kind="categorical", available="at_prediction",
                    relation="distinct", rationale=why)
    for name, why in {
        "EA005": "Fixed dependence on agriculture",
        "GB030": "Language context available before the proposed prediction",
    }.items()
}
result = compare_auxiliary_predictions(
    rows, target="EA011", event="EA011-1", nominations=nominations,
    required_predictors=["EA005"], seeds=[918071, 918093, 918117],
    outer=Holdout(name="family", blocks=["family"], folds=5),
    inner=Holdout(name="family", blocks=["family"], folds=3),
    isolation="all",
)
```

The standalone API accepts a nonblank scalar event without requiring a catalogue or a sample occurrence. The caller must validate codes against the study definition and remove administrative markers. A workbench frame checks its frozen domain. Event equality preserves scalar types. Every other observed category contributes zero. Represent missing values as null and resolve structural exclusions before calling. Declare duplicates, recodings, upstream dependencies and unavailable measurements in [auxiliary nominations](masked-validation.md#defining-an-application-independently-of-the-algorithm). The declaration requires a substantive review of definitions, timing and actual access at prediction time. Results retain exclusions and rationales.

## Separate steps

1. `source_evidence` pools keys across measurements. In `target` mode the target bibliography is required and purged against itself. In `all` mode every observed eligible predictor also needs a bibliography, including candidates screened out during training. Missing predictor values require no citations. If only some works are identified, list the known keys and include the measurement name in the row's `incomplete_bibliography` list. These keys remain visible to overlap checks. An incomplete required measurement excludes that row. Resolve equivalent works across catalogues and remove locators before supplying keys. Additional `purge_links` retain separate namespaces. Both levels of [splitting](masked-validation.md) purge shared required links. `source_overlap` lists known cross-side matches by held-out unit and measurement, including matches outside the chosen scope.
2. Use `split_records` for whole-block or within-group splits. The comparison records training, test and removed IDs, unavailable units and the inner seed (outer seed plus zero-based fold). Choose the inner design to represent the intended deployment. All outer purge fields must also be in the inner design.
3. `select_auxiliary` takes only training rows with integer 0/1 labels. It uses the [donor model](imputation.md) to compare each single addition to the fixed predictors. The strict rule requires prediction for every baseline-supported inner case. The fallback rule ranks the mean paired loss reduction on the supported subset multiplied by its share of the baseline denominator. Both require at least two paired cases and a positive improvement. Sorted predictor names break ties. Inner donor losses sum squared errors over the two categories. Binary gain divides that difference by two.
4. `forecast_auxiliary` takes the training rows and blind predictor mappings. It produces a fixed estimate, the strict selection's estimate and a strategy estimate. The strategy expands only when the baseline and extension both support that same record. A failed extension uses its actual baseline. No selected addition, fallback and unavailable baseline have distinct statuses. Outer strict coverage can differ from inner coverage.
5. `score_auxiliary` accepts all scored cases or any declared subgroup. Binary Brier is mean squared event probability error. A negative change favors the alternative. `expanded_change` compares only paired expanded records. `paired_change` includes all baseline-supported records, including fallback and no selection. `strict_change` uses the strict and baseline intersection. Reliability bins have width 0.1 and include 1 in the last bin. Event-rate bias averages predicted probability minus observed event on the same scored records. Zero support yields null estimates. Repeated appearances count repeatedly in averages. Distinct IDs count once. To recover a different scientific quantity, regroup the saved predictions using the intended coefficients and denominator before computing error.

The comparison runs in a trusted process. It passes no held-out labels to the selection or forecast functions. For an [externally scored procedure](masked-validation.md#an-externally-scored-prediction-procedure), keep work keys, split membership and scored cases on the host. The two interfaces use different conventions. Here a change is alternative loss minus baseline loss, while the external comparison reports loss reduction. For a binary event, summing squared errors over both classes gives twice the single-event Brier score.

Read `withheld` for cases that could not enter the test and `summary["unsupported"]` for test appearances lacking baseline support. The fallback rate uses all test appearances. `strict_brier` uses all strict successes, while `strict_change` uses paired successes only. To evaluate recovery of an overall proportion or a group contrast use [the target calculation on a common mask](masked-validation.md#restoring-a-comparison-on-recorded-observations). These results cannot establish recovery on genuinely missing outcomes or interval coverage.

## Method references

The [result writer](results.md#method-references-in-python-and-r) can attach `method_references("blocked-validation", "prediction-leakage", "nested-selection", "probability-score")`. These entries address [structured holdouts](https://doi.org/10.1111/ecog.02881), [information leakage](https://doi.org/10.1016/j.patter.2023.100804), [training-only selection](https://doi.org/10.1186/1471-2105-7-91) and [probability scores](https://doi.org/10.1198/016214506000001437). The bibliography rules, coverage requirement and fallback strategy are study choices.

## Snapshot check

The [EA v3.3 replication](../../grammosaic/scripts/experiments/sample_evaluation/conditional_prediction.md#ea-v33-的复验) uses D-PLACE `6c2008c187a2`. Revised marriage residence codes change all six EA011 rows. The 12 EA043 and EA072 rows reproduce at the precision shown below. The tables retain the original [EA v3.2.1](https://doi.org/10.5281/zenodo.17602181) results for comparison.

Python 3.12.14, D-PLACE d82fbb6e955d, Grambank 37f73da55cf8. The 802 fixed society-language pairs follow the [public roster](../../grammosaic/scripts/experiments/sample_evaluation/snapshot.py). Use the [social candidate list](../../grammosaic/scripts/experiments/sample_evaluation/social_background.py), EA005 fixed, 16 EA and two GB candidates, adding EA072 to the outcome roster only. Split CLDF Source at semicolons and remove bracketed locators. Retain nonmissing Code_ID values, excluding EA codes ending in -NA. Test code 1 versus all other observed codes for each outcome. EA011 includes avunculocal cases in code 1 and retains separate residence in code 9. EA043 has a patrilineal event, with constituent EA017, EA019 and EA021 absent from the candidate set. EA072 tests patrilineal succession to the local headman's office and retains absence of the office as a non-event.

Use the three seeds above, five outer folds and three inner folds per [design](../../grammosaic/scripts/experiments/sample_evaluation/social_prediction.py). Within holds out languages with family peers remaining. Family blocks families. Area blocks areas and purges shared languages. Both levels additionally purge the union of the target and nominated EA publications, including listed EA citations on missing measurements, to reproduce the original protocol. This makes the first run stricter than bare target isolation. Read GB030 and GB051 references directly from values.csv by row ID.

For the original two outcomes, all 90 training, test and purged memberships matched the archived masks. All fixed and [fallback predictions](../../grammosaic/scripts/experiments/sample_evaluation/conditional_prediction.py) matched row by row. Recomputing event indicators from raw codes and both losses from saved probabilities agreed within 1e-12. Of 1,620 inner candidate scores, 428 improved on their own subsets and none covered the full baseline. Strict predictions equalled the baseline. Grambank citations overlapped in 37 folds affecting 50 held-out appearances, although neither target selected a GB variable.

The tables show the combined EA and Grambank candidate set. They count scored appearances over held-out appearances, distinct scored societies and three mutually exclusive uses of the strategy. Unsupported appearances are the difference between held out and scored. Pairs of metrics give fixed then strategy results. Rate error is signed. Calibration error weights absolute bin gaps by their scored frequencies. The final column counts folds and test appearances with known work overlap.

### Original EA publication restriction

| Event and split | Scored/held | Societies | Expanded | Fallback | No addition | Brier | Expanded change | Rate error | Calibration error | Overlap |
|---|---|---|---|---|---|---|---|---|---|---|
| EA011 within | 1917/1918 | 654 | 1779 | 138 | 0 | 0.22004 / 0.18204 | -0.04094 | -0.0277 / -0.0067 | 0.0415 / 0.0735 | 9 16 |
| EA011 family | 2349/2352 | 783 | 2075 | 274 | 0 | 0.23769 / 0.22295 | -0.01668 | -0.0122 / -0.0195 | 0.1336 / 0.1039 | 2 2 |
| EA011 area | 2349/2352 | 783 | 2140 | 209 | 0 | 0.24359 / 0.21313 | -0.03344 | +0.0018 / +0.0209 | 0.1297 / 0.0962 | 4 4 |
| EA043 within | 1962/1964 | 660 | 1745 | 217 | 0 | 0.23572 / 0.20545 | -0.03403 | -0.0144 / -0.0044 | 0.0524 / 0.0655 | 12 18 |
| EA043 family | 2376/2379 | 792 | 2016 | 360 | 0 | 0.24724 / 0.22111 | -0.03079 | -0.0123 / -0.0143 | 0.1225 / 0.0882 | 6 6 |
| EA043 area | 2376/2379 | 792 | 2091 | 285 | 0 | 0.25477 / 0.22259 | -0.03657 | -0.0040 / +0.0073 | 0.1259 / 0.1003 | 4 4 |
| EA072 within | 1451/1451 | 496 | 920 | 52 | 479 | 0.24759 / 0.25275 | +0.00814 | -0.0217 / -0.0210 | 0.0609 / 0.0780 | 10 16 |
| EA072 family | 1800/1800 | 600 | 749 | 94 | 957 | 0.24989 / 0.25786 | +0.01916 | -0.0258 / -0.0194 | 0.0770 / 0.0978 | 4 4 |
| EA072 area | 1800/1800 | 600 | 813 | 226 | 761 | 0.24926 / 0.26339 | +0.03129 | -0.0209 / -0.0180 | 0.0623 / 0.1173 | 4 4 |

### All observed nominated bibliographies required

| Event and split | Scored/held | Societies | Expanded | Fallback | No addition | Brier | Expanded change | Rate error | Calibration error | Overlap |
|---|---|---|---|---|---|---|---|---|---|---|
| EA011 within | 1861/1861 | 631 | 1716 | 145 | 0 | 0.21672 / 0.18687 | -0.03238 | -0.0212 / -0.0065 | 0.0410 / 0.0844 | 0 0 |
| EA011 family | 2280/2283 | 760 | 1963 | 317 | 0 | 0.24660 / 0.22210 | -0.02845 | -0.0085 / -0.0353 | 0.1222 / 0.0986 | 0 0 |
| EA011 area | 2280/2283 | 760 | 2074 | 206 | 0 | 0.24366 / 0.21084 | -0.03608 | +0.0026 / +0.0205 | 0.1218 / 0.1015 | 0 0 |
| EA043 within | 1883/1884 | 642 | 1710 | 173 | 0 | 0.23370 / 0.21059 | -0.02545 | -0.0215 / -0.0105 | 0.0343 / 0.0701 | 0 0 |
| EA043 family | 2307/2310 | 769 | 1922 | 385 | 0 | 0.25440 / 0.23827 | -0.01936 | -0.0079 / -0.0318 | 0.1477 / 0.1276 | 0 0 |
| EA043 area | 2307/2310 | 769 | 2026 | 281 | 0 | 0.25423 / 0.22240 | -0.03625 | -0.0018 / +0.0074 | 0.1401 / 0.0942 | 0 0 |
| EA072 within | 1401/1401 | 479 | 1213 | 89 | 99 | 0.24651 / 0.25177 | +0.00607 | -0.0267 / -0.0232 | 0.0551 / 0.0857 | 0 0 |
| EA072 family | 1743/1743 | 581 | 769 | 82 | 892 | 0.25323 / 0.26435 | +0.02520 | -0.0233 / -0.0259 | 0.0815 / 0.1235 | 0 0 |
| EA072 area | 1743/1743 | 581 | 914 | 132 | 697 | 0.25209 / 0.26269 | +0.02022 | -0.0203 / -0.0166 | 0.0699 / 0.1142 | 0 0 |

The second run found zero known shared work keys across 135 folds. Twenty-three roster members had observed GB measurements with unresolved citations. Enforcing full provenance changes eligible units and fold assignments, so differences between tables cannot isolate the effect of a single purge. Catalogue keys may still conceal equivalent works or conflate different ones.

EA072 worsened against the fixed predictor under all three splits in both runs. The [same-mask comparison of candidate sets](../../grammosaic/scripts/experiments/sample_evaluation/conditional_prediction.md) answers a separate question. For EA072 under area holdout and full bibliography isolation, the strategy using EA candidates alone scored 0.26595 on 1,743 appearances. Adding Grambank candidates reduced that loss by 0.00326, yet the combined strategy remained 0.01061 above the fixed baseline. For EA011 and EA043, permitting the language candidates left predictions unchanged.

Even when EA011 improved in Brier score, within-family calibration error rose. These checks distinguish probability accuracy from calibration and rate recovery. Reusing societies across seeds precludes interpreting trial counts as independent samples.
