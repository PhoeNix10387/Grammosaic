# 设计

这里讨论以领域共同工作台为媒介的专家—Agent 协作研究。领域分析与可视化的具体贡献需分别论证；信息模型与执行机制暂列实现支撑。按研究需要选择领域方法、开放计算和共同交互。

| 文档 | 用途 |
|---|---|
| [用户需求与研究主线](requirements.md) | 已确认的目标用户、研究活动、能力范围和待讨论问题 |
| [系统设计书](system-design.md) | 统领贡献、双向协作、开放编程、复用与替换，以及现行组合与扩展边界 |
| [领域能力、工具与技能取舍](capability-simplification.md) | 开放代码下的完整能力盘点：领域规则、方法配方、通用库与共同工作台操作；现行共同操作与六包知识的职责；独立资料取用、代码测量与后台接续 |
| [科学信息模型](scientific-information-model.md) | 科研基础独立后的共同内容与更新规则；以两项保存研究核对指导、材料采用、执行及结论，说明设计与实际接通范围 |
| [共同研究对象与接续](information-model-design.md) | 目标、材料、执行、共同记录及对话引用的保存与生命周期；作为顶层重构的实现参考，不限定科学对象 |
| [统一研究历程](research-history.md) | 活动层级、原内容归属、助手维护活动关系、历程窗口中的图、原话定位与原对象接续 |
| [领域数据语义层](domain-data-semantics.md) | 测量、来源、观察、共享解释与研究采用；材料在探索与正式准备中的语义边界 |
| [新数据基础接入方案](data-foundation-integration.md) | 来源、关联、研究准备和数值补树如何接入应用 |
| [变量检索设计](variable-retrieval.md) | 已接入基础定义召回与重排，完整资料按需阅读和补查；research-data结构化资料与应用模型向量的分工 |
| [文献知识基础](literature-foundation.md) | 目录、全文、检索与生产由 research-literature 维护，应用负责研究中的检索和采用 |
| [统计方法基础](statistical-methods-foundation.md) | 四层科学输入输出与参数复用；独立计算、模型与后验检查，以及应用／助手／开放代码的接合与验证 |
| [Prompt 设计书](prompt-design.md) | 稳定指导与按需知识、实际上下文、工具与代码反馈、正常工作流接续；维护现行来源链、读取职责与验证范围 |
| [前端与交互设计书](frontend-design.md) | 功能层级、窗口与共同操作；研究思路总览、局部阅读及类别关系总览的设计与适用范围 |
| [可组合模型与比较](model-building.md) | 已有二值语言关系方法的模型块、推荐配置、先验、10＋3 与同样本比较；不规定全系统分析结构 |
| [预测检查的科学定义与呈现](predictive-checks.md) | 总体、关系、分组及谱系／空间结构的检查量、分母、区间和共同读法 |
| [地区与语系关联差异](group-comparisons.md) | 已确认的语系单关注 X 方法与尚待讨论的地区扩展 |

当前实现和精确接口见[实现参考](../implementation/README.md)。

整体、需求、信息、Prompt 与前端设计共同服务于共同工作台。[能力组合与扩展边界](system-design.md#reconstruction-plan)说明现行结构；[前端能力边界](frontend-design.md#frontend-implementation-plan)区分已有工作台与后续需求。

## 历史方案

[多角色协作与实验](agent-collaboration.md)记录独立委派和审阅的设计取舍。现行主助手的职责见[助手实现](../implementation/assistant/README.md)。
