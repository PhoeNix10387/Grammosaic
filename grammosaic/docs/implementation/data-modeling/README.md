# 数据与统计建模参考

本目录说明当前实现的科学含义、数据格式与领域读取接口。整体目标和拟议替换方案见
[系统设计](../../design/system-design.md)，当前工作集中在[状态](../../status.md)。
当前实现只支持本目录描述的格式；已有科研文件保留其真实身份，不通过兼容读取、重算或换挂变成当前结果。

| 需要了解什么 | 入口 |
|---|---|
| 六个固定源的单位、版本和编码 | [数据库指南](#sources) |
| 源内 SQLite、原记录与读取边界 | [源读取](reading-prepared-data.md) |
| 新测量模型、共享解释、来源与探索读取 | [测量核心](measurement-core.md) |
| 尚未切换的准备／加工内部卡片 | [变量卡片](variable-cards.md) |
| 完整目录、坐标、Area、分类与固定配对 | [准备方法](preparation-method.md) |
| 有效 Y 左连接宽表、可用性与分类拓扑 | [单宽表](analysis-wide.md) |
| 语言级二元关系模型与结果服务 | [关系模型](additive-relationship-v3.md) |
| 先验／后验预测检查及对比级 ESS | [研究检查](research-review-methods.md) |
| 最大化纳入的独立模型与读取 | [纳入模型](inclusion-model.md) |
| 空间范围先验的文献与含义 | [空间范围](spatial-range-prior.md) |

<a id="sources"></a>

## 数据库指南

[Grambank](databases/grambank.md)、[WALS](databases/wals.md)、[D-PLACE](databases/dplace.md)、
[AUTOTYP](databases/autotyp.md)、[Glottolog](databases/glottolog.md)、[EDGE](databases/edge.md)。

数据层维护源事实、固定配对和宽表；建模层确定共同样本、估计目标和数值方法。
应用负责研究归属、任务与停止，助手和界面消费相同领域事实，不各自推断可用性或重算统计规则。
原数据库观察、宽表单元格、分类展示与数值模型参照分别表达。
