# Grammosaic 文档

[系统设计说明](system-design/README.md)按研究问题、测量、样本、协作、判断与报告组织。每章同时说明设计理由、成立条件和现行行为。[设计与验证索引](plans/README.md)另收专题决定、论文依据、验证结果和历史方案。

## 从研究行为定位实现

| 研究者正在做什么 | 设计与科学边界 | 实现与接口 |
|---|---|---|
| 提出问题，将一项分析用于多个问题 | [研究框架](system-design/research-framework.md) | [对象与操作边界](implementation/research-object-boundaries.md)、[问题与概念](implementation/research-contracts.md#问题与概念) |
| 查数据库和原文，解释编码，采用某个版本 | [材料与测量](system-design/materials-and-measurement.md) | [变量检索](implementation/variable-retrieval.md)、[从题录定位可读原文](implementation/literature-access.md)、[上传文件和存档成员](implementation/app/research-files.md)、[知识与采用](implementation/research-knowledge.md) |
| 对应语言和社会，追溯样本，改变权重或检查外推 | [样本与分析](system-design/sample-and-analysis.md) | [共同样本与分组计数](implementation/research-contracts.md#共同样本的保存与使用)、[计算输入与执行](implementation/data-modeling/computation.md)、[预测检查](implementation/data-modeling/predictive-checks.md)、[辅助预测](implementation/data-modeling/auxiliary-prediction.md)、[空间距离与先验](implementation/data-modeling/spatial-range-prior.md) |
| 点选图表、追问、改写消息或接续工作 | [共享工作台](system-design/shared-workbench.md) | [桌面布局](implementation/frontend/desktop-layout.md)、[导航与选区](implementation/frontend/workspace-navigation.md)、[助手运行](implementation/assistant-runtime.md) |
| 更正判断、核对图文、返回原件 | [判断与报告](system-design/judgments-and-reports.md) | [按问题采用与复核](implementation/research-contracts.md#按问题采用与复核判断)、[报告与发布](implementation/research-contracts.md#报告证据和发布) |

## 维护和复核

- [代码地图](implementation/architecture.md)按职责定位模块。公共数据、文献原文与统计实现的约定分别由 [research-data](../../research-data/README.md)、[research-literature](../../research-literature/README.md) 和 [research-methods](../../research-methods/README.md) 维护。
- [操作指南](operations/README.md)区分[安装](operations/install.md)、[隔离开发与测试](operations/commands.md)和[运行与恢复](operations/operations.md)。[运行目录](../runtime/README.md)说明本机原件、研究记录与可再生成产物的归属。
- [设计与验证索引](plans/README.md)连接[讨论文献](plans/discussion-references.md)、[BibTeX 书目](plans/discussion-references.bib)、[样本实验](../scripts/experiments/sample_evaluation/README.md)和[重构验收](plans/scientific-operators.md#验收与交付)。

## 更新文档时

研究者可依赖的行为和设计依据写在相应章节。参数、状态转换与读取入口写在实现参考。命令及运行条件写在操作指南。专题决定补充引用、适用范围与尚未排除的解释。一次实验的输入、脚本、读数和局限随验证记录保存。历史方案的完成标记只描述该轮工作。
