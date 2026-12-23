# Bayesian regression

## Bayesian regression predictors

Use `research_methods.models.bayesian_regression.build_predictors(terms, rows, intercept_prior=..., decomposition=None, family_roots=None)` on the eligible language sample. Each contribution row supplies `language_object_key`, optional `society_object_key`, and `values` keyed by the declared predictors. Supply numeric measurements or original category codes. Each language contributes total weight one. The returned contribution keys, weights, language keys, design columns, constraints, contrasts and resolved scales travel with the matrices. Inspect `issues` before using `design`. Category contrast priors use `CenteredIndexPrior(pairwise_sd=...)` on the linear predictor scale. Outcome mapping, likelihood, identifiability of outcome-specific parameters and response-scale summaries belong to the fit.

The public R helper `family_predictor_basis(family_root, design, columns, term=NULL, intercept=TRUE)` in `dependence/components.R` accepts the family IDs aligned with the design rows, column names and an optional resolved focal term. It returns the ordered families, intercept basis Z and slope basis D for the selected components. The existing BM and spherical spatial components can be used alongside these bases.

The common fitter averages contribution-level predictors on the linear predictor scale, then applies the inverse link once per language. This defines a different estimand from averaging society-specific probabilities under a nonlinear link. The contribution weights describe a language's exposure. They do not quantify uncertainty in a putative match.

### Freeze and fit an outcome

Import `freeze_regression_input`, `BernoulliLogit`, `GaussianIdentity` or `OrdinalLogit` from the same module. Pass a new file path, the outcome declaration, an `outcomes` mapping keyed by language, eligible `rows`, `terms`, and an `intercept_prior` for the Bernoulli or Gaussian intercept. For example, `GaussianIdentity(variable_id="length", unit="mm")` uses the original numeric values. Bernoulli takes a source-code-to-0/1 mapping. Ordinal takes source codes ordered low to high and estimates cutpoints, with logit P(Y ≤ k) = threshold[k] − η. The INLA POM backend requires each declared level to occur. An absent or null language outcome leaves before centering and weighting. An undeclared category raises an error.

Optional `phylogeny` and `language_references` freeze the normalized EDGE branch basis in likelihood order. Optional `spatial` settings (mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role) and `coordinates` freeze the mesh recipe and latitude/longitude in degrees. With society points, key coordinates by (language, society). With language points, key them by language. Relative to its language each eligible contribution receives equal weight by default. The optional `contribution_weights` mapping keyed by (language, society) supplies positive weights that are normalized within each language. This choice affects predictor scaling, fixed design and spatial projection together. A frequency weight for independent observations has a different interpretation. The R reader projects the individual points onto the mesh before combining their spatial basis rows. One response per language enters the likelihood.

Source `dependence/components.R` and `models/bayesian_regression/regression_input.R`. Use `z <- read_regression_input(path)` and `r <- fit_regression_input(z)`. Optional INLA hyperparameter lists supplied at freeze time as `bm_hyper` and `likelihood_hyper` control branch precision and family-specific hyperparameters. Omitting them uses installed INLA defaults; sphere range and variance priors are explicit. Gaussian estimates residual precision unless fixed. For joint posterior inference, map draws of `coef_id` back to declared coefficients via `r$prior_mean + r$coefficient_transform %*% draw`. Read the Gaussian mean, Bernoulli event probability or ordered category probabilities on the appropriate response scale.

For ordinal outcomes the cutpoints set the location. The fixed-design rank and contrast diagnostics use differences between language rows after averaging contributions and applying the coefficient constraints. A shift shared by every language cannot be distinguished from shifting all cutpoints. These diagnostics describe information in the observed design alone, before any external constraints on the cutpoints. The stored predictor matrix and the prior retain their declared scales.

