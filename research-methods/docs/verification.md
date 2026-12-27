# Planning source checks

Supply a named target, original record locations and declared restrictions. Use a [full enumeration](sensitivity.md#identification-with-unfinished-observations) or an [exact ratio calculation](#checks-on-independent-ratio-terms). A check is a source action that could resolve one or more shared facts. Name its evidence access, community of interest and cost in comparable units.

```python
from research_methods.verification import Check, Finding, Verification

state = Verification(domain)
first = Check("grammar", ("a",), cost=2)
second = Check("speaker notes", ("b",), cost=1)
single = state.assess(first)
joint = state.assess(first, second, threshold=0)
later = state.revise(Finding("edition and page", "uncertain", "Variant not established"))
```

Gain is the reduction of the feasible width conditional on a successful, conclusive check. The minimum over joint answers is guaranteed only in that sense. A failed retrieval can give zero. Shared answers are partitioned together. Compare singleton and joint results directly. Do not add singleton gains. Undefined cases preclude a guaranteed width reduction. A sampled search cannot certify the worst case. With a full enumeration, use `explanation(assignment)` to label competing hypotheses. Only an explicitly named `model` with nonnegative joint `weight(assignment)` defines expected reduction. Possibility counts do not define probabilities.

A finding records the source, assessment and rationale. Only adopted facts condition the new state. The prior state is unchanged. Conflicting readings require adjudication. A scenario is never a new source observation. Apply accepted corrections through the study's evidence workflow and recompute the domain if the frame or measurement changes.

## Incomplete or fallible sources

For an enumerated scalar target with a defined value in every surviving configuration, compare **expected squared error** under an explicitly named joint distribution. In the following example the prior gives equal weight to every surviving assignment. The rates are design assumptions.

```python
from research_methods.verification import SourceModel

plan = state.uncertain(model="uniform on feasible assignments", weight=lambda d: 1)
source = SourceModel(first, availability=.8, accuracy=.75)
comparison = plan.assess(source)
if_found = plan.suppose(source, {"a": 1})
if_missing = plan.suppose(source, None)
```

Retrieval is independent of the truth. A reply is a joint answer to all keys. With the given conditional probability it is exactly correct. Otherwise it is uniformly drawn from the other tuples of declared alternatives, including tuples impossible as true assignments. Separate sources must be conditionally independent given the facts. A missing reply consumes the lookup without changing the distribution. Reusing the same named reply twice is invalid.

The estimate is the posterior mean. Risk is the corresponding variance. For possible replies including nonresponse, `expected_reduction` sums their predictive probabilities times the squared movement in the conditional mean. This equals the current variance minus the expected posterior variance. `per_cost` divides by attempted cost when positive. These quantities can help compare one-step choices. They provide neither a worst-case bound nor an optimal adaptive policy. Keep conditional readings in this hypothetical plan. Only independently verified observations may enter the research decision. Compare plausible priors, error rates and availability before recommending a lookup. Correlated sources or outcome-dependent nonresponse require a different likelihood.

## Method references

- [Jackson et al. (2019)](https://doi.org/10.1080/01621459.2018.1562932) develop value-of-information analysis under an explicit loss. Source accuracy, accessibility and the error distribution are study assumptions.
- [Manski (2005)](https://doi.org/10.1016/j.ijar.2004.10.006) motivates the identified set. The lookup costs, joint partitions and scoring choices are study-specific.

## Revising a plan

Optionally identify the lookup in a finding with `check=...`. Record the edition, locator, evidence and reason for the decision. `trajectory[0]` describes the initial feasible set. Each later entry is the set after the corresponding finding. A proposal, failed search or conflict leaves that set unchanged. Recompute plans after adoption. If prior assumptions are incompatible with evidence, construct the revised domain separately and retain the original result.

`single_guarantees` evaluates each lookup against the same current set. `gain_over_best_single` subtracts the best singleton guarantee from the joint guarantee. Compare these values with the total cost. `newly_decisive` counts joint answers settling an unresolved comparison with the threshold. `explanations_separated` counts answers leaving one explanation when several were possible. Inspect the answer-specific intervals and assess cost, access and community coverage separately. Under unchanged assumptions a conclusive reading can overturn a tentative prediction but cannot reverse a direction guaranteed across all feasible cases.

## Checks on independent ratio terms

For exact `ratio_bounds` and [`ratio_difference` results](sensitivity.md#a-difference-of-proportions-on-fixed-groups), `Verification.assess` enumerates only possible answers to the distinct facts addressed by the proposed checks. It recomputes extrema over the remaining choices for each answer. The number of answers still grows multiplicatively with the number of checked facts. This route supports worst-case gains and threshold decisions. Use an explicit full enumeration for probabilities, expected loss or explanation labels. In either representation an inconclusive or unavailable source leaves all remaining possibilities intact.
