# 设计与验证索引

[现行系统设计](../system-design/README.md)说明工作台如何运行。这里用于追溯选择理由、实验条件和已验证的范围。不同轮次独立编号，引用一项决定时请同时写出专题名称。

## 工作台的研究组织与阅读

五个专题的设计决定已确认。[分批实施计划](workbench-research-flow.md#分批实施计划)按保存与定位、问题与成果、样本核查、讨论接续四个阶段组织 12 批工作，列出每批的通过条件和 21 个复核场景。

| 讨论 | 决定与验收范围 |
|---|---|
| [专题 01　研究图与研究记录](workbench-research-flow.md#专题-01研究图与研究记录) | 图与日志的分工、助手自主整理的权限、研究者的科学决定权，以及手工探索与助手的协作。 |
| [专题 02　分析与成果的组织及阅读方式](workbench-research-flow.md#专题-02分析与成果的组织及阅读方式) | 按问题和引用打开成果、跨计算组织证据、完整分析与复现，以及 Astra 的呈现权限。 |
| [专题 03　图表选区、样本与原始记录的联动](workbench-research-flow.md#专题-03图表选区样本与原始记录的联动) | 选区与统计范围的区别、跨图核查和临时比较，以及固定成员与重用选择条件。 |
| [专题 04　助手引用与讨论接续](workbench-research-flow.md#专题-04助手引用与讨论接续) | 引用原话与接续讨论的区别、各入口共用的提问草稿，以及中途追问对未完成工作的影响。 |
| [专题 05　工作页与恢复](workbench-research-flow.md#专题-05工作页与恢复) | 工作页、未完成的编辑与研究成果分别保存，返回具体证据，离开后恢复阅读并查看重要变化。 |

## 科学问题与方法依据

| 查阅目的 | 阅读入口 |
|---|---|
| 解释一种语言对应多个社会、依赖结构、整组缺失与推断范围 | [七项科学决定](sample-analysis.md#综合审阅后的七项科学决定)、[对应关系](sample-analysis.md#样本方法专题-01语言与社会的对应)、[谱系、空间与接触](sample-analysis.md#样本方法专题-02谱系空间与语言接触)、[缺失与推断](sample-analysis.md#样本方法专题-03缺失补全与科学推断) |
| 追查论文、数据版本及原文能支持到哪一步 | [文献与证据索引](discussion-references.md)、[BibTeX](discussion-references.bib)、[统计方法参考](../../../research-methods/README.md) |
| 复算现有资料的结果、区分已知真值试验和研究者评价 | [样本实验与复算](../../scripts/experiments/sample_evaluation/README.md)、[验收记录及论文实验方案](sample-inference-validation.md) |

## 科研算子与全系统重构

[总方案](scientific-operators.md)区分来源事实、研究假设与可替换计算。可按目的查阅[工作台设计](scientific-operators.md#工作台设计)、[分批实施](scientific-operators.md#分批实施)、[六题验收条件](scientific-operators.md#验收与交付)、[隔离验收结果与适用边界](scientific-operators.md#交付与适用范围)或[审阅编号](scientific-operators.md#审阅编号对照)。生产版本以实际安装的发布清单和运行检查为准。

## 历次讨论与实施记录

这些文档保留当时的方案、异议和验证条件。维护现行接口时请查[代码地图](../implementation/architecture.md)与[操作指南](../operations/README.md)。

| 讨论 | 可追溯的设计选择 |
|---|---|
| [研究系统重构](archive/research-system-redesign.md) | 研究问题、共享分析、采用与更正、计算组件和交付 |
| [桌面工作台](archive/frontend-redesign.md) | 构图、排版、窗口、交互验证及多入口导航 |
| [研究知识](archive/research-knowledge.md) | 观察、判据、编码与跨研究复用的边界 |
| [自主科研助手](archive/autonomous-research.md) | 委托范围、主动性、持续执行和研究收尾 |
| [研究级代码工作区](archive/code-workspace.md) | 脚本续改、实际运行、输入版本与成果复用 |
| [托管会话](archive/hosted-conversations.md) | 宿主与模型的职责、状态接续和中断恢复 |
