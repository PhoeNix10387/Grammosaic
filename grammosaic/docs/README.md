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

各计划记录开发范围和验收条件。论文写作可查阅[专题讨论文献与证据索引](plans/discussion-references.md)及 [BibTeX 书目](plans/discussion-references.bib)。

- [研究系统重构计划与专题共识](plans/research-system-redesign.md)
  - 第一阶段　[重构方案](plans/research-system-redesign.md#第一阶段重构方案)、[实施批次](plans/research-system-redesign.md#第一阶段分批实施计划)、[综合验收](plans/research-system-redesign.md#第一阶段综合验收标准)与[研究图基准](plans/research-system-redesign.md#研究图验收基准)
  - 第二阶段　[科研能力与学术贡献](plans/research-system-redesign.md#第二阶段重构方案)、[二十批实施计划](plans/research-system-redesign.md#第二阶段分批实施计划)、[预定义建模流程退出条件](plans/research-system-redesign.md#预定义建模流程的退出条件)、[综合验收](plans/research-system-redesign.md#第二阶段综合验收标准)与[论文评价](plans/research-system-redesign.md#第二阶段研究评价)
  - 第三阶段　[工作台信息审计](plans/research-system-redesign.md#071-全系统信息审计)、[科研内容呈现与交互原型](plans/research-system-redesign.md#072-科研内容的呈现与交互)、[工作台联合验收](plans/research-system-redesign.md#0710-工作台联合验收)、[助手架构与运行](plans/research-system-redesign.md#专题-08助手架构性能与运行可靠性)、[专题 08 实施批次](plans/research-system-redesign.md#专题-08-实施批次)与[第三阶段联合验收](plans/research-system-redesign.md#第三阶段联合验收)
- [桌面工作台设计与实施计划](plans/frontend-redesign.md)
  - 第一阶段　[专题 09 视觉语言与艺术设计](plans/frontend-redesign.md#专题-09视觉语言与艺术设计)、[专题 10 工作台布局与空间组织](plans/frontend-redesign.md#专题-10工作台布局与空间组织)、[专题 11 信息层级与渐进呈现](plans/frontend-redesign.md#专题-11信息层级文字与渐进呈现)
  - 第一阶段的[八批实施计划](plans/frontend-redesign.md#第一阶段实施计划)与[验收标准](plans/frontend-redesign.md#第一阶段验收标准)
  - 第二阶段　[科学信息的可视化与表达](plans/frontend-redesign.md#第二阶段科学信息的可视化与表达)、[十二批实施计划](plans/frontend-redesign.md#第二阶段实施计划)与[验收标准](plans/frontend-redesign.md#第二阶段验收标准)
    - [专题 12 材料、配对与样本探索](plans/frontend-redesign.md#专题-12材料配对与样本探索)与[实施验收](plans/frontend-redesign.md#专题-12-实施验收)
    - [专题 13 分析结果、统计图表与交互探索](plans/frontend-redesign.md#专题-13分析结果统计图表与交互探索)与[实施验收](plans/frontend-redesign.md#专题-13-实施验收)
    - [专题 14 研究图、研究记录与报告](plans/frontend-redesign.md#专题-14研究图研究记录与报告)与[实施验收](plans/frontend-redesign.md#专题-14-实施验收)
  - 第三阶段　[人机协作与实际使用体验](plans/frontend-redesign.md#第三阶段人机协作与实际使用体验)、[十二批实施计划](plans/frontend-redesign.md#第三阶段实施计划)与[验收标准](plans/frontend-redesign.md#第三阶段验收标准)
    - [专题 15 研究助手与对话设计](plans/frontend-redesign.md#专题-15研究助手与对话设计)与[实施验收](plans/frontend-redesign.md#专题-15-实施验收)
    - [专题 16 操作一致性、反馈与可发现性](plans/frontend-redesign.md#专题-16操作一致性反馈与可发现性)与[实施验收](plans/frontend-redesign.md#专题-16-实施验收)
    - [专题 17 首次使用与长期研究体验](plans/frontend-redesign.md#专题-17首次使用与长期研究体验)与[实施验收](plans/frontend-redesign.md#专题-17-实施验收)
- [样本与科学推断](plans/sample-analysis.md)
  - 本轮审阅第一阶段　[迭代方案](plans/sample-analysis.md#第一阶段迭代方案)、[分批实施](plans/sample-analysis.md#第一阶段分批实施)与[综合验收](plans/sample-analysis.md#第一阶段综合验收)
  - [独立复算、真实研究与论文实验方案](plans/sample-inference-validation.md)
  - [样本方法专题 01　语言与社会的对应](plans/sample-analysis.md#样本方法专题-01语言与社会的对应)
  - [样本方法专题 02　谱系、空间与语言接触](plans/sample-analysis.md#样本方法专题-02谱系空间与语言接触)
  - [样本方法专题 03　缺失补全与科学推断](plans/sample-analysis.md#样本方法专题-03缺失补全与科学推断)
- [研究知识的积累](plans/research-knowledge.md)
  - 本轮审阅第二阶段　专题 04 [四项决定](plans/research-knowledge.md#已确认的四项决定)、[重构方案](plans/research-knowledge.md#第二阶段重构方案)、[十二批实施](plans/research-knowledge.md#第二阶段分批实施)、[验收记录](plans/research-knowledge.md#真实研究与工程验收记录)与[当前读写和采用规则](implementation/research-knowledge.md)
- [自主科研助手](plans/autonomous-research.md)
  - 本轮审阅第三阶段　[专题 05 科研主动性](plans/autonomous-research.md#专题-05-已确认的三项决定)与[专题 06 持续执行和交付](plans/autonomous-research.md#专题-06-已确认的三项决定)已确认。[重构方案](plans/autonomous-research.md#第三阶段重构方案)、[十四批实施计划](plans/autonomous-research.md#第三阶段分批实施)与[综合验收](plans/autonomous-research.md#第三阶段综合验收)已列明。[第一部分](plans/autonomous-research.md#第一部分明确研究委托兑现约定成果)与[第二部分](plans/autonomous-research.md#第二部分缩短现有流程建立公平对照)已完成开发与隔离验收，第 08–14 批待实施
- [研究级代码工作区](plans/code-workspace.md)
- [托管会话与研究工作区重构](plans/hosted-conversations.md)

## 更新文档时

每次专题讨论同步维护[文献与证据索引](plans/discussion-references.md)和[书目](plans/discussion-references.bib)。在讨论记录中链接对应依据，写清文献支持的论点与限度、数据版本和原文位置。区分已核对的原文、转引、项目复算与研究决策。未决方案保留讨论状态。

改变研究者可依赖的行为，在系统设计说明的对应章节说明设计理由与实际行为。改变接口、命令或资产位置，在相应维护入口更新精确约定。一次试用得到的读数、失败及验证条件进入验证记录。发布基线只登记已确认的交付范围与仍待回答的问题。

运行资料的归属见[运行目录](../runtime/README.md)。本机可复核的验收记录从 `runtime/development/project-records/README.md` 查阅。计划文档中的实验路径只说明当时的验证条件，当前部署不依赖这些实验目录。
