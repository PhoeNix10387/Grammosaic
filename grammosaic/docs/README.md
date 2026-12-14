# Grammosaic 文档

| 当前要做什么 | 阅读入口 |
|---|---|
| 理解系统怎样支持语言类型学研究 | [系统设计说明（五章）](system-design/README.md)。从研究问题、材料和样本，读到共同工作台上的操作以及结论如何复核。 |
| 修改实现 | [代码地图](implementation/architecture.md#按维护任务找源码)定位负责对象和行为的模块，[研究对象的接口契约](implementation/research-contracts.md)提供具体读写约定。 |
| 调整前端布局或阅读流程 | [桌面布局与排版](implementation/frontend/desktop-layout.md)说明区域、文本层次和回放路径。[工作台导航](implementation/frontend/workspace-navigation.md)说明对象定位、上下文和返回行为。 |
| 查阅共同研究对象 | [研究对象与操作边界](implementation/research-object-boundaries.md)说明对象的权威来源、操作的后果和从报告返回证据的方式。 |
| 安装、开发或恢复服务 | [操作指南](operations/README.md)提供部署步骤、隔离测试命令与恢复方法。 |
| 了解设计依据及验证范围 | [第一章的设计取舍与评价](system-design/research-framework.md#设计取舍与评价)给出可检验的问题，后四章在相应案例中说明观察条件及证据。 |

来源资料的处理、共享文献的生产和统计计算的接口分别由 [research-data](../../research-data/README.md)、[research-literature](../../research-literature/README.md) 和 [research-methods](../../research-methods/README.md) 维护。应用怎样采用这些能力，见[科研基础接合说明](system-design/research-framework.md#研究应用与三个科研基础项目)。

## 当前开发计划

各计划记录开发范围和验收条件。

- [研究系统重构计划与专题共识](plans/research-system-redesign.md)
  - 第一阶段　[重构方案](plans/research-system-redesign.md#第一阶段重构方案)、[实施批次](plans/research-system-redesign.md#第一阶段分批实施计划)、[综合验收](plans/research-system-redesign.md#第一阶段综合验收标准)与[研究图基准](plans/research-system-redesign.md#研究图验收基准)
  - 第二阶段　[科研能力与学术贡献](plans/research-system-redesign.md#第二阶段重构方案)、[二十批实施计划](plans/research-system-redesign.md#第二阶段分批实施计划)、[预定义建模流程退出条件](plans/research-system-redesign.md#预定义建模流程的退出条件)、[综合验收](plans/research-system-redesign.md#第二阶段综合验收标准)与[论文评价](plans/research-system-redesign.md#第二阶段研究评价)
- [前端重设计方案与实施计划](plans/frontend-redesign.md)
- [样本分析与缺失研究](plans/sample-analysis.md)
- [研究级代码工作区](plans/code-workspace.md)
- [托管会话与研究工作区重构](plans/hosted-conversations.md)

## 更新文档时

改变研究者可依赖的行为，在系统设计说明的对应章节说明设计理由与实际行为。改变接口、命令或资产位置，在相应维护入口更新精确约定。一次试用得到的读数、失败及验证条件进入验证记录。发布基线只登记已确认的交付范围与仍待回答的问题。

本机的验证记录、研究资料和发布基线统一从应用目录的 `runtime/development/project-records/README.md` 查阅。
