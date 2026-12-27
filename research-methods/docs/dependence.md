# Dependence structures

## Phylogeny, space and observation mapping

In `research_methods.dependence.phylogeny`, `bm_branch_basis(paths, depths, frame)` builds a Brownian-motion factor in observation order. Map each leaf ID to a root-to-leaf sequence of (node label, depth) pairs in `paths` and to its terminal depth in `depths`. Each row of `frame` names a `phylogeny_reference_id` and `donor_glottocode`. An `edge:` reference needs an actual donor leaf. Another reference with a null donor defines a group effect shared by rows with that reference.

A node is identified by its full path prefix. Thus `r/p/m` and `r/q/m` have different terminal increments even if their lengths match. Shared prefixes must agree on depth, labels cannot repeat on a single path, and leaf paths must be distinct with no leaf ancestral to another. Use distinct labels for siblings. The common root and branch lengths remain fixed when selecting observations. Each positive edge loads by the square root of its fraction of the root-to-leaf length, giving unit marginal variance. Reusing a leaf repeats its row without adding an independent branch.

`foundation_bm_branch_basis(phylogeny, frame)` reads saved references with explicit parents and globally unique node IDs. Keep the mapping of each observation to its direct tip, borrowed reference, synthetic branch or separate group. A mapped observation need not have its own measured tip. Use [the same observations across fits](regression.md#what-to-compare-across-fits) when assessing changes in the covariance assumption.

For R, source the packaged `dependence/components.R`. Inside Grammosaic use `source(Sys.getenv("RESEARCH_METHODS_R"))`.

- `spherical_spde(row_keys, latitude, longitude, mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role=NULL)` takes coordinates in degrees and a distance prior in kilometres. It returns the mesh, SPDE, sparse projection matrix, original row keys and supplied coordinate role. Multiple observations may share a location. Use `project_spherical_points(mesh, latitude, longitude)` to reuse a mesh.
- `align_observations(x, source_keys, target_keys)` reorders or repeats rows of a saved basis. Keep its key table with the Matrix Market file, which stores matrix entries without observation identities.
- `observation_projection(object_keys, weights)` maps contribution rows to observations. It returns a sparse weight matrix, sorted object keys, the object index for each row and the first row for each object. Supply nonnegative weights summing to one within each object.

## Check spatial resolution at the analysis sites

```r
g <- spherical_spde(ids, latitude, longitude, mesh_globe=12,
                    range_km=2500, range_probability=.5, sigma=1.5,
                    sigma_probability=.1, point_role="language")
check <- spherical_diagnostics(g, range_km=1000, sigma=1)
summary(check$sites$variance)
near <- subset(check$pairs, distance_km >= 750 & distance_km <= 1250)
summary(near$correlation)
```

The example evaluates one conditional range and nominal field SD. The PC prior in the mesh recipe remains unchanged. For precision Q, constraints H, projection A and K = Q⁻¹, the site covariance is A[K − KHᵀ(HKHᵀ)⁻¹HK]Aᵀ. Sparse solves evaluate it in blocks. `sites` preserves input keys and coordinates. The default `pairs` table gives great-circle distances, covariance and correlation for every unordered pair. Its size grows quadratically. For selected pairs pass a two-column matrix of position keys as `pairs`. Repeated positions retain their distinct keys.

With a frozen regression use `spherical_diagnostics(z$spatial, range_km, sigma)`. Its integer row keys index `z$contribution_keys`. Supply one complete numeric latitude and longitude pair per contribution. Diagnostics check the projection row names against the keys and the projection weights against the coordinates on the same mesh. For several points per response, the fitted field uses the weighted projection `z$W %*% z$spatial$A`. Apply those same weights to both axes of the site covariance for a response-level comparison. Distances here are between the actual supplied points.

Keep the locations, weights, design, constraints, range and SD fixed while refining the mesh. Compare variances and correlations at relevant separations, including short distances. Repeat the study contrast, interval and predictions on the same units, checking simulation error against the precision needed for interpretation. Varying the range or coordinate role is a separate sensitivity analysis. A single fine mesh or a small change in one estimate cannot establish convergence for other quantities.

## Uncertainty at a fixed target

A description of a fixed set of observed societies can end with its counts and denominator. For inference, state which observations or groups would vary in repetitions. Changing a weight can change that target. Altering a sampling variance alone keeps the estimate fixed. Neither treatment establishes how records entered the sample or proves a mechanism.

### Score aggregation

```python
from research_methods.dependence.inference import ClusterDesign, variance_projection

design = ClusterDesign(["l1", "l1", "l2", "l3"], ["s1", "s2", "s2", "s3"])
profile = design.concentration([1, 1, 1, 1])
variance, df, problem = design.variance([0.10, 0.05, -0.05, -0.10])
```

Cluster identities follow the [scalar code rules](measurements.md). Each component of a tuple keeps its type, including at intersections of crossed partitions. For example, `ClusterDesign([1, True, 1.0, "1"]).counts` is `(4,)`. The same rule applies to grouping labels in `variance_projection` and to original observations in checks of contrast support. Keep mixed codes in sequences or object arrays.

Give one or two grouping vectors in observation order. A composite label such as `(region, language)` defines one partition. Each component must be known. Blank or non-finite members of a composite label cannot form a cluster. Missing group information leaves a computable point estimate in `completion_analysis.analyze` without a cluster interval. Two separate vectors specify two crossed dimensions. For a weighted mean the scalar influence of row i is its fraction of total weight times its deviation from that mean. For a mean contrast use signed, separately normalized contributions around the respective group means. For an estimated response weight or coefficient use the appropriate estimator's influence, including nuisance estimation. Raw responses are not scores. When available use [analyze](completion.md) to derive these contributions directly.

For each partition, sum scores within its groups. Multiply the sum of squared group totals by G/(G−1). With two crossed dimensions, add their two terms and subtract the intersection term once, with its own G. A pair ID alone clusters only the intersection. The t reference with minimum marginal group count minus one degrees of freedom is a working approximation. Small numbers of independent groups, highly concentrated mass, or dependence across labels can make it unreliable. Fewer than two groups in a dimension or nonpositive variance gives a reason and no variance. `variances(X)` accepts rows by repetitions, returning NaN for those columns. Do not replace them with zero, try narrower groups until an interval appears, or silently drop them in coverage calculations.

`concentration(mass)` returns counts, positive-mass counts, the largest share and the sum of squared shares of nonnegative mass for each dimension and then the intersection. The default is row counts. These diagnostics are neither degrees of freedom nor a count of independent languages. Inspect contrast support on both sides. When two rows carry the same original response, account for it even if the associated language or society changes. Clustering by family and area allows dependence within those labels. Shared deep branch history and geographically close observations across a boundary need not obey such partitions.

### Sensitivity to shared variation

```python
members = {"a": 0.5, "b": 0.5}
terms = {"language": (0.2, {"a": "l1", "b": "l1"})}
points = {"a": (16.0, -7.0), "b": (16.0, -8.0)}
reading = variance_projection(members, independent=0.5, grouped=terms,
                              spatial=(0.3, 1000.0, points))
```

`coefficients` maps each stable contribution ID to a fixed, possibly signed coefficient. For a weighted mean use normalized weights. The component variances are supplied assumptions on the outcome scale, in squared outcome units. Each achieves the stated marginal variance for every row. Components are additive and mutually independent. The projected variance of the linear statistic with coefficient vector a is aᵀΣa.

- `independent` supplies the diagonal contribution. `grouped` maps distinct term names to (variance, labels by ID). A shared group has the same random effect in all its rows.
- `phylogeny=(variance, ordered_keys, basis)` uses the normalized branch loadings above. Keys give the exact order of the basis rows. The calculation squares the norm of the transposed factor times a. Preserve the actual root and state any donor or grouping assumptions.
- `spatial=(variance, scale_km, coordinates)` expects latitude and longitude by ID in degrees. Correlation is exp(−d/scale) for great-circle distance d in km, with mean Earth radius 6,371.0088 km. A common point shares this effect completely. The exponential correlation and its e-folding scale are distinct from a fitted SPDE and its range parameter.

Read `terms`, `variance`, `diagonal_only` and `ratio` together. The denominator of the ratio removes covariance while preserving marginal variances. Shared variation may cancel in a difference. Vary plausible components and scales, including zero, before attributing sensitivity. Positive total marginal variance is required. The function does not fit components, account for estimating coefficients or return a calibrated interval. A latent Gaussian variance cannot be plugged in as a binary response variance. Use a joint generative model for that transformation.

### Overlap of tree and spatial covariance

For a [frozen regression](regression.md#freeze-and-fit-an-outcome) with both terms, `relationship_alignment(z, range_km=2500)` compares the tree and constrained spatial covariances in language order. The spatial term uses the weighted projection `z$spatial$language_A`. Several contribution locations for one response still give one language row. Repeat at plausible ranges. The supplied distance is a scenario setting.

For each linear-predictor covariance K, let R project off the intercept and fixed design. The comparison removes the pattern of independent equal-variance noise within that residual subspace, leaving RKR − R tr(RKR) / tr(R). `relative_norm` gives each residual matrix's Frobenius norm relative to its original covariance. `cosine` is their Frobenius inner product divided by the product of the residual norms. A value near one indicates similar patterns in the remaining contrasts. Fewer than two residual dimensions or a numerically vanishing residual pattern gives a reason and no cosine.

This diagnostic uses no observed outcomes. It cannot establish effect magnitudes, identifiability, significance or language contact. Check direct contrasts, priors and posteriors, numerical diagnostics and alternative specifications separately.

## Method references

One-way inference aggregates influence within independent groups. Crossed clustering uses inclusion and exclusion. [Cameron & Miller (2015)](https://doi.org/10.3368/jhr.50.2.317), [Cameron, Gelbach & Miller (2011)](https://doi.org/10.1198/jbes.2010.07136). The finite-sample factors and reference degrees of freedom are working choices.

The great-circle exponential is an admissible correlation on a sphere. The choice of locations, scale and variance belongs to the specific scientific model. [Gneiting (2013)](https://doi.org/10.3150/12-BEJSP06).

A Brownian tree model relates covariance to shared branch history. Global-root scaling, grafting and unit marginal variance in the supplied basis are implementation decisions. [Felsenstein (1985)](https://doi.org/10.1086/284325), [Freckleton (2012)](https://doi.org/10.1111/j.2041-210X.2012.00220.x).

The SPDE links a Matérn field to a sparse mesh representation. PC priors calibrate range and scale by tail probabilities. Mesh resolution, locations and numerical thresholds must be documented for the fitted study. [Lindgren, Rue & Lindström (2011)](https://doi.org/10.1111/j.1467-9868.2011.00777.x), [Simpson et al. (2017)](https://doi.org/10.1214/16-STS576), [Fuglstad et al. (2019)](https://doi.org/10.1080/01621459.2017.1415907).

In [R-INLA, Arguments](https://www.r-inla.org/learnmore/docs/reference/inla.spde2.pcmatern.html), `prior.range` sets Pr(ρ < ρ₀) and `prior.sigma` sets Pr(σ > σ₀). Specify the range threshold in mesh units. The spherical routines convert kilometres to radians on a unit sphere. Justify both tail probabilities, the thresholds and the projection of multiple locations to one response for each analysis.

For a linguistic comparison of local and regional scales, read “Building random effects” in [Shcherbakova et al. (2023)](https://doi.org/10.1126/sciadv.adf7704) together with the [2024 erratum](https://doi.org/10.1126/sciadv.adn6113). “Data changes” distinguishes samples after correcting missing speaker counts. “Methodological changes” explains the switch to great-circle distances, including across the antimeridian. The [authors’ setup, lines 4–6](https://github.com/OlenaShcherbakova/Sociodemographic_factors_complexity/blob/3abede874ed1ad57751ca01f7e0094a7df159675/set_up_inla.R#L4-L6) fixes κ at 1 and uses φ values of 1.25 and 17. These choices do not establish a range threshold in kilometres for the spherical SPDE.
