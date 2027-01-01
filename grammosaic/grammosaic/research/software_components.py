"""Small, runnable project examples. Discovery never imports or runs project files."""

from typing import NamedTuple

from research_methods.method_references import method_references


class _Example(NamedTuple):
    call: str
    body: str
    diagnostic: str
    references: tuple[str, ...] = ()
    r_source: str = ""
    requires: tuple[str, ...] = ()

    @property
    def language(self):
        return "r" if self.r_source else "python"

    def matches(self, terms):
        names = ("research_methods", self.call, self.body, self.diagnostic, self.r_source)
        text = " ".join((*names, *self.requires, *self.references)).casefold().replace("-", "_")
        return all(
            term == self.language if term in ("python", "r") else term in text for term in terms
        )

    def reading(self):
        if self.r_source:
            start = f'source(Sys.getenv("{self.r_source}"))'
        else:
            module, name = self.call.rsplit(".", 1)
            start = f"from {module} import {name}"
        return {
            "language": self.language,
            "call": self.call,
            "example": start + "\n" + self.body,
            "requires": (
                list(self.requires) if self.r_source or self.requires else ["research-methods"]
            ),
            "diagnostic": self.diagnostic,
            "method_references": method_references(*self.references),
        }


# The examples are small combinations of the installed components. Keep the
# bibliography and descriptions of the supported inferences in research-methods.
_EXAMPLES = (
    _Example(
        "research_methods.descriptive.weighted_distribution",
        'd = weighted_distribution("continuous", [(0, 1), (10, 9)])\n'
        'print(d["weight"], d["numeric"]["mean"], d["numeric"]["median"])',
        "Check the total weight and counting unit. The median uses the inverse weighted "
        "empirical distribution. For ordinal data supply a justified category_order.",
        ("empirical-quantile",),
    ),
    _Example(
        "align_observations",
        'print(align_observations(c(5, 9), c("a", "b"), c("b", "a", "b")))',
        "Align by unique source keys in the requested order. Repeated targets can reuse "
        "a measurement without supplying independent observations.",
        r_source="RESEARCH_METHODS_R",
    ),
    _Example(
        "research_methods.contributions.allocate_contributions",
        'rows = [dict(unit_key=str(i), language=k) for i, k in enumerate("aab")]\n'
        'print(allocate_contributions(rows, unit="language")["members"])',
        "Each language receives one share across its pairings. Use stable original keys. "
        "Check whether the societies represent joint exposures or competing matches.",
        ("unit-weighting",),
    ),
    _Example(
        "research_methods.dependence.inference.ClusterDesign",
        "y = [0, 1, 1, 1]\n"
        "mean = sum(y) / len(y)\n"
        'design = ClusterDesign(["A", "A", "B", "C"])\n'
        "v, df, reason = design.variance([(x - mean) / len(y) for x in y])\n"
        "print(mean, v**0.5 if v is not None else reason, df)",
        "For clustered standard errors of a fixed mean, supply scaled influences. "
        "Check independent groups, concentration and any missing variance reason.",
        ("cluster-variance",),
    ),
    _Example(
        "observation_projection",
        'p <- observation_projection(c("b", "a", "b"), c(.25, 1, .75))\n'
        "print(setNames(as.numeric(p$W %*% c(2, 6, 10)), p$keys))",
        "Joint exposure weights must sum to one per object. Check the output key order "
        "and whether averaging belongs on the predictor or response scale.",
        ("multiple-membership",),
        "RESEARCH_METHODS_R",
        ("Matrix",),
    ),
    _Example(
        "research_methods.feature_support.feature_partitions",
        'rows = [dict(x=0, y=1), dict(x=1), dict(x=None, y=0)]\n'
        'def rule(key):\n'
        '    def exclude(row):\n'
        '        if key not in row: return "no record"\n'
        '        if row[key] is None: return "undetermined"\n'
        '    return exclude\n'
        'p = feature_partitions(rows, features={k: rule(k) for k in ("x", "y")})\n'
        'print(p["common"], p["features"]["x"], p["exclusions"])',
        "Each feature's own sample, common sample and overlapping exclusion reasons "
        "in original row positions. Preserve raw codes and source presence before pivoting. "
        "Test that observations support each arm separately.",
    ),
    _Example(
        "research_methods.robustness.group_contrasts",
        "from research_methods.robustness import compare_compositions, group_deletions\n"
        'rows = [dict(unit_key=str(i), group=g, area=a, weight=1, value=y)\n'
        '        for i, (g, a, y) in enumerate(zip("ABABB", "nnssw", [0, 1, 1, 0, 1]))]\n'
        'c = group_contrasts(rows, strata=["area"], contrast=("A", "B"),\n'
        '    statistic="proportion", category=1)\n'
        'print(c["all"]["estimate"], c["pooled"]["estimate"], c["groups"])\n'
        'print(compare_compositions(c)["symmetric"], group_deletions(c))',
        "Within-group support, direction B minus A. Report counts and missing arms. "
        "Separate omitted strata from standardization and inspect influence by deletion. "
        "For repeated outcomes specify observation identities. These are descriptive checks.",
        ("direct-standardization", "rate-decomposition"),
    ),
    _Example(
        "research_methods.sampling.stratified_draws",
        'rows = [dict(id=str(i), family=f, y=i % 2) for i, f in enumerate("AAAB")]\n'
        's = stratified_draws(rows, unit="id", strata=["family"], quota=1, repeats=4, seed=7,\n'
        '    estimate=lambda ix: sum(rows[i]["y"] for i in ix) / len(ix))\n'
        "print(s.draws)",
        "Equal stratified sampling quotas change representation. Check selected units, "
        "shortfalls and failed estimates before interpreting stability.",
        ("sampling-diversity", "stratified-design"),
    ),
    _Example(
        "research_methods.dependence.phylogeny.bm_branch_basis",
        "from research_methods.dependence.phylogeny import basis_covariance\n"
        'paths = {k: [("root", 0), ("shared", 1), (k, 2)] for k in "ab"}\n'
        'rows = [dict(phylogeny_reference_id="edge:"+k, donor_glottocode=k) for k in "ab"]\n'
        'print(basis_covariance(bm_branch_basis(paths, {"a": 2, "b": 2}, rows)))',
        "For Brownian phylogenetic covariance check the original root, branch lengths, "
        "tip order and reused donor tips. Keep the sparse basis for large trees.",
        ("phylogenetic-bm",),
    ),
    _Example(
        "spherical_spde",
        'g <- spherical_spde(c("a","b"), c(0,0), c(180,-179), mesh_globe=3,\n'
        "    range_km=1000, range_probability=.5, sigma=1, sigma_probability=.05)\n"
        "print(spherical_diagnostics(g, range_km=1000, sigma=1)$pairs)",
        "Spatial mesh check at fixed parameters. Verify coordinates in degrees, distances "
        "in km and resolution sensitivity. Justify the priors separately for the study.",
        ("spde", "matern-prior"),
        "RESEARCH_METHODS_R",
        ("INLA", "fmesher", "Matrix"),
    ),
    _Example(
        "research_methods.holdouts.split_records",
        "from research_methods.holdouts import Holdout\n"
        'rows = [dict(id=i, area=a, y=i % 2) for i, a in enumerate("AABB")]\n'
        'design = Holdout(name="unseen area", blocks=["area"])\n'
        's = split_records(rows, unit="id", target="y", design=design)\n'
        "print(s.partitions, s.ineligible)",
        "Blocked cross-validation holds out whole groups. Audit shared sources and "
        "preprocessing leakage. A split alone gives no predictive score.",
        ("blocked-validation",),
    ),
    _Example(
        "research_methods.holdouts.audit_holdout",
        "from research_methods.holdouts import Holdout\n"
        "from research_data.citations import cited_works\n"
        'rows = [dict(id=1, family="A", works=cited_works("w[12];v")),\n'
        '        dict(id=2, family="B", works=cited_works("w[45]"))]\n'
        'design = Holdout(name="new family and source", blocks=["family"], purge_links=["works"])\n'
        'check = audit_holdout(rows, unit="id", design=design, train=[1], tuning=[], test=[2])\n'
        'print(check["status"], check["train"]["links"]["works"]["shared"])',
        "Audit actual training, tuning and test IDs for leakage. CLDF source locators "
        "differ, but one work crosses families. Scope IDs to the same bibliography. "
        "A consistent roster cannot rule out outcome-informed features.",
        ("blocked-validation", "prediction-leakage", "nested-selection"),
        requires=("research-methods", "research-data"),
    ),
    _Example(
        "research_methods.missing.pool_scalar_estimates",
        "p = pool_scalar_estimates([2.1, 2.5, 2.0], [.2, .3, .2], complete_df=20,\n"
        '    estimand="mean household size across the same eligible societies")\n'
        'print(p["estimate"], p["between_variance"], p["interval"])',
        "Rubin pooling requires proper society imputations, the same estimand and scale "
        "and a valid within-set variance for each estimate. Preserve observed gaps.",
        ("rubin-pooling", "finite-mi-df"),
    ),
    _Example(
        "regression_solver_status",
        'fit <- list(ok=TRUE, mode=list(mode.status=0), warnings="inspect approximation")\n'
        "print(regression_solver_status(regression_numerics(fit)))",
        "Inspect actual R-INLA regression mode, success and warning signals. Missing status "
        "remains unknown. Numerical success alone cannot establish model adequacy.",
        ("inla",),
        "RESEARCH_REGRESSION_R",
    ),
    _Example(
        "loo_scores",
        "set.seed(7)\n"
        "y <- c(a=1, b=0, c=1)\n"
        "p <- rbeta(1024, 1+sum(y), 1+sum(1-y))\n"
        "ll <- sapply(y, function(z) dbinom(z, 1, p, log=TRUE))\n"
        'scores <- loo_scores(ll, y, "language", r_eff=1)\n'
        "print(scores$bad_pareto_k_count)",
        "For predictive LOO check each Pareto k. Here r_eff=1 assumes independent "
        "posterior draws. For MCMC supply chain_id instead and inspect convergence.",
        ("loo", "psis"),
        "RESEARCH_VALIDATION_R",
        ("loo",),
    ),
    _Example(
        "research_methods.comparison.paired_elpd_difference",
        "from research_methods.evaluation import PredictionTask\n"
        't = PredictionTask("event", "binary", "language", "leave_one_out", "sample")\n'
        "def points(a, b):\n"
        "    return [dict(observation_key=i, y=i, elpd_loo=v) for i, v in enumerate([a,b])]\n"
        "d = paired_elpd_difference(points(-1,-2), points(-.5,-1), old_task=t, new_task=t)\n"
        'print(d["elpd_new_minus_old"], d["paired_se"])',
        "Compare paired LOO scores on identical observations, scale and holdouts. "
        "Positive favors new. The SE of the sum assumes independent differences.",
        ("loo",),
    ),
)


def components(query: str = "", *, offset: int = 0, limit: int = 5) -> dict:
    """Search runnable examples, keeping full citations local to the requested page."""
    if offset < 0 or limit < 1:
        raise ValueError("Use a nonnegative offset and a positive page size.")
    terms = query.casefold().replace("-", "_").split()
    matches = [item for item in _EXAMPLES if item.matches(terms)]
    end = offset + min(limit, 5)
    return {
        "scope": "Selected research-methods examples with synthetic data. "
        "Check required packages in the project runtime before use.",
        "total": len(matches),
        "results": [item.reading() for item in matches[offset:end]],
        "next_offset": end if end < len(matches) else None,
    }
