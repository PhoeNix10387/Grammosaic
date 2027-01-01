# Eligibility by feature and the intersection across features

A single pool of candidate records can yield different samples for different features. Define the two sides of the comparison, the candidate rows and the eligibility rule for each feature first. For each feature keep the eligible rows, the common set and the eligible rows dropped from the common set. These last rows reveal which observations changed the estimate. They cannot be recovered from the intersection alone.

`research_methods.feature_support.feature_partitions(rows, *, features, positions=None)` takes ordered records, a data frame or a complete [allocation](sensitivity.md) returned by `allocate_contributions`. Each named rule runs once on each selected row. It returns `None` when eligible and a nonempty reason string otherwise. Read each row without modifying it. Distinguish an absent source row, an undetermined value, an inapplicable feature and an observed category outside the comparison. Truthiness cannot identify missing values. A missing key indicates no source row only under a documented convention. When converting a data frame to records, empty cells become `None`. Preserve source presence separately before conversion.

In this example, a missing key means no source row. Both Boolean values denote observations. The denominator for x includes the row where x is `False`.

```python
from research_methods.feature_support import feature_partitions
from research_methods.robustness import group_contrasts

rows = [
    dict(unit_key="a", group="OV", area="A", x=True, y=False, weight=1),
    dict(unit_key="b", group="VO", area="A", x=False, y=True, weight=1),
    dict(unit_key="c", group="VO", area="B", x=True, weight=1),
    dict(unit_key="d", group="OV", area="B", x=None, y="other", weight=1),
]

def rule(name):
    def exclusion(row):
        if name not in row:
            return "no_source_row"
        if row[name] is None:
            return "undetermined"
        if type(row[name]) is not bool:
            return "outside_comparison"
        return None
    return exclusion

parts = feature_partitions(rows, features={name: rule(name) for name in ("x", "y")})
assert parts["common"] == [0, 1]
assert parts["features"]["x"] == {"eligible": [0, 1, 2], "outside_common": [2]}
assert parts["exclusions"][-1] == {
    "row": 3, "reasons": {"x": "undetermined", "y": "outside_comparison"}
}

def compare(name, positions):
    return group_contrasts(
        [dict(row, value=row.get(name)) for row in rows],
        strata=["area"], positions=positions, contrast=("VO", "OV"),
        statistic="proportion", category=True,
    )

own = compare("x", parts["features"]["x"]["eligible"])
assert own["all"]["estimate"] == 0.5
assert own["pooled"]["estimate"] == 1
assert own["groups"][1]["exclusion_reason"] == "missing_contrast_side"
assert compare("x", parts["features"]["x"]["outside_common"])["all"]["estimate"] is None
assert compare("y", parts["common"])["all"]["estimate"] == -1
```

## Interpretation

- `selected_rows` contains zero-based positions from the original frame, in frame order, after applying `positions`. With an allocation, only rows retained by the allocation are available. Unselected rows do not count as missing.
- `common` is the intersection of all eligible sets. A feature's `outside_common` contains only its eligible rows ruled out by at least one other feature. Each entry in `exclusions` lists all blocking features and reasons for one row. Count combinations once per row to avoid double counting. Recover unit keys, original codes and provenance through these positions.
- Eligibility describes the declared rules. Inspect `observed_event_count` and `observed_units` in `all.groups` for raw numerators and denominators on each side. Check positive-weight units, total weights and observation reuse separately. Area B contributes to the raw contrast but has only VO, so no comparison is possible within B. Check [within-group support, composition and omissions](sensitivity.md#support-within-groups) separately for every feature.
- Several paired rows can share one language. Selecting positions in a previous allocation with `estimate_contrast` or `group_contrasts` preserves the prior weights. Selecting positions before `allocate_contributions` reallocates weights. Describe changes to units, membership, allocation and the target distribution separately.
- Estimates on overlapping samples share observations. Report numerators and denominators for small groups even at 100%. Partitioning alone supplies no interval. Choose a sampling unit and dependence structure before estimating sampling variability through an appropriate [sensitivity analysis or resampling scheme](sensitivity.md).

## From a feature search to a claim

If the difference for x attracted attention after inspecting both x and y, include both in the account of the search. Record when the prediction was made, which features and eligibility rules were tried, and which evidence was reserved for checking it. Reading the same rows on the common set can diagnose a composition effect. Those rows provide no independent confirmation.

For simultaneous inference, identify the family of claims and check whether each test is valid under the sampling design. Correlated features and shared languages can make test statistics dependent. Where false discovery rate control is the goal, justify the dependence assumptions or consider the conservative Benjamini–Yekutieli adjustment for arbitrary dependence. Such an adjustment cannot repair invalid per-feature tests or reconstruct unrecorded selection. Another option is to specify the selected prediction before testing it on genuinely independent evidence.

## Method references

- [Nosek et al. (2018), The preregistration revolution](https://doi.org/10.1073/pnas.1708274114). Timing separates prediction from explanation after inspection. A workbench history alone does not establish formal preregistration.
- [Benjamini & Yekutieli (2001), The control of the false discovery rate in multiple testing under dependency](https://doi.org/10.1214/aos/1013699998). The scope is error control over a defined family under the stated testing assumptions.
