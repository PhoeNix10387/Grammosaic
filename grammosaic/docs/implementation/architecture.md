# 当前架构与代码地图

共同工作台把材料架、独立探索、具体分析、开放代码、共享研究记录与明确对象引用接入同一研究内容层。界面作为专家表达与理解的媒介；下表描述当前实现，目标与待讨论方案见[系统设计](../design/system-design.md)。
专用 PlanDefinition 服务二值语言 Y／社会 X 方法；普通研究委托、开放代码、原生图和叙述报告不要求预建该方案。共同分析通过 `research/analyses.py` 关联原方法、执行与通用产物，见[能力组合与扩展边界](../design/system-design.md#reconstruction-plan)；开放代码现通过 `research/code.py` 执行并保存，前端与助手共用其读者。模型客户端默认使用 PARATERA，供应商能力与发布配置见[运行说明](../operations/operations.md#模型连接)。

| 职责 | 代码位置 | 说明 |
|---|---|---|
| 研究内容、材料架、探索与加工编辑、方案、选择与委托 | [grammosaic/research/](../../grammosaic/research/) | 前端和助手共同读写；委托关联原后台工作与交付，不另建队列 |
| 来源、原定义、配对、单宽表、分类拓扑与变量加工 | [grammosaic/data/](../../grammosaic/data/) | 维护科学源事实、描述与固定加工；`exploration/reductions.py` 组织样本和保存，`research_methods.reduction` 提供共享纯计算及原参数投影 |
| 模型构造、数值执行、诊断与结果 | [grammosaic/modeling/methods/](../../grammosaic/modeling/methods/) | 复用资料事实，定义科学估计与支持条件 |
| 对话、工具、技能、任务、变量检索 | [grammosaic/assistant/](../../grammosaic/assistant/) | 读取后端研究对象，组织证据和交互 |
| 统计计算与模型方法 | [research-methods/src/research_methods/](../../../research-methods/src/research_methods/) | 显式输入、固定参数、模型设计、BM、R执行与后验检查；应用负责实际采用、样本、材料及研究结果登记 |
| 文献目录、阅读、检索及离线生产 | [research-literature/research_literature/](../../../research-literature/research_literature/) | 来源身份与正文、索引保持对应 |
| 账户、准备、执行装配、来源导航与报告 | [grammosaic/app/](../../grammosaic/app/) | 所有权、持久化、队列与 HTTP 边界；报告汇集现有记录及原结果 |
| 数据库和模型客户端 | [grammosaic/platform/](../../grammosaic/platform/) | 不依赖应用工作流；编码约定复用独立文献基础 |
| 工作台装配与导航 | [frontend/src/app/](../../frontend/src/app/) | 研究切换、操作台／显示器与来源返回 |
| 页面功能与可视交互 | [frontend/src/features/](../../frontend/src/features/) | 候选、测量、资料、分析、结果、助手与来源 |
| 通用控件与 API | [frontend/src/shared/](../../frontend/src/shared/) | 共用研究元素、HTTP 客户端、生成类型与研究保存 |

## 当前依赖与共享边界

`data/measurements/` 已实现新的测量定义、来源绑定、观察、解释、采用及冻结输入核心。来源读取直接从源表和 CLDF 声明构造，保存使用调用方显式提供的 SQLite 连接；没有依赖旧卡片或启动独立服务。定义、共享解释和来源探索已接通前端与 Agent，原生／代码派生登记及材料采用已接通，正式准备与模型输入已保存实际定义、解释、范围和样本；本批未改安装资产或发布，见[测量核心](data-modeling/measurement-core.md)。

数据计算与读取不依赖账户、助手或建模流程；模型组合数据事实。资料摘要由数据层提供，带模型规格的共同样本摘要由建模层组合。
`modeling/methods` 不依赖应用执行队列。文献读取与搜索不依赖离线生产，生产流程可复用读取工具。
助手通过应用入口使用研究状态；前端消费同一领域事实，不重算科学标签和有效性。

关系、纳入、概率、预测与数据读取从各责任模块直接导入。固定加工取输入直接调用 `read_observations`，不先计算完整描述；当前科学核和自动后处理保留。

`app/http.py` 装配服务和路由，`app/storage.py` 定义应用表。权限、外部输入和持久化资产在边界验证；同次操作复用已核验对象，跨事务仍检查状态变化与停止。
研究内容入口见[工作台对象](app/workspace.md)，科学执行边界见[应用契约索引](app/README.md)。接口变更同步修改生产者、消费者和生成类型，不保留只为旧产物服务的兼容实现。
`frontend/openapi.json` 由应用导出，`frontend/src/shared/api/generated.ts` 由它生成，不手工维护第二套类型。

`research/transforms.py` 保存普通加工产物和降维计算，`ReductionRow` 保留一次分解，取用轴后沿原 `TransformRow` 进入准备和模型输入。`ReductionResult` 与助手读取同一计算；读取、换 focus 与再次取用不重估。

兴趣与选定材料入口均保存普通 `ResearchDelegation`，`initial_materials` 只记研究起点；实际方法与结果沿 targets／输入保存。材料与方案建议统一创建，提问统一 `research.ask`，用户答复沿原委托接续。知识 registry 只管理内容，工具 schema 通过 `tools(names)` 独立取得；没有新的研究调度层。

`app/reports.py` 在现有数据库的 `ReportRow` 中保存 HTML 及生成时采用的材料，读取时不重新计算。引用只保存原身份与渲染需要的值，不嵌套复制旧报告或预测抽样。列表、HTTP预览和助手阅读通过单次多路径 JSON 投影分别取得摘要、原HTML和叙述／结果身份／记录；不加载整份材料。正文结构和原数值图分别由 `app/report_narrative.py`、`app/report_figures.py` 组织，共用同次加载的结果；类别两两对比使用矩阵，精确数值按需展开。解释及人工更正仍沿助手任务／产物和 `MemoryRow`，报告与助手共同取用，不另建记录系统。报告在独立窗口中生成、预览和下载；研究路径呈现保存的研究判断和纠正。

`research/claims.py` 与 `research/memory_contracts.py` 定义图表、报告、研究记录及助手共同使用的判断、记忆和纠正契约；助手直接消费，不拥有第二份定义。

`research/records.py` 统一重要研究内容与纠正关系的读取，复用 `MemoryRow` 保存新发现／理由并连接已有权威指导与实际产物。助手记忆、图表说明、报告与路线读取同一条目，正文按需取得。

`research/path.py` 从现有保存事实投影研究工作及关系，HTTP `/researches/{id}/path` 与助手 `workspace.path.read` 共用读者。节点的 `role` 区分实际分析、比较、报告、理由、发现与普通记录／材料；开放代码按有效产物声明和保存判断识别科研用途，不按标题或工具类型猜测。`features/research-history/` 负责思路投影、稳定布局和局部阅读，材料引用与文件取用链不画入研究路线。原对象和讨论快照继续复用，未新增图数据库或阶段管理层。

路径及共同记录的身份字段合并为多路径 JSON 提取；报告关系只取原结果、判断和引用位置，不读取其证据值与抽样内容。共同记录读取跳过空任务交付，利用任务内已保存的工具回执排除仅推导代码指向时不需要的非代码大产物；实际主张的绑定与去重继续读取权威证据。报告编排只保存引用和材料快照，新的共同判断由记录保存入口产生。核查节点沿原任务保存的处置关联共同记录，修订与质疑使用明确原记录关系；依据相同的报告只在显示投影中分组。保存 JSON 仍须由数据库解析，投影减少重复工作，但不等于已有大对象已从存储中消失。

这些约定帮助理解当前实现；经过讨论的重设计可以改变对象、接口和依赖组织。
账户／研究归属主要用于区分研究内容并避免误操作，不据此扩建商业多租户、重并发或复杂治理机制。

## 修改与并行工作

小改动直接沿调用链完成。子代理任务应划定不重叠路径；共享 API、类型和配置改动由统筹统合，避免同时写同一文件。
技术手册由统筹本人维护。科学规则只有一个权威实现：例如数据负责分类拓扑，建模负责数值依赖，前端负责绘制与联动。

`tests/` 按领域组织；跨领域复用资料统一放在 `tests/fixtures/data/`、`modeling/`等子目录。文献领域测试已迁入独立项目；当前数据接合测试仍有6处直接互导待整理。研究链测试按所验证的行为命名。
`data/` 是安装资源，`runtime/` 是账户、研究和运行产物；不属于普通源码清理范围。可配置的目录见[部署指南](../operations/install.md)。

## 开放代码

`research/code.py` 与 `code_http.py` 提供研究拥有的 Python／R 运行、停止及原文件读取。`CodeRunRow` 保存状态和输入，runtime 的 code-runs 保存脚本与产物。执行使用已安装的 bubblewrap 与环境，默认 30 秒，同步最多 120 秒，`background=true` 最多 3600 秒，沿原任务接续并可停止。`research/code_inputs.py` 通过具名文件提供公开测量、原表、指定对象属性、已存材料、固定配对、样本检查、冻结准备及其他已有产物。`resolved_files` 保存文件来源和读取方式，完整数据进入代码沙箱。同次执行的相同材料请求复用一次读取。`assistant/tools/handlers/code.py` 也支持将已读证据解析成 JSON 输入。

独立资料入口是 `data/exploration/reader.py:read_observations`，`explore_data` 在它之上组合描述与分页；测量语义与原值解码统一在 `data/measurements/semantics.py`。`data/samples/domain.py` 读取已有固定配对与原／采用属性，完整建表复用相同对应索引和属性。`data/exploration/sampling.py:select_sample` 独立产生候选、可用性原因与完整成员，描述统计消费它，取成员不再反过来调用整套描述。完整建表只服务现有关系方法，开放代码不必先建立方案或准备。

`data/exploration/code_measurements.py` 将代码声明的测量映射为 `TransformProduct`。`research/code_measurements.py` 核对每份声明的测量输入文件及输出锚点，复用 `product_storage`、`TransformRow`、`material_for`、`publish_materials` 保存。HTTP `/code-runs/{id}/measurements` 与 `code.measurements/save_measurement` 共用读写。原探索、正式准备和模型输入沿锚点取值，并区分明确缺失和未覆盖对象。持久化方法 `code` 记录实际来源，固定加工表单继续列出可直接配置的加工方法。

`app/Workspace.tsx` 通过 `AnalysisWorkspace` 按具体分析组织方法、执行与结果；`features/analysis/ResearchResults.tsx` 只读其实际代码运行、图形和模型。全研究待讨论事项继续由助手／进展承载，不猜测分析归属；其中 `CodeRunsPanel` 展示原图，文件与运行记录按需展开。`useCodeRuns` 统一刷新，阅读选择仍保存于 `ViewState.code_reading`。`research/record_views.py` 从共同记录投影 `ResearchFinding`，代码图形沿 `code_views.read_findings` 验证运行及artifact，模型结果／领域图形沿 `/researches/{id}/records?target_kind=...&target_id=...` 验证确切对象。摘要、专业指导、质疑及替代关系均来自原记录，不推断意见采用或把旧异议移给新判断。前端保留用户所选解释，全文和并列修订沿原记录读取；当前对象切换不改变已打开窗口的讨论身份。`actions.pending_questions` 复用原提问／选择和可回答条件，助手通过原任务与 question ID 接续；回答、暂缓及后台变化刷新显示器。

`research/code_views.py` 从 `*.view.json` 的原 CSV 列、单位与对象声明解析原生条形、区间、散点与曲线；`NativeCodeView` 消费同一读者。讨论引用 `kind=code` 保留运行、文件与确切源行／图形对象，后台核对同研究归属。图形的 `members` 明确对应已保存领域图的原对象键；估计不自动当作语言或社会。`replaces` 只更新同项分析的原视图，保留原引用。

`research/code_views.py` 保存图形定义、解析原 CSV 与对象选择并读取判断；`research/code_figures.py` 只把同一 `ResolvedCodeView` 渲染为静态 SVG。`app/code_reports.py` 复用这套解析和绘制，或通过 `research/visualization_figures.py` 导出原保存领域图；报告冻结实际数据及图，不重新查询或计算。`report_narrative.py` 在发现旁呈现原图表。代码后台执行复用现有数值executor，assistant/tasks/code_continuation.py沿原任务完成接续；没有新建研究模式、调度平台或第二份研究状态。

## 可直接调用的领域视图

`research/visualizations.py` 在 `VisualizationRow` 保存所选材料与一次完整 `ExplorationResult`，复用原 `read_exploration`，不新建代码运行或计算队列。`research/http.py` 与 `workspace.visualize/visualization.read` 共用该读写；`workspace.read` 返回视图目录。创建回执与整图讨论共用紧凑样本概况，完整几何和观察只供实际绘制／所选原对象读取。

`DomainVisualization` 复用 `FrozenRecordMap`、`ExplorationTopology/ClassificationForest`、`ExplorationDescription` 及其构成条形图。`DescriptiveSampleSite.reasons` 直接沿样本读者保存的原因输出，缺失图按它选择成员。`VisualizationReference`、讨论快照与 `VisualizationPosition` 沿原证据导航、连续阅读和助手附件进入，不维护第二份试验状态。图形读取不改变方案；原材料变化后另存新图，`replaces` 只表示图形更新。

独立图形保存沿 `research/code_views.save_chart`，以原CSV生成views目录中的显示定义；`handlers/charts.py`与前端编辑器共用它。直接材料加工／范围操作由`handlers/materials.py`进入原共享变换与材料保存，前端与助手使用同一直接材料接口；各加工页的输入与编辑内容保存在ViewState，不再经过唯一试验写入链。

## 前端功能归属与加载

`features/analysis/` 组织具体分析的方法、执行与结果，`features/code/` 提供开放代码产物、原生图形与编辑器，`features/report/` 负责报告生成与完整阅读。研究记忆样式归助手；小型保存报告预览供原引用直接读取，不加载完整报告面板。

`app/useAnalysisSessions.ts` 管理已访问分析实例及每项分析的阅读上下文，`Workspace` 保留整体导航和装配。切换或收起分析不卸载原草稿。完整报告首次打开时加载，随后保持挂载；ECharts运行代码在图表可见时加载，图形配置更新和卸载沿原组件生命周期处理。PDF阅读继续使用独立按需入口。

## 有边界的 Worker

`assistant/tasks/workers.py` 保存子任务并提供创建、读取和停止，复用 `TaskRow` 与 `AssistantRuntime`。`tools/worker_scope.py` 限制子任务工具和修改对象，`tasks/context.py` 提供独立任务上下文，`workflows/delivery.py` 定义候选交付。`worker_continuation.py` 与原 `background_work`、代码接续共用完成和停止身份，无独立队列。`WorkerStart.purpose=readability` 沿同一执行链提供独立交付阅读；`context.py` 隔离作者背景，`worker_scope.py` 只开放报告与图形读者，返回仍用原worker_output。Worker 对话不进入主助手近期对话，输出不自动进入 `research/records.py` 的正式判断投影。工作状态详情展示子任务，普通助手会话列表只显示主任务。

## 独立科学审阅

`assistant/tasks/reviewers.py` 从当前科学对象生成审阅节点，合并未覆盖变化，沿 `workers.py` 创建只读 Reviewer。主循环在实际调用边界刷新；主动咨询及处置入口为 `research.review.request/resolve`。两阶段装配位于 `tasks/context.py` 和 `runtime.py`，初读意见写入原任务，第二阶段以新循环读作者论证。`worker_scope.py` 同时限制发现与实际调用，防止初读直接装入作者记录和报告。

Review 的执行、结果与处置索引存在原任务表，实际科学核查或修订仍由共同研究记录保存。完整叙述报告通过同一节点检查确认审阅状态，进度稿不受影响；原完成通知、停止和失败接续通路复用。工作状态详情显示初读关注、最终问题及主助手处置。

## 并发工具回执的短写事务

`assistant/tasks/store.py:TaskStore.write` 在数据库写事务前完成产物 JSON 编码，事务内核对任务状态和代次，按原 `(task_id, ref)` 直接保存完整产物与事件。普通回执只加载任务元数据及冻结审阅配置；实际状态、来源或交付变化才读取／更新完整任务内容。重复产物不先用 ORM merge 载入旧大 JSON。文献来源仍保存并更新，冻结审阅进度沿原契约处理。停止与迟到写入检查、原5秒锁等待和事务原子性不变，没有新增写队列或重试层。

研究结束阅读由 `research/delivery.py` 的 `/researches/{id}/delivery` 投影提供：沿 `ReportRow` 与最新研究委托共同提交的最终报告关联定位原报告，仅取保存时结束判断、当前判断状态和原产物入口。工具回执晚到或未写入不会遮蔽已提交的交付。`features/report/ResearchDelivery.tsx` 在路径页呈现，`Workspace` 复用原跟随、结果导航与报告窗口。没有第二份交付存储。
