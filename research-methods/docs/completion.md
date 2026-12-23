# Missing outcomes in society records

Compare a common target over explicitly eligible original societies. Keep conflicting, inapplicable, unresolved and excluded records separate. Never write estimated values into the original data. Language measurements remain unfilled in the workbench.

`Population.from_rows` and `analyze(..., members=...)` accept records or a pandas DataFrame with unique column names. Put identifiers in columns. DataFrame index labels do not identify members. Nullable cells become `None`. NumPy integer, floating, boolean and string scalars are read as their Python counterparts. As in masked prediction, a category distinguishes integer `1`, floating `1.0`, boolean `True` and string `"1"`. Specify levels and events on the same scale.

```python
from research_methods.completion import Population
from research_methods.completion_analysis import analyze, attainable

p = Population.from_rows(rows, kind="binary", levels=[0, 1])
donor, = p.donors({"occupation": "categorical"}, event=1, seed=12, imputations=50)
base, tilt = p.conditional({"occupation": "categorical", "year": "numeric"},
                           groups={"area": .5}, event=1, seed=12, imputations=50,
                           sensitivity_log_odds=-.5)
options = dict(estimand="Event share across eligible societies", event=1, cluster="area")
estimates = [analyze(s, **options) for s in
             (p.complete_case(), p.weighted(by=["area"]), donor, base, tilt)]
span = attainable(estimates[0], assumptions="Each eligible gap can take either category")
```

Each row has a unique string `unit_id`, `target` (null for missing) and predictors. A supplied `status` column distinguishes observed and missing from inapplicable, excluded, conflict, unresolved or unpaired records. Declare levels in order for ordinal measurements. Numeric means use no event. Fixed bounds on a continuous outcome require `limits`.

The observed mean describes recorded societies. Inverse response weights use observed fractions by stratum or supplied chances, assuming positive support and adequate adjustment for recording. [Donor draws](imputation.md) preserve cell structure. In training-ranked searches keep indispensable restrictions in `required_predictors`. Predictor selection is repeated in each validation fold. Masked accuracy alone cannot establish the behavior of unobserved outcomes.

The conditional model uses a Gaussian regression for numeric outcomes and categorical or proportional-odds regression for discrete outcomes. It retains missing predictor patterns, supports group coefficients with stated prior scales, squares and interactions. Discrete posterior sampling uses importance resampling. Inspect proposal concentration, effective count and sensitivity to priors. Joint support is the default. Marginal checks permit extrapolation. Paired changes in log odds or numeric location are assumptions. No change is informative if the event cannot vary.

The same original is completed once before expansion to keyed `members`. Set `weight` and `cluster` separately. For contrasts use `difference=(field, positive, reference)`, optional strata and standard masses, or regression terms and contrast coefficients. Pool link-scale estimates before exponentiating. Scalar pooling requires compatible repeated completions and valid within-set variances. A failed set, missing variance and lack of support have distinct outcomes. Explicit partial estimates apply only to the supported population. Bounds concern the fixed frame and are independent of sampling intervals. Use `calibration.calibration` with truth and summary pairs from all scheduled repetitions, including failures.

Linear and logistic regressions use centered, scaled predictors and an orthogonal basis internally. The same change of coordinates is applied to the requested coefficient contrast, including its intercept contribution. The estimate and its variance refer to the user's original units. A rank-deficient design has no estimate.

For logistic contrasts the implementation checks complete and quasi-complete separation, solves the weighted score equations with their analytic derivative and checks the remaining correction on the linear predictor scale. It reports the cluster sandwich variance on the link scale. If aggregation within groups cancels all influence up to floating-point precision, a finite point estimate can remain usable but its interval is unavailable. This can occur when standardization strata are also used as the variance clusters. Reconsider what is sampled and which groups can vary independently before interpreting an interval.

### Crossed dependence

For a single cluster field, one original must stay together. With `cluster=("language", "society")` the two columns address dependence along either dimension. [Score aggregation and limits](dependence.md#score-aggregation) apply to each completed estimate before pooling. The original response must remain together along at least one dimension. When estimating response rates, adjustments are defined on originals. Both labels must then be unambiguous per original. Failures retain a finite point if available and give `point_only` with the specific problem on the affected set. Crossed clusters do not adjust for spatial correlation across groups or a mechanism producing missing records.

## Method references

Crossed score aggregation follows [Cameron, Gelbach & Miller (2011)](https://doi.org/10.1198/jbes.2010.07136).

- [Observation weighting](https://doi.org/10.1177/0962280210395740)
- [Posterior simulation and prediction](https://sites.stat.columbia.edu/gelman/book/)
- [Delta sensitivity analysis](https://doi.org/10.1093/aje/kww107)
- [Finite-sample pooling](https://doi.org/10.1093/biomet/86.4.948)
- [Simulation performance and Monte Carlo uncertainty](https://doi.org/10.1002/sim.8086)

## Checking inference against known outcomes

Use `paired_calibration([(truth, baseline.summary, alternative.summary), ...], estimand=...)` from `research_methods.calibration`. Each triple must come from one replication with the same population, missingness realization, parameter and scale. Use the generating parameter to evaluate a sampling interval for that parameter. Check the known finite roster separately against its attainable range. For a log-odds fit, pass truth on the log scale.

Each arm retains attempts, restricted results, failures and missing intervals. Conditional coverage uses issued intervals. The fraction both delivered and covering divides by all attempts. Paired changes in absolute error, coverage and width use only replicates where both procedures return the relevant quantity. Inspect their denominators and Monte Carlo standard errors. A point estimate closer to truth does not validate its interval. A partial estimate from `allow_partial=True` with unsupported units is excluded from full-target calibration. Explicitly construct a new population and matching truth to evaluate the restricted target.

### Uncertain applicability

For a categorical outcome, model the original substantive categories including any recorded code for an inapplicable rule. Administrative missing markers are never outcome levels. In `analyze`, supply `event=[...]` for one or more original event codes and `inapplicable=[...]` for recorded outcomes outside that question. Classify the value after each draw and recalculate every comparison denominator. Inspect `analysis.denominator_keys(i)` for the contributing originals and `analysis.sets[i].counts` for the weighted and unweighted counts per side. A draw with an empty required denominator remains a failure. Summarize the repeated estimates on their analysis scale, not as a ratio of pooled counts.

The sampling design retains the response frame. An observed inapplicable unit is a respondent with zero direct influence on the conditional comparison. Estimated response rates still count it as observed. Compare assumptions using the same random draws. A shifted or tilted scenario records changes by original unit and affected repetitions under `details["changed_draws"]`. This is a simulation diagnostic, not a new observation. For bounds with unknown eligibility use `Population.event_bounds` and [identification](sensitivity.md).
