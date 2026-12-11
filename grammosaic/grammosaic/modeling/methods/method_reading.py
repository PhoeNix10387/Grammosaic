"""Readable meaning of the current method, with only explicitly supplied choices.

This is a domain read: it neither completes a draft nor constructs or fits a model.
Callers validate saved definitions at their existing boundary before passing their JSON.
"""

from copy import deepcopy
from typing import Literal

from pydantic import JsonValue
from research_methods.method_references import method_references

from .additive_contracts import CONTRACT, OBSERVATION_MODEL


def comparison_design(definition):
    """Scientific scope declared by an additive plan (or its frozen specification)."""
    if not definition:
        return {}
    scope = {}
    parameters = definition.get("parameters") or {}
    if parameters.get("spatial") is not None:
        scope["spatial_reference"] = "Geographic proximity of the contributing societies at their adopted locations."
    if parameters.get("phylogeny") is not None:
        scope["phylogenetic_reference"] = "Shared ancestry of the observed languages."
    family = definition.get("family_heterogeneity") or {}
    if family.get("intercept_prior") is not None:
        scope["family_intercept"] = "Baseline outcome levels may differ across language families."
    decomposition = definition.get("family_decomposition")
    if decomposition:
        scope["separate_within_between"] = {
            "predictor": decomposition["focal_variable_id"],
            "within": "Comparison relative to that language family's predictor composition or mean.",
            "between": "Comparison of predictor composition or means across families.",
        }
    elif "family_decomposition" in definition and (family or parameters.get("phylogeny") is not None):
        scope["predictor_scope"] = "No explicit within/between-family split. Accounting for relatedness alone does not isolate a within-family association."
    return scope


