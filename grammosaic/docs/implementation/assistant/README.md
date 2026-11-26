# 研究助手实现

这里说明当前助手怎样读取研究对象、组织模型输入和提交研究动作。整体目标与候选设计见[系统设计](../../design/system-design.md)，科学 Agent 的研究依据见[调研报告](../../research/agent-harness.md)，当前缺口见[项目状态](../../status.md)。现行流程不界定最终研究能力。

| 内容 | 入口 |
|---|---|
| 工作台功能覆盖、窗口讨论与已知接合缺口 | [工作台与助手接合](workbench-integration.md) |
| 会话、任务、模型输入、工具与执行 | [上下文与执行](context.md) |
| 变量检索、候选发布与原事实卡片 | [变量发现](variable-discovery.md) |
| 准备概述、关系结果、独立纳入与引用 | [研究证据](research-evidence.md) |
| 保存任务的人工检查导出 | [离线审阅](offline-review.md) |
| 官方原生联网与替身宿主搜索 | [联网调用与接续](native-web.md) |
| 文献读取与维护 | [文献实现](../literature/README.md) |

## 当前请求与行为

普通初始兴趣先进入讨论，获得有理由的起点及可编辑推荐；明确检索或分析请求直接执行。只有明确自主研究要求才建立持续委托，真正需要专业判断时提问。定义追问直接读取原测量；`exploration.read` 在尚未确定 Y 时读取独立资料。当前二值关系方法使用保存方案、准备与数值队列，X 可空；其他分析可以使用研究内 Python／R。具体方法配置按需要保存，不是研究开始的前置计划。状态、停止和产物由实际作业反馈，报告沿原委托交付。

这些是可独立发生的研究行为。普通解释不要求先过菜单，明确保存或修改不增加重复确认。选方向、保存设计和准备数据不隐含拟合；后台接续也不产生新的开始意图。当前消息明确不运行时，不能从历史消息继承运行许可。

## 工具与技能

技能正文、目录用途、系统指导和工具说明面向 Agent，统一使用英文；本实现文档、设计书和技术手册面向项目负责人，保持中文。用户回复、图表与报告仍按用户语言呈现，原文和实际界面标签保留来源语言。

[技能注册表](../../../grammosaic/assistant/skills/packages/registry.json)显式列出知识文件、分篇和内容 hash；执行中复用已核验的包，不维护工具权限映射。通用行为在 [research_guidance.py](../../../grammosaic/assistant/workflows/research_guidance.py)，工具反馈投影在 [tool_feedback.py](../../../grammosaic/assistant/workflows/tool_feedback.py)，原生循环在 [runner.py](../../../grammosaic/assistant/workflows/runner.py)，科学交付在 [delivery.py](../../../grammosaic/assistant/workflows/delivery.py)，实际工具由 [dispatcher.py](../../../grammosaic/assistant/tools/dispatcher.py) 注册。技能只供知识；模型通过独立工具目录和 `tools(names)` 取得当前请求允许的完整 schema。

| 技能 | 按需职责与分篇 |
|---|---|
| research | 普通研究的持续推进、提问、针对性对照与收束 |
| materials | discovery／data／transforms／measurement-format：测量发现、样本、加工与代码测量声明 |
| analysis | computation／binary-design／binary-settings／binary-results／diagnostics／inclusion：方法选择、执行反馈与具名方法知识 |
| workbench | history／visualization／chart-format／operations：增量组织研究历程、对象指向、专业纠正、研究记录、原生图与按需界面指引 |
| reporting | 通用结果解释；report提供整篇叙述和原图引用方式 |
| literature | 补充Agent知识及按需辅助专家；原文、判断与本次发现分清 |

首个原生响应可直接回答、调用已开放工具、取得工具 schema、读取技能、生成查询或识别开始意图。问题统一由 `research.ask` 保存，不另有动态 clarify 或结束问题草稿；提问后仍可独立工作。建议统一 `workspace.proposal.create`，以 target 区分材料和方案。宿主明确绑定的讨论对象可直接装载对应指导；其他知识按需读取。精确工具契约以当前源码为准；[导出脚本](../../../scripts/dev/export_tools.py)可导出当前机器契约。

