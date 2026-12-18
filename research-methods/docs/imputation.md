# Conditional donor multiple imputation

Use `research_methods.multiple_imputation` to estimate an equal-unit mean for a continuous target or the share of a prespecified event for a categorical target. Each input row represents one original unit and contains a unique `unit_id`, a possibly missing `target`, a named `predictors` mapping, and optional `family` and `area` labels. Resolve eligibility, correspondence, scope, duplicated observations and target-derived predictors before fitting. Ordered categories retain their original codes.

## Donors and selection

Supply a kind for each scientifically nominated predictor. Under `selection="prespecified"`, donors must agree on all categorical predictors and on any groups required by `donor_group` (none, family, area or both). Each numeric predictor is split at its lower training median. A recipient needs at least two observed donors in its cell and must fall within the convex hull of their numeric predictors.

Under `selection="training_ranked"`, a seeded internal holdout within the training donor groups compares each single candidate with the group baseline. The loss is absolute error or multiclass Brier score. A candidate receives the baseline loss at units it cannot score. At least two supported scores and an improvement on baseline are required. Ties among improving candidates follow stable name order. When no candidate improves the baseline, the result explicitly records an empty selected set. In that case imputation depends on exchangeability within the specified groups alone. Selection is repeated inside each outer training fold during [masked validation](imputation-validation.md).

## Completions and inference

For each completion the procedure samples one Dirichlet(1,…,1) vector of donor probabilities per cell. Recipients in the same cell draw independently from those shared probabilities. Each draw retains the recipient, donor, new value, scenario and dataset identity. The MAR scenario assumes exchangeability of observed and missing outcomes within cells. A numeric sensitivity shift adds a specified amount in target units to missing values only. Check that the shift respects the plausible range. A categorical log-odds tilt multiplies the event odds by its exponential inside each donor cell. Only cells containing both event states can respond to this tilt. The result identifies the missing units in those cells. Sensitivity scenarios reuse the random seed.

All observed targets contribute to the observed estimate, including units lacking auxiliaries. Completions add only the missing units with donor support. See the exact support lists alongside each denominator. A run with no supported missing units returns the observed estimate and an explicit status without generated datasets.

Each completed estimate carries a variance based on independent units or clusters specified by `variance_cluster`, which defaults to independent original observations. Choose dependence independently of donor matching. Use `required_predictors` to retain scientifically necessary matching conditions throughout training selection. See [comparisons on one population](completion.md) for conditional draws and alternative analyses. With two crossed groupings, connected components linked by either grouping are treated as independent. Within-dataset variances and between-imputation variation enter Rubin's scalar pooling rule, using Barnard–Rubin degrees of freedom. The approximation requires adequate independent groups and an approximately normal estimate on the analysis scale. Missing cluster labels, fewer than two clusters or zero estimated within variance preclude an interval under this implementation. Point estimates remain available. These groupings do not model a continuous spatial field or full phylogenetic covariance.

## Method references

Hot-deck methods use observed donors. Here a Bayesian bootstrap draws shared donor probabilities within each cell. The cell rules, shifts and eligibility decisions are specified above. [Andridge & Little (2010)](https://doi.org/10.1111/j.1751-5823.2010.00103.x), [Rubin (1981)](https://doi.org/10.1214/aos/1176345338).

The missingness assumption, choice of auxiliaries and plausibility of extrapolation need independent justification. Auxiliary features may even recode the target. [Rubin (1976)](https://doi.org/10.1093/biomet/63.3.581), [Sterne et al. (2009)](https://doi.org/10.1136/bmj.b2393), [Graff et al. (2025)](https://doi.org/10.1038/s41597-024-04319-4).

Rubin’s rules combine complete-data estimates and their uncertainties. The interval uses the Barnard–Rubin adjustment when finite complete-data degrees of freedom are supplied. [Rubin (1987)](https://doi.org/10.1002/9780470316696), [Barnard & Rubin (1999)](https://doi.org/10.1093/biomet/86.4.948).

Completed-data variances aggregate score contributions by the independent clusters declared in the analysis. A sensitivity shift for numeric recipients varies an assumption about unobserved outcomes. The categorical donor tilt is defined by this implementation. [Cameron & Miller (2015)](https://doi.org/10.3368/jhr.50.2.317), [Cro et al. (2020)](https://doi.org/10.1002/sim.8569).

For an open-code analysis using chained equations and predictive mean matching, cite the conditional imputation procedure and its matching rule. The bundled donor procedure above matches observed auxiliary cells directly. [White, Royston & Wood (2011)](https://doi.org/10.1002/sim.4067), [Morris, White & Royston (2014)](https://doi.org/10.1186/1471-2288-14-75).
