# Planning source checks

Start from a fully enumerated [feasible set](sensitivity.md) with a named target, original record locations and declared restrictions. A check is a source action that could resolve one or more shared facts. Name its evidence access, community of interest and cost in comparable units.

```python
from research_methods.verification import Check, Finding, Verification

state = Verification(domain)
first = Check("grammar", ("a",), cost=2)
second = Check("speaker notes", ("b",), cost=1)
single = state.assess(first)
joint = state.assess(first, second, threshold=0)
later = state.revise(Finding("edition and page", "uncertain", "Variant not established"))
```

Gain is the reduction of the feasible width conditional on a successful, conclusive check. The minimum over joint answers is guaranteed only in that sense. A failed retrieval can give zero. Shared answers are partitioned together. Compare singleton and joint results directly. Do not add singleton gains. Undefined cases preclude a guaranteed width reduction. A sampled search cannot certify the worst case. Use `explanation(assignment)` to label competing hypotheses. Only an explicitly named `model` with nonnegative joint `weight(assignment)` defines expected reduction. Possibility counts do not define probabilities.

A finding records the source, assessment and rationale. Only adopted facts condition the new state. The prior state is unchanged. Conflicting readings require adjudication. A scenario is never a new source observation. Apply accepted corrections through the study's evidence workflow and recompute the domain if the frame or measurement changes.

## Method references

- [Manski (2005)](https://doi.org/10.1016/j.ijar.2004.10.006) motivates the identified set. The lookup costs, joint partitions and scoring choices are study-specific.

## Revising a plan

Optionally identify the lookup in a finding with `check=...`. Record the edition, locator, evidence and reason for the decision. `trajectory[0]` describes the initial feasible set. Each later entry is the set after the corresponding finding. A proposal, failed search or conflict leaves that set unchanged. Recompute plans after adoption. If prior assumptions are incompatible with evidence, construct the revised domain separately and retain the original result.

`single_guarantees` recomputes the worst-case gain from each distinct lookup against the **same current** set. `gain_over_best_single` subtracts the best of these gains from the joint guarantee. It is not the expected marginal value of an action. `newly_decisive` counts answer patterns that change an undecided threshold comparison to a definite one. These counts carry no probability or utility weights. Inspect the answer-specific intervals even when width reduction is zero. If the aim is to discriminate explanations, provide an explicit classifier and inspect the remaining labels. Use cost, access and community coverage separately when deciding which lookup to undertake.

Compare `single_guarantees` and `gain_over_best_single` with the total cost of the actions. `newly_decisive` counts answers settling a previously unresolved comparison with the threshold. `explanations_separated` counts answers leaving one explanation when several were possible. Neither count is a probability. A conclusive reading can overturn a tentative prediction. Under unchanged assumptions it cannot reverse a direction already guaranteed by all feasible cases. A genuine contradiction requires revisiting the frame, measurement, evidence or restrictions.