普通持续研究在初始和后台轮次加载 `research/entry`；局部任务不因此取得整套研究策略。目录及原生skill参数提供各分篇用途，方法、图形格式及报告按需取得。输入附件加载`materials/data`，结果／比较加载`analysis/binary-results`，代码图／研究路径／领域图加载`workbench/entry`。搜索参数仅保留查询契约，反馈指向`materials/discovery`，不再回灌整篇筛选指导。运行器沿共同状态更新委托动态事实，技能不赋予执行权限。

测量定义与操作状态读取在任务许可范围内直接开放。当前研究已有代码运行，或本轮开放代码执行时，同时提供许可范围内的运行目录、状态和产物读者。工具发现只回传新开放的名称，已加载的技能正文由当前上下文提供。通用操作状态仍实时读取；返回值一致时，混合读批次可引用同段先前的状态回执并继续后续证据读取。指定操作 ID 的原件核查继续走独立读者。

最终报告工具接收围绕问题组织的`report`，各段复用`Claim`；图表选原结果或产物，不由模型提供数字。叙述、原证据、图表与研究记录共同保存。失败检查可在仍允许执行的研究委托内重试；停止的检查必须有当前明确请求。

## 共享工具的当前接合

直接加工／范围／降维成分由 `handlers/materials.py` 接入共享材料服务，独立原生图由 `handlers/charts.py` 调用 `research/code_views.save_chart`。旧 code.finding 已删除，图形与研究发现统一 `research.record.save`。写回执只返回变化，ctx保留真实全状态；使用workspace.read取完整目录。

开放代码的 `model_input`／`posterior` 文件读取原封存输入及已有联合后验。`background`执行复用数值池：默认 30 秒，同步最多 120 秒，后台最多 3600 秒。`research/background_work.py` 统一实际未完成作业及原行上的待交付通知，`tasks/code_continuation.py` 在计算终态和轮次结束时尝试接续；用户插话期间保留反馈，完成一项即可交付，不必等其他长计算。停止同时覆盖源助手轮已经结束的代码和完成模型下的预测检查。正常关闭停止遗留执行，不自动重算。

`workspace.report.generate.complete`区分中间保存和最终交付；最终交付等待同委托的相关后台工作。结果读取只要求result_id，原绑定由共享服务校核；派生读者不再预读完整结果。确切接口及验证边界见[能力取舍](../../design/capability-simplification.md#7-当前工具体系)。

## 从一次工具调用定位修改位置

| 要改的行为 | 从这里开始 |
|---|---|
| 助手在一项研究中遵循什么稳定指引 | [research_guidance.py](../../../grammosaic/assistant/workflows/research_guidance.py)；按需领域知识在 skills/packages |
| 模型能发现什么工具、传什么参数 | [registry.py](../../../grammosaic/assistant/tools/registry.py) 及对应工具的参数契约 |
| 工具实际读取或修改什么 | [dispatcher.py](../../../grammosaic/assistant/tools/dispatcher.py) 选择对应 handler，绑定当前研究并保留原始结果身份 |
| 下一次模型调用收到什么 | [tool_feedback.py](../../../grammosaic/assistant/workflows/tool_feedback.py) 分派反馈，保留证据指针；段内已供给内容由 segment_feedback 处理 |
| 如何读文献、报告和数值结果 | [literature_feedback.py](../../../grammosaic/assistant/workflows/literature_feedback.py) 负责文献检索与来源位置，[report_reading.py](../../../grammosaic/assistant/workflows/report_reading.py) 负责已保存报告的读法，[result_reading.py](../../../grammosaic/assistant/workflows/result_reading.py) 负责拟合结果、方向及证据身份，[predictive_feedback.py](../../../grammosaic/assistant/workflows/predictive_feedback.py) 负责预测检查概览 |
| 最终向研究者交付什么 | [runner.py](../../../grammosaic/assistant/workflows/runner.py) 推进对话；[delivery.py](../../../grammosaic/assistant/workflows/delivery.py) 处理交付与结束 |

例如，在一次保存的文献讨论中，第一条后续模型请求包含对既有读件的回读。助手以证据别名定位原件，得到来源、章节、数量和完整阅读入口；后续请求沿用引用，最后以 finish 交付。修改“章节目录给模型看到哪些字段”时，应先看反馈投影；修改“能否打开指定段落”时，应先查对应读取工具及权限；修改“最后如何向用户解释”时，应看研究指引、按需技能和交付。工具说明、读件概览与最终回复各有自己的消费者。
