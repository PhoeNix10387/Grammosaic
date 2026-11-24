"""Published starting configuration already adopted in the current method guide."""

from typing import Literal

from pydantic import JsonValue

from grammosaic.modeling.methods.additive_contracts import DependenceParameters
from grammosaic.modeling.methods.method_reading import method_reading
from grammosaic.modeling.methods.model_construction import CenteredIndexPrior, GaussianPrior
from grammosaic.platform.contracts import Model


class ResearchDesignDefaults(Model):
    version: Literal["research-design-defaults-v1"] = "research-design-defaults-v1"
    analysis_contract: Literal["wide-additive-binary-relationship-v3"] = (
        "wide-additive-binary-relationship-v3"
    )
    observation_model: Literal["language-mean-linear-predictor-v1"] = (
        "language-mean-linear-predictor-v1"
    )
    intercept_prior: GaussianPrior
    category_prior: CenteredIndexPrior
    continuous_prior: GaussianPrior
    parameters: DependenceParameters
    sources: list[str]
    meaning: str
    method: dict[str, JsonValue]


def design_defaults():
    starting = dict(
        intercept_prior=GaussianPrior(center=0, sd=1.5),
        category_prior=CenteredIndexPrior(pairwise_log_odds_sd=1),
        continuous_prior=GaussianPrior(center=0, sd=1),
        parameters=DependenceParameters(
            phylogeny=dict(sigma=1, probability=0.05),
            spatial=dict(
                range_km=1000, range_probability=0.5, sigma=1, sigma_probability=0.05, mesh_globe=32
            ),
        ),
        sources=[
            "docs/implementation/data-modeling/additive-relationship-v3.md",
            "docs/implementation/data-modeling/spatial-range-prior.md",
        ],
        meaning=(
            "已采用的起始配置，可明确另选；须作为实际设计参数保存，不自动判断具体研究是否适用。"
            "现行方法的语言Y须选择两个原始实质类别，分别映射为0和1；尚不支持多类别Y或合并多个原码为一个事件。"
            "X可为空，或按确切对象对应组合语言层与社会层的nominal、ordinal与continuous项；谱系BM、社会空间SPDE及语系截距与单关注X系数独立可选。"
            "单关注X也可启用语系组间—组内分解；共同组内先验保存在原X项，组间先验单独保存。"
            "变量编码、ordinal顺序、连续单位与尺度须由原资料和研究选择明确。"
            "集合可在准备时由所选变量自动确定；方法设置完整不代表共同样本已可用。"
        ),
    )
    return ResearchDesignDefaults(
        **starting,
        method=method_reading(
            {
                key: value.model_dump(mode="json")
                for key, value in starting.items()
                if key in {"intercept_prior", "category_prior", "continuous_prior", "parameters"}
            },
            values_source="starting_values",
        ),
    )
