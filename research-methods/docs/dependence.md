# Dependence structures

## Phylogeny, space and observation mapping

In Python, `research_methods.dependence.phylogeny.bm_branch_basis(paths, depths, frame)` constructs a Brownian-motion basis from supplied tree paths and depths. In the same module, `foundation_bm_branch_basis(phylogeny, frame)` uses saved phylogenetic data. Both retain the fixed global root and original branch lengths with unit marginal variance normalization.

For R, source the packaged `dependence/components.R`. Inside Grammosaic use `source(Sys.getenv("RESEARCH_METHODS_R"))`.

- `spherical_spde(row_keys, latitude, longitude, mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role=NULL)` takes coordinates in degrees and a distance prior in kilometres. It returns the mesh, SPDE, sparse projection matrix, original row keys and supplied coordinate role. Multiple observations may share a location. Use `project_spherical_points(mesh, latitude, longitude)` to reuse a mesh.
- `align_observations(B, source_keys, target_keys)` reorders or repeats rows of a saved basis. Keep its key table with the Matrix Market file, which stores matrix entries without observation identities.
- `observation_projection(object_keys, weights)` maps contribution rows to observations. It returns a sparse weight matrix, sorted object keys, the object index for each row and the first row for each object. Use it when the design calls for aggregation with those weights.

## Uncertainty at a fixed target

A description of a fixed set of observed societies can end with its counts and denominator. For inference, state which observations or groups would vary in repetitions. Changing a weight can change that target. Altering a sampling variance alone keeps the estimate fixed. Neither treatment establishes how records entered the sample or proves a mechanism.

### Score aggregation

```python
from research_methods.dependence.inference import ClusterDesign, variance_projection

design = ClusterDesign(["l1", "l1", "l2", "l3"], ["s1", "s2", "s2", "s3"])
profile = design.concentration([1, 1, 1, 1])
variance, df, problem = design.variance([0.10, 0.05, -0.05, -0.10])
```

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

### 谱系和空间结构重合时

对已同时指定分支和空间项的冻结输入，可在 R 中运行 `relationship_alignment(z, range_km=2500)`。函数从实际分支载荷、球面网格约束和地点到语言的投影计算两种协方差。这里的距离是人为指定的空间尺度，宜检查多个可辩护的尺度。它不是拟合出的传播距离。两个社会作为同一语言的贡献时，先把地点投影到语言，不能把它们当作两门语言。

记 K 为其中一项在线性预测量上的协方差，R 为正交投影，去掉常数项和固定设计张成的空间。计算 RKR − R tr(RKR) / tr(R)，再取两个所得矩阵的 Frobenius 内积除以各自的范数之积。这样去掉了在当前比较中与各单位等方差、相互独立的结构相同的部分。`relative_norm` 为剩余范数与原范数之比。`cosine` 接近 1 表示两种结构在这些剩余对比中提供相似的协变模式。若剩余维度小于 2，或某项去除后在数值精度内为零，返回原因和缺值。

这是在给定设计、地点、树和尺度下的几何描述。它不使用观测结局，不评估实际方差大小，也不提供组间差异的显著性、因果解释或可辨识性的充分判据。实际分析还须核对直接对照、后验与先验、拟合状态及替代设定。地理相邻不能单独证明语言接触。

## Method references

One-way inference aggregates influence within independent groups. Crossed clustering uses inclusion and exclusion. [Cameron & Miller (2015)](https://doi.org/10.3368/jhr.50.2.317), [Cameron, Gelbach & Miller (2011)](https://doi.org/10.1198/jbes.2010.07136). The finite-sample factors and reference degrees of freedom are working choices.

The great-circle exponential is an admissible correlation on a sphere. The choice of locations, scale and variance belongs to the specific scientific model. [Gneiting (2013)](https://doi.org/10.3150/12-BEJSP06).

A Brownian tree model relates covariance to shared branch history. Global-root scaling, grafting and unit marginal variance in the supplied basis are implementation decisions. [Felsenstein (1985)](https://doi.org/10.1086/284325), [Freckleton (2012)](https://doi.org/10.1111/j.2041-210X.2012.00220.x).

The SPDE links a Matérn field to a sparse mesh representation. PC priors calibrate range and scale by tail probabilities. Mesh resolution, locations and numerical thresholds must be documented for the fitted study. [Lindgren, Rue & Lindström (2011)](https://doi.org/10.1111/j.1467-9868.2011.00777.x), [Simpson et al. (2017)](https://doi.org/10.1214/16-STS576), [Fuglstad et al. (2019)](https://doi.org/10.1080/01621459.2017.1415907).
