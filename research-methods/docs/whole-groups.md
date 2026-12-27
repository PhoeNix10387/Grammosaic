# Binary outcomes in wholly unrecorded society groups

Use one row per eligible original society before expanding any language links. Keep language responses unfilled. Determine eligibility first. Use [event bounds](completion.md#uncertain-applicability) if applicability can change. For a fixed roster, even with no observed groups, start with the following calculation.

```python
from research_methods.completion import Population
from research_methods.completion_analysis import analyze
from research_methods.completion_groups import event_frontier, group_scenarios, validate_groups

p = Population.from_rows(rows, kind="binary", levels=[0, 1])
limits = event_frontier(p, event=1, threshold=.5)
observed = p.complete_case()
weighted = p.weighted(by=["region"])
```

With Y recorded events and M gaps among N eligible societies the attainable share runs from Y/N to (Y+M)/N. The observed share uses N−M. The two tipping counts give the minimum additional events to reach or strictly exceed the threshold. Zero means guaranteed and null means impossible. A threshold on the complementary event gives the reverse direction. These bounds allow arbitrary assignments in the gaps. Weighting by the missing group itself gives zero support. Even a supported regional adjustment assumes recording is ignorable within region. If borrowing has no basis, stop with the observed results and bounds.

## Separate scenarios

The [beta-binomial formulation in Jansen & Holling, §2.4](https://doi.org/10.1002/bimj.202200132) relates the mean to within-group correlation. The [Office for National Statistics, Imputation groups](https://www.ons.gov.uk/peoplepopulationandcommunity/populationandmigration/populationestimates/methodologies/itemeditingandimputationprocessforcensus2021englandandwales) illustrates joint borrowing from households of equal size. Neither source establishes that two language families are interchangeable. The study supplies the grouping and the assumptions on which borrowing depends.

Use this example only if groups nest within regions and the study supplies an argument for exchangeability. Check that the fields are independent of the outcome encoding and its availability. The caller declares the society frame and supplies the rationale.

```python
options = dict(group="group", event=1, strata=["region"], seed=93, imputations=50,
               rationale=study_rationale, correlation=.25, sensitivity_log_odds=1)
checks = validate_groups(p, purge_links=["bibliography_ids"], **options)
model, joint, shifted = group_scenarios(p, **options)
individual, = p.donors({"region": "categorical"}, event=1, seed=93, imputations=50)
results = [analyze(s, event=1, cluster="group", estimand="Society share")
           for s in (observed, weighted, individual, model, joint, shifted)]
```

The target here gives each society equal mass, so larger groups contribute more. The observed estimator describes recorded societies directly. The weighted arm uses inverse response fractions by region. Extending either estimate to a wider population requires a recording assumption. A group-weighted estimand requires explicit analysis weights and separate calibration. Independent variance clusters must reflect the actual sampling process.

For a direct difference or a standardized mean, inspect `analysis.sets[i].counts` for each side in each contributing stratum. The `units` count refers to distinct original observations. The `cluster_counts` tuple gives the marginal counts in the declared order, or an empty tuple for independent observations. Counts apply to the denominator in that completion. Multiple links to one society still give a single original. A cell with just one original or one cluster in either declared dimension lacks independent replication. In this case the direct estimate and attainable range remain available, but the ordinary sampling interval is withheld. Variation on the other side alone cannot establish this cell's sampling variance. A separately justified model may borrow information under explicit assumptions and supply its own variance through `fit`. Repeated imputations alone do not supply independent sampling units.

Both group procedures require wholly observed or wholly missing groups among eligible records. Strata are joint and constant within a group. Each arm requires at least two training groups in its support cell. This minimal guard does not establish adequate sample size or exchangeability. Inspect `unsupported`, `details["support"]` and the original keys in each draw. Never adopt a restricted estimate for the full roster.

- The multilevel model assumes exchangeable groups and members within stratum, with noninformative group size. Each stratum has a separate mean μ with uniform prior on 1,001 equal-bin midpoints in (0,1). Given μ, group event probabilities are independent Beta(μκ, (1−μ)κ) with κ=(1−ρ)/ρ. Members are conditionally independent Bernoulli draws. The assumed intraclass correlation ρ is fixed. Vary it explicitly. Each completion draws one posterior μ per stratum using the integrated group likelihood. Within each new group, the next success probability after y events in j members is (μκ+y)/(κ+j). At ρ=0 members are independent given μ. At ρ=1 a group shares one Bernoulli outcome and a mixed training group rules out this model. With unequal sizes the model can extrapolate across sizes under its stated assumption. Include size in strata to restrict borrowing.
- The paired sensitivity scenario adds a specified shift to logit(μ) only for missing groups and uses the same uniforms for the group recursion. Zero shift omits the third arm. Examine `changed_draws` separately from sampling uncertainty.
- The joint donor draws Dirichlet(1,…,1) masses over whole observed groups of the same size in the same stratum once per completion. Each recipient samples one group with replacement and copies a random permutation of its members. This preserves the event count, assumes exchangeable member positions and cannot represent new group profiles. Every copied value retains its donor key. A cell with no outcome variation can give misleadingly little uncertainty.
- The individual donor is a comparator. Its separate draws can destroy common group variation even when downstream analysis clusters correctly.

`validate_groups` evaluates the arms from `group_scenarios`. It excludes original gaps from scoring, withholds each observed group and drops entire training groups sharing any declared source with that group. Supply lists of verified identifiers or omit link fields only when justified. Resolve incomplete linkage before testing. The folds record test, training and removed keys and any unsupported cases. For an estimable group, `share_error` is predicted minus observed share. `share_sd` describes variation of that share across completions. `brier` averages squared errors of the member probabilities estimated from those completions. Accuracy on known groups alone cannot validate transport to missing groups. Keep scenario choices independent of the evaluation folds or repeat selection inside training.

The [public EA011 reconstruction](../../grammosaic/scripts/experiments/sample_evaluation/group_recovery.md) withholds 12 entire families and uses 29 visible families for internal leave-group-out checks. All estimates are saved before the scoring step retrieves the 24 withheld values. The true gaps remain unscored. This is a reproduction on material used during development. Its outer mask checks recovery for a fixed roster. Interval coverage for a generating parameter requires repeated datasets with known truth.

For method attribution use each scenario's `method_references` for its calculation. Cite [structured validation](https://doi.org/10.1111/ecog.02881) and [probability scoring](https://doi.org/10.1198/016214506000001437) for the fold checks and [simulation performance](https://doi.org/10.1002/sim.8086) for the calibration design. See [result references](results.md#method-references-in-python-and-r).

## Stress checks

Run `python tests/check_completion_groups.py` from research-methods in the development environment. The [script](../tests/check_completion_groups.py) checks the known finite share against the bounds and independently recalculates first-draw points and variances from group totals. [Tests](../tests/test_completion_groups.py) check the predictive distribution against beta-function integration, enumerate tipping counts and check source removal.

An independent stratified reproduction of the original individual-donor experiment averages over k successes in 20 observed groups with Binomial(20,.5) masses. For k=4…16 use 64 random permutations and donor seeds per k, otherwise eight. For one and eight identical outcomes per group, complete-case coverage is 95.86% in both cases. Delivered individual-donor coverage falls from 94.23% (MCSE 0.28 percentage points) to 73.80% (0.12). Between-completion variance falls from .00570 to .00074. Matching on the missing group itself cannot supply donors.

The second experiment draws 400 independent frames per design with seeds 7200–7599, 40 independent groups, 20 wholly missing, 30 completions and nominal 95% intervals for the **generating** society share .5. Within each frame every method sees the same mask. The default design has size eight and perfect dependence. The first 20 groups are visible except in the stratified and selective designs.

- One uses singletons. Moderate uses beta-binomial correlation .25. Unequal alternates sizes two and eight.
- Stratified uses two equal strata with risks .25 and .75, observing 15 and five groups respectively. Weighting estimates response rates by stratum. Elsewhere a common rate leaves the point unchanged.
- Selective observes the 20 smallest sums of group outcome and independent standard normal noise. Ignorability fails. The shifted scenario adds one log-odds unit. The simulation gives the model the generating correlation, an optimistic assumption.

For the first moderate frame, holding out each of 20 observed groups gave mean absolute share error .267 for both multilevel and joint donor and Brier losses .272 and .263 respectively. These folds overlap in training. Under selective observation the multilevel model still has substantial negative bias. Changing the shift can reduce bias there and introduce it elsewhere. None of these checks select a preferred scenario.

Values in parentheses are Monte Carlo standard errors. Bias and interval width are in proportion units. Coverage below counts all attempts. Every arm returned all 400 points. Each selective arm lacked one interval (0.25%, MCSE 0.25 percentage points). All other intervals were available. The script also reports conditional coverage and interval availability with their errors.

| Design | Arm | Bias | Width | Delivered coverage |
|---|---|---:|---:|---:|
| one | observed | -0.0016 (0.0059) | 0.4659 (0.0011) | 0.9375 (0.0121) |
| one | weighted | -0.0016 (0.0059) | 0.4445 (0.0010) | 0.9375 (0.0121) |
| one | donor | -0.0014 (0.0060) | 0.4557 (0.0020) | 0.9175 (0.0138) |
| one | multilevel | -0.0019 (0.0057) | 0.4552 (0.0018) | 0.9425 (0.0117) |
| one | group_donor | -0.0007 (0.0060) | 0.4585 (0.0019) | 0.9200 (0.0136) |
| one | multilevel_shift | 0.1055 (0.0052) | 0.4190 (0.0024) | 0.7925 (0.0203) |
| eight | observed | -0.0016 (0.0059) | 0.4659 (0.0011) | 0.9375 (0.0121) |
| eight | weighted | -0.0016 (0.0059) | 0.4445 (0.0010) | 0.9375 (0.0121) |
| eight | donor | -0.0018 (0.0060) | 0.2629 (0.0007) | 0.7025 (0.0229) |
| eight | multilevel | -0.0022 (0.0057) | 0.4533 (0.0018) | 0.9400 (0.0119) |
| eight | group_donor | -0.0021 (0.0060) | 0.4593 (0.0020) | 0.9300 (0.0128) |
| eight | multilevel_shift | 0.1055 (0.0053) | 0.4190 (0.0024) | 0.7850 (0.0206) |
| moderate | observed | -0.0019 (0.0032) | 0.2710 (0.0017) | 0.9600 (0.0098) |
| moderate | weighted | -0.0019 (0.0032) | 0.2585 (0.0016) | 0.9575 (0.0101) |
| moderate | donor | -0.0019 (0.0032) | 0.1949 (0.0007) | 0.8675 (0.0170) |
| moderate | multilevel | -0.0020 (0.0031) | 0.2746 (0.0011) | 0.9750 (0.0078) |
| moderate | group_donor | -0.0024 (0.0032) | 0.2660 (0.0018) | 0.9550 (0.0104) |
| moderate | multilevel_shift | 0.1112 (0.0028) | 0.2561 (0.0012) | 0.6050 (0.0245) |
| stratified | observed | -0.1289 (0.0048) | 0.4538 (0.0015) | 0.8625 (0.0172) |
| stratified | weighted | -0.0073 (0.0056) | 0.4548 (0.0034) | 0.8900 (0.0157) |
| stratified | donor | -0.0070 (0.0056) | 0.2929 (0.0009) | 0.8025 (0.0199) |
| stratified | multilevel | -0.0294 (0.0047) | 0.4692 (0.0023) | 0.9725 (0.0082) |
| stratified | group_donor | -0.0072 (0.0056) | 0.4585 (0.0040) | 0.9050 (0.0147) |
| stratified | multilevel_shift | 0.0539 (0.0043) | 0.4224 (0.0026) | 0.9350 (0.0123) |
| selective | observed | -0.1837 (0.0052) | 0.4336 (0.0022) | 0.6450 (0.0240) |
| selective | weighted | -0.1837 (0.0052) | 0.4136 (0.0021) | 0.6450 (0.0240) |
| selective | donor | -0.1838 (0.0052) | 0.2451 (0.0013) | 0.2875 (0.0227) |
| selective | multilevel | -0.1758 (0.0050) | 0.4272 (0.0025) | 0.6375 (0.0241) |
| selective | group_donor | -0.1836 (0.0053) | 0.4280 (0.0028) | 0.5950 (0.0246) |
| selective | multilevel_shift | -0.0657 (0.0054) | 0.4593 (0.0019) | 0.9225 (0.0134) |
| unequal | observed | -0.0014 (0.0069) | 0.5317 (0.0020) | 0.9025 (0.0149) |
| unequal | weighted | -0.0014 (0.0069) | 0.5072 (0.0019) | 0.9025 (0.0149) |
| unequal | donor | -0.0019 (0.0069) | 0.3089 (0.0011) | 0.7250 (0.0223) |
| unequal | multilevel | -0.0030 (0.0060) | 0.5082 (0.0020) | 0.9525 (0.0106) |
| unequal | group_donor | -0.0011 (0.0069) | 0.5077 (0.0027) | 0.8950 (0.0154) |
| unequal | multilevel_shift | 0.1053 (0.0056) | 0.4729 (0.0027) | 0.8325 (0.0187) |

### Matching evidence to a scenario

Supply a nonnegative integer seed. The tipping calculation compares the same floating-point shares shown in the endpoints. Thus a threshold computed as 5/6 is reached at five events out of six. With ρ=1, a mixed observed group blocks the perfect-dependence assumption in its own stratum when predicting gaps there. A completely observed stratum contributes its original values without a predictive model.

Use the modeled event when presenting the shift or validation. The validation result records typed grouping inputs for the full eligible frame and separately tracks exclusions. Only known groups enter the scoring folds. Keep this result with the frame that generated it. An `attainable` result also retains its frame and the contribution design.

For calibration, pass the intact summary from `analyze` for each replication. The procedure records the analysis and model settings independently of the sampled societies, fitted values and random seed. A mixed set of procedures can still have descriptive simulation statistics but cannot supply scenario-specific coverage evidence. Calibration cannot verify whether a simulated sampling or missingness mechanism is appropriate for a real study. Document these choices separately.

Imported completions and custom fits can be analyzed without supplying a procedure identifier. Attributing simulation results to either requires `analyze(..., procedure_id=...)` on both the study and the replications. Point the identifier to a reproducible version of the entire procedure, including any external generator, callback and fixed settings. For example, use the digest of the saved script and its parameter file, with the data and random seed supplied separately. The caller is responsible for this identification. Changes to the external draw count are also distinguished. Without this information the analysis and simulation statistics remain readable, with no procedure attribution.