def method_reading(
    definition: dict[str, JsonValue] | None = None,
    *,
    values_source: Literal["saved_definition", "starting_values"] = "saved_definition",
) -> dict[str, JsonValue]:
    """Describe the method and supplied values without inferring unsaved choices."""
    supplied = deepcopy(definition) if definition is not None else {}
    parameters = supplied.get("parameters") or {}
    parameter_meanings = {
        "phylogeny": (
            "固定 EDGE 原全局根、原枝长、逐叶单位方差 BM 的 PC 尺度先验；null 表示不纳入。"
        ),
        "spatial": "社会采用点球面 SPDE 的范围与尺度 PC 先验及网格分辨率；null 表示不纳入。",
    }
    pc_priors = []
    for component, symbol, threshold, probability, tail in (
        ("phylogeny", "sigma_g", "phylogeny.sigma", "phylogeny.probability", "upper"),
        ("society_spatial_field", "sigma_f", "spatial.sigma", "spatial.sigma_probability", "upper"),
        ("spatial_range", "rho_km", "spatial.range_km", "spatial.range_probability", "lower"),
    ):
        block = parameters.get("phylogeny" if component == "phylogeny" else "spatial")
        if block is None:
            continue
        bound = block.get("range_km" if component == "spatial_range" else "sigma")
        mass = block.get(
            "range_probability"
            if component == "spatial_range"
            else "probability"
            if component == "phylogeny"
            else "sigma_probability"
        )
        operator = ">" if tail == "upper" else "<"
        pc_priors.append(
            dict(
                component=component,
                tail=tail,
                threshold=bound,
                probability=mass,
                definition=f"P({symbol} {operator} {threshold}) = {probability}",
                adopted_statement=(
                    f"P({symbol} {operator} {bound}) = {mass}"
                    if bound is not None and mass is not None
                    else None
                ),
            )
        )
    family = supplied.get("family_heterogeneity") or {}
    decomposition = supplied.get("family_decomposition")
    enabled = {
        "phylogeny": parameters.get("phylogeny") is not None,
        "spatial": parameters.get("spatial") is not None,
        "family_intercept": family.get("intercept_prior") is not None,
        "family_coefficient": family.get("coefficient") is not None,
        "family_decomposition": decomposition is not None,
    }
    actual_predictor = (
        "eta_ls = alpha"
        + (" + sum_h u_h[X_h,ls] + sum_j beta_j*z_j,ls" if supplied.get("terms") else "")
        + (" + g_l" if enabled["phylogeny"] else "")
        + (" + f(q_s)" if enabled["spatial"] else "")
        + (" + a_family(l)" if enabled["family_intercept"] else "")
        + (" + d_family(l)(X_focal,ls)" if enabled["family_coefficient"] else "")
    )
    reading = {
        "analysis_contract": CONTRACT,
        "method_references": method_references(
            "glm-link", "inla",
            *(["phylogenetic-bm", "phylogenetic-covariance", "pc-prior"] if enabled["phylogeny"] else []),
            *(["spde", "matern-prior"] if enabled["spatial"] else []),
            *(["within-between"] if decomposition is not None else []),
        ),
        **({"comparison_design": comparison_design(supplied)} if supplied and values_source == "saved_definition" else {}),
        "observation_model": OBSERVATION_MODEL,
        "values_source": values_source if definition is not None else "method_only",
        "values_meaning": (
            "公布的起始值；只有明确保存到某份方案后，才是该方案的采用值。"
            if definition is not None and values_source == "starting_values"
            else "仅解释所给保存定义中的值；null或缺项仍是未设置，不从起始配置补齐。"
            if definition is not None
            else "仅提供现行方法含义；没有给定方案采用值或起始数值。"
        ),
        "enabled_components": enabled if definition is not None else None,
        "observation": {
            "unit": "language",
            "society_linear_predictor": (
                actual_predictor
                if definition is not None
                else "eta_ls = alpha + sum_h u_h[X_h,ls] + sum_j beta_j*z_j,ls + g_l + f(q_s)"
            ),
            "language_linear_predictor": "eta_l = sum_s eta_ls / n_l",
            "likelihood": "Y_l ~ Bernoulli(logistic(eta_l))",
            "meaning": (
                "完整eta仅包含保存方案启用的截距、X与依赖／语系项。"
                "先在每种语言的共同可用社会内等权平均完整eta，再作logistic变换。"
                "不平均社会概率、原类别编码或坐标。每语言仅一次Bernoulli观察，似然权重为1；"
                "1/n_l只聚合社会贡献，多社会语言不增加响应观察数。"
            ),
            "binary_event": "Y=1是保存的事件方向；须明确采用两个原实质类别并映射为0和1。",
            "saved_y_id": supplied.get("y_id"),
            "saved_y_codes": supplied.get("y_codes"),
            "dependencies": (
                "g_l为固定EDGE原全局根、原枝长、逐叶单位方差BM谱系效应；f(q_s)为原社会采用点的球面SPDE空间场。"
            ),
        },
        "estimation": {
            "method": "INLA",
            "meaning": (
                "按实际冻结的共同样本、设计矩阵和先验，以INLA近似贝叶斯后验。"
                "概率及概率差从同一保存拟合的联合后验配置抽样计算；"
                "固定项、语言预测量和依赖背景在同一次抽样内对应。"
                "读取方法或保存结果不重新标准化、抽样或拟合；计划生成的读数不等于已有结果。"
            ),
            "joint_approximation": (
                "joint conditional Gaussian with INLA hyperparameter configuration mixture"
            ),
        },
        "probability_outputs": {
            "reference_population": "该实际共同样本中的语言，每种语言等权。",
            "category_probability": (
                "每次联合后验抽样中，把目标X在全部贡献行上设为同一类别k；"
                "保留其他X、实际谱系效应和各社会位置空间场。"
                "依原1/n_l聚合完整eta后作logistic，再对语言等权平均。"
                "P_k^(d) = mean_l logistic(eta_l^(d, X_h=k))。"
            ),
            "category_difference": (
                "同一变量所有不同类别的有向两两差异均由同批联合抽样产生："
                "Delta_(from->to)^(d) = P_to^(d) - P_from^(d)。"
                "概率差不是logistic(eta_to-eta_from)，也不是两个边际区间相减。"
            ),
            "continuous_curve": (
                "把目标连续X在全部贡献行上设为同一原单位数值，保留其他X及谱系／空间背景，"
                "同样先语言内平均完整eta、再logistic、再语言等权平均。"
                "曲线只在最终共同样本实际观察最小值至最大值之间计算。"
            ),
            "continuous_q25_q75": (
                "Q25、Q75来自最终共同样本社会贡献的原单位数值分布；每条贡献权重1/n_l，"
                "每语言权重总和为1，使用加权经验CDF逆函数。它们不是语言内均值的四分位数。"
                "默认差异为同一联合抽样内P(Q75)-P(Q25)；若Q25=Q75则不构造差异。"
            ),
            "scope": (
                "这是实际样本上的条件关联，不是因果效果或世界语言总体预测。"
                "统一设置类别／数值可能产生稀疏或未观察到的其他X组合。"
            ),
        },
        "posterior_summary": {
            "point": "median",
            "interval": "95% equal-tailed posterior interval",
            "quantiles": [0.025, 0.5, 0.975],
            "meaning": (
                "点读数为后验中位数；均值是另存的不同统计量。"
                "各读数采用逐项95%等尾贝叶斯后验区间，非同时区间。"
            ),
            "probabilities": "概率、概率差及曲线区间来自对应联合后验抽样读数的2.5%和97.5%分位数。",
            "log_odds_and_odds_ratios": (
                "原log-odds参数及对比摘要来自INLA近似边际分布的分位数；"
                "OR摘要来自对该log-odds边际分布作exp变换后的分布。"
                "它们不由概率产物的联合抽样重新估计。"
            ),
        },
        "fixed_priors": {
            "intercept": (
                "alpha服从保存center、sd所定义的高斯先验；它是依赖效应为零、连续项在参考值、"
                "各类别等权组合时的log-odds基线，不是平均人口概率。"
            ),
            "centered_index": (
                "每个nominal／ordinal块的K个已纳入类别等权零和，不按样本频率中心化。"
                "保存d=pairwise_log_odds_sd；tau=d/sqrt(2)，"
                "联合高斯协方差为tau^2*(I-11'/K)，每类别边际SD为tau*sqrt(1-1/K)。"
                "同块评分相关，不同变量块先验独立；展示参照类别不改变模型或联合先验。"
                "ordinal保存顺序供呈现与对比，不施加单调、平滑或等距假设。"
            ),
            "continuous": (
                "z=(X-reference)/amount，beta服从保存center、sd所定义的高斯先验。"
                "amount须为明确原单位增量，或最终共同样本的语言等权总体SD；"
                "自然单位尺度保留原reference、amount与unit。一个amount增量的条件OR为exp(beta)。"
            ),
            "log_odds_contrasts": (
                "类别条件log-odds差为u_to-u_from，OR为exp(u_to-u_from)；"
                "指该语言全部贡献行均从from设为to。连续比较指全部社会均增加一个amount。"
                "仅改变一个社会时其log-odds贡献按1/n_l缩放。OR是优势比，不是概率比或概率差。"
            ),
            "saved_intercept_prior": supplied.get("intercept_prior"),
            "saved_category_starting_prior": supplied.get("category_prior"),
            "saved_continuous_starting_prior": supplied.get("continuous_prior"),
            "saved_terms": supplied.get("terms"),
        },
        "parameters": {
            name: {"value": parameters.get(name), "meaning": meaning}
            for name, meaning in parameter_meanings.items()
        },
        "pc_priors": pc_priors,
        "spatial_range_meaning": (
            "rho是球面SPDE名义相关范围，不是确定的接触传播距离。"
            "范围先验给P(rho<rho0)=p；p=0.5时rho0是先验中位数，其他p为相应下尾分位点。"
            "标准差先验给P(sigma>sigma0)=p，两者尾部方向不同；阈值不是标准差／范围的固定值。"
            "这些是先验约束，不是后验估计。"
        ),
    }

    reading["family_heterogeneity"] = family or None
    reading["family_decomposition"] = None
    if decomposition is not None:
        focal = next(
            (
                term
                for term in supplied.get("terms", [])
                if term["variable_id"] == decomposition["focal_variable_id"]
            ),
            None,
        )
        reading["family_decomposition"] = {
            "saved": decomposition,
            "within_prior": focal.get("prior") if focal else None,
            "between_prior": decomposition.get("between_prior"),
            "representation": focal.get("kind") if focal else None,
            "meaning": (
                "以每语言等权的语系均值／类别组成形成组间B与组内W；替换原关注X共同项。"
                "原X项保存先验用于共同组内关系，between_prior用于组间关系，二者先验独立。"
                "类别两层均为零和联合先验，不平均类别编码；连续两层共用原尺度，不分别标准化。"
                "可选语系变系数仅作用于W；单语言语系及组内不变语系不提供组内观察信息。"
                "这是条件关联，不是因果贡献份额；当前方案读取不提供尚未计算的组均值、支持或结果。"
            ),
            "family_coefficient_target": "within" if enabled["family_coefficient"] else None,
        }
        reading["observation"]["society_linear_predictor"] = (
            "eta_l = alpha + between(B_l) + within(W_l)"
            + (" + other_X_l" if len(supplied.get("terms", [])) > 1 else "")
            + (" + g_l" if enabled["phylogeny"] else "")
            + (" + sum_s w_ls*f(q_s)" if enabled["spatial"] else "")
            + (" + a_family(l)" if enabled["family_intercept"] else "")
            + (" + d_family(l)(W_l)" if enabled["family_coefficient"] else "")
        )
        reading["probability_outputs"] = {
            "status": "supported_after_fit"
            if focal and focal["kind"] == "continuous"
            else "unavailable",
            "reason": (
                "连续两层概率在拟合后按冻结支持生成；当前方案不表示已经存在概率结果。"
                if focal and focal["kind"] == "continuous"
                else "类别概率须明确合法组成转移方向与份额；当前提供两层系数／OR。"
            ),
            "meaning": (
                "组内预测须固定冻结语系组成，组间预测须固定W与残余项；"
                "连续层间使用各自实际支持增量，类别须明确合法组成转移份额。"
            ),
        }
        reading["fixed_priors"]["intercept"] = (
            "alpha使用保存的高斯先验；关注X在B=0、W=0时不贡献预测量："
            "对应总体语言参照的语系均值／类别组成，且语言没有组内偏离。"
            "其他X仍按各自参考表示，BM、空间及语系偏差取零。"
            "它不是实际总体事件率；也不能把关注X的参照说成各类别等权组成。"
        )
    return reading