Supplying `family_roots` labels the language rows and supports a requested within/between decomposition of a fixed predictor. The common `fit_regression_input` includes the fixed design and only declared additional components. To estimate independent varying intercepts and/or a varying term, pass `family_effects=FamilyEffects(intercept=DeviationScale(sigma=1,tail=.05), slope_variable="X", slope=DeviationScale(sigma=.5))` and aligned roots at freeze time. With a tail probability, the PC prior places this probability above the given SD. Omitting the tail fixes that SD. The slope scale is the SD per resolved continuous increment or of a category pair difference under an orthonormal centered basis. For a decomposed focal term, the slope applies to its within-family component. Inspect within-family support and heterogeneity information before interpreting variation. A proper prior can yield finite predictions in groups with no empirical slope contrast.

### 比较依赖假设和拟合状态

对两份实际冻结文件解析后的字典调用 `compare_regression_inputs(before, after)`，可查各自增加、退出或编码改变的结局，贡献身份与权重变化，及模型设置差异。设计列不同时不按位置比较设计行。相同的输入也能计算不同的事件、参照和标准化目标，解释前须另核对这些条件。

同一问题比较不同相关结构时，先固定观察对象、预测项、参照、事件编码和平均预测所覆盖的对象。若只有部分对象有直接树叶，先在这部分对象上比较，补枝或借用其他参照后扩大的样本单列。可用[结构重合诊断](dependence.md#谱系和空间结构重合时)描述给定空间尺度下的协方差几何。

`fit_regression_input` 和 `regression_joint_draws` 的 `numerics` 保留 INLA 的 `solver_ok`、`mode_status` 和 `warnings`。状态码取自求解器给出的 `mode.status`，缺报或两处相互矛盾时按未知处理。数值成功也需要报告哪些观测支撑结论、近似方法和有限抽取误差。区间端点接近零时，检查增大抽取数或改变合理先验后的结果。失败的模型保留失败原因。

## Multiple contributions to one outcome

Use `research_methods.contributions.Contributions.align(keys, weights=...)`, with a sequence of unique (unit, source) pairs and optional relative weight mapping. The matrix of predictors supplied to `expectations` and `log_likelihood` has one row per draw and one column per source pair. Returned columns follow `axis.units`. Observed outcomes for scoring are keyed by unit. Supported families are `bernoulli`, `gaussian` and `ordinal`. Gaussian density needs `sigma`. Ordered expectations need `thresholds` and ordered likelihoods also need the sequence of `levels`.

- Under `joint_exposure`, the unit experiences the combination of contributions. Average the linear predictors, then apply the response function. The common R fit uses this interpretation.
- Under `exclusive_candidates`, each unit has a single unknown source. Compute the weighted mixture of the candidate response distributions. Use this likelihood during estimation, including the specified mapping uncertainty. Averaging predictions from a joint-exposure fit alone cannot turn it into a mixture fit.
- Equal likelihood weights for candidate links require substantive justification. These computations assume weights given externally. Where several language assignments are constrained together, express the uncertainty over joint assignments. Marginal weights alone cannot reconstruct a joint mapping.

For independent use, `within_between(values, groups, weights=...)` returns the centered group means, deviations, grand mean and group means of the supplied units. It decomposes the actual unit rows. Project multi-source predictors to language units first if the comparison concerns languages.

### 来源观测和计数的分离

等分同一语言的几行只规定描述性计数。把多处社会暴露同时纳入模型，需要独立说明共同归属和组合尺度的依据，可参考 [Tranmer 等（2014）](https://doi.org/10.1111/rssa.12021)。例如两处线性预测值为 −1 和 3 时，先取均值再作逻辑变换得到 0.731。若恰有一处为真且两者各有一半机会，先分别作变换再取均值得到 0.611。第二种解释还改变拟合的似然。相关候选的联合不确定性应从完整配法传递至估计，参见 [Sadinle（2018）](https://doi.org/10.1214/18-AOAS1178)。二者都不能从行权重推出。回归冻结输入记录实际进入的预测行与语言观测数、组合尺度及可选的 `exposure_basis`。缺少依据时，该模型只描述假设下的计算。

有原始材料支持的社群、变体或时期使用 `ScopedObservation(origin, language, scope, works)`。每项原始观测只占一行。相同范围的记载先核对是否重复。把连续量或分类指示列按相同顺序交给 `scoped_components(records, values, comparability=..., weights=...)`。未确认测量可比时只返回重复群体和共同文献。可比时返回组内偏差、相对总均值的组间差异以及两层是否实际有变异，参见 [van de Pol 与 Wright（2009）](https://doi.org/10.1016/j.anbehav.2008.11.006)。权重作用在原始观测上，默认各计一次。只有一个语言组时无语言间对照。共用来源可能造成的依赖仍须在估计或不确定性分析中处理。

## Joint draws and response profiles

Use `d <- regression_joint_draws(r, n=1000L, seed=1L)` for one reusable set of draws. Save it with `saveRDS`. The rows of `eta`, `beta`, optional `family_slope`, Gaussian `sigma` and ordinal `thresholds` share the draw order. The observation axis follows `language_keys`. A fixed Gaussian precision uses the explicitly declared log precision. `regression_profile_eta(d, X)` recomputes the predictor for the indicated fixed-design profile, including changes in any varying slope. This is conditional prediction for the original language coordinates. A prediction for a new family requires its own model and integration over unknown effects.

### Summarize fitted outcomes and paired profile differences

`regression_responses(r, profiles=list(observed=NULL), reference=NULL, n=1000L, seed=1L)` summarizes the mean response across the fitted languages from joint INLA posterior draws. Pass the saved joint draw object in place of the fit to reuse the same draws. Use a named list of replacement fixed-design matrices for comparisons. Keep the exact axes of `r$observed_design`, the original units after their declared scaling, and valid joint coding of category indicators. For each draw, the function retains the fitted dependence effects. It averages event probabilities, Gaussian conditional means, or each ordered category probability across languages. Supply a profile name as the reference to obtain within-draw differences. The returned tables use posterior medians and 95% equal-tail credible intervals. Probabilities and probability differences are fractions in the methods package. Marginal posterior medians of different category probabilities may sum to a value slightly different from one.

Use `regression_profile(z, variable, value)` on the frozen R input to change a category code or an original-unit continuous measurement. For a decomposed continuous predictor, supply `layer="within"` or `layer="between"` and a deviation in original units. These are controlled changes of one coordinate holding the other layer fixed. A decomposed category requires an explicit composition profile. A layer with zero observed variation does not support a curve. Check support for the full contrast before interpreting any profile. `standardized_draws` retains the paired values by draw, profile and outcome component.

For linear predictor contrasts use `research_methods.models.bayesian_regression.decomposition_results.derive_decomposition(design, term, coefficient_draws, design_columns=...)` with family decomposition metadata, the resolved term, a mapping of names to aligned coefficient draws, and the complete design columns. The within effect, between effect and paired difference retain both focal variation and identification in the full fixed design. The unit is the declared linear predictor. On a logit scale form odds ratios draw by draw before summarizing.

`regression_log_likelihood(d)` uses the aligned observations and posterior draws to compute one log likelihood per draw and language. For ordered outcomes it uses differences between successive cumulative probabilities in log space. For Gaussian outcomes the density uses the residual SD from the same draw. See [prediction](prediction.md) for evaluation, and [Bernoulli checks](bernoulli.md) for event-specific summaries.

## Method references

The outcome family and link define how a linear predictor maps to the response mean for the Gaussian identity and Bernoulli logit cases. [Nelder & Wedderburn (1972)](https://doi.org/10.2307/2344614).

The common fitter uses integrated nested Laplace approximations. The ordinal family assumes proportional odds. The sign and response coding used by the implementation are defined above. [Rue, Martino & Chopin (2009)](https://doi.org/10.1111/j.1467-9868.2008.00700.x), [McCullagh (1980)](https://doi.org/10.1111/j.2517-6161.1980.tb01109.x).

For within- and between-family effects, group centering gives the two comparisons distinct interpretations. [van de Pol & Wright (2009)](https://doi.org/10.1016/j.anbehav.2008.11.006). For sources on optional tree and spatial components, see [dependence structures](dependence.md#method-references).
