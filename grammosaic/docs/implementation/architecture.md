# 代码地图与维护入口

Grammosaic 保存一次研究的对象、采用与成果。资料、文献与统计三个独立包可由应用或研究代码直接调用。跨项目修改先确定改变的是共享科学规则，还是某次研究使用该规则的方式。[总体设计与科研基础分工](../system-design/research-framework.md#研究应用与三个科研基础项目)

研究运行时通过[输入读取](../../grammosaic/research/code_inputs.py)解析本次实际使用的资料。[工作区](../../grammosaic/research/code_workspace.py)保存脚本修订，[执行记录](../../grammosaic/research/code_environment.py)保存所用软件和输入身份，[科学量读取](../../grammosaic/research/code_results.py)从运行原件取得结果。独立统计包也提供[数值运行及文件核对](../../../research-methods/docs/execution.md#execution-and-frozen-files)。

## 按维护任务找源码

| 需要改变什么 | 从哪里进入 |
|---|---|
| 来源定义、语言与社会配对、Glottolog、EDGE 或 Area 赋值 | [research-data 的消费接口](../../../research-data/docs/consumption.md)，项目内的[资料适配](../../grammosaic/data/)负责将来源接入研究 |
| 变量召回与排序、文献检索与原文 | [变量索引](../../grammosaic/assistant/variables/)、[变量检索设计](variable-retrieval.md)、[research-literature 读取接口](../../../research-literature/docs/reading.md) |
| 材料与加工、样本及执行 | [研究层](../../grammosaic/research/)、[研究契约](research-contracts.md)、[计算输入与执行](data-modeling/computation.md) |
| 样本流失、缺失与辅助变量估计 | [样本形成](../../grammosaic/data/exploration/formation.py)和[缺失诊断](../../grammosaic/data/exploration/missing_diagnosis.py)核对原始单位。[插补总体](../../grammosaic/research/imputation_population.py)读取冻结范围与配对，[插补工具](../../grammosaic/research/imputation.py)接入[统计方法](../../../research-methods/docs/imputation.md)和[遮盖验证](../../../research-methods/docs/imputation-validation.md)。 |
| 估计、预测检查和比较 | [统计组件](../../../research-methods/README.md)负责计算，[预测检查](data-modeling/predictive-checks.md)说明检查对象及适用条件。分析方法和结果的交付由[工作区执行](../../grammosaic/research/code.py)与[报告读者](../../grammosaic/app/report_science.py)衔接。 |
| 助手循环、上下文、工具与用量 | [执行与读取接口](assistant-runtime.md)及[助手实现](../../grammosaic/assistant/) |
| 上传文件、文献解析与研究内引用 | [文件接口](app/research-files.md)、[准备上传文本](../../grammosaic/research/upload_text.py) |
| 桌面工作台、材料视图与阅读排版 | [布局与排版](frontend/desktop-layout.md)、[设计变量](../../frontend/src/styles/tokens.css)、[研究栏与目录](../../frontend/src/app/WorkspaceNavigation.tsx)、[研究图首页](../../frontend/src/app/ResearchOverview.tsx)、[材料视图](../../frontend/src/app/MaterialDesk.tsx)、[面板](../../frontend/src/shared/WorkspacePanel.tsx) |
| 研究图、研究记录与讨论接续 | [跨区域导航](frontend/workspace-navigation.md)、[工作台装配](../../frontend/src/app/Workspace.tsx)、[共享目录](../../frontend/src/features/research-history/useHistoryCatalog.ts)、[研究图](../../frontend/src/features/research-history/InquiryMap.tsx)、[按轮阅读](../../frontend/src/features/research-history/ResearchTimeline.tsx)、[研究活动](../../grammosaic/research/activities.py)、[来源导航](../../grammosaic/app/evidence/navigation.py) |
| 报告、保存与发布 | [共同研究契约](research-contracts.md#报告证据和发布)、[版本保存与交付](../../grammosaic/app/reports.py)、[图文生成](../../grammosaic/app/report_rendering.py)、[正文核读](../../grammosaic/assistant/tasks/report_publication.py)、[HTTP 入口](../../grammosaic/app/report_routes.py)、[报告阅读窗口](../../frontend/src/features/report/ReportPanel.tsx) |
| 账户、接口类型与应用存储 | [应用装配](../../grammosaic/app/http.py)、[数据表](../../grammosaic/storage/workspace.py)、[OpenAPI](../../frontend/openapi.json)及[前端接口](../../frontend/src/shared/api/) |

## 研究记录与应用入口

工作台和助手可以发起同一种研究操作。研究层决定该操作读取哪一份材料、修改哪一条记录，以及保存哪些依据。接口负责识别操作者、解析请求和返回结果。离线复核一条记录时，可以直接使用研究层的读取函数。

| 职责 | 入口与边界 |
|---|---|
| 传输与服务装配 | [应用入口](../../grammosaic/app/http.py)管理服务生命周期与发布切换时的请求。[工作台路由](../../grammosaic/app/research/workspace_http.py)与[助手路由](../../grammosaic/app/assistant_http.py)分别接收研究操作和任务请求。FastAPI 与 Starlette 依赖限于应用层。 |
| 研究事实及工作台状态 | [研究服务](../../grammosaic/research/workspace.py)组织操作与事务。[工作台状态](../../grammosaic/research/workbench/state.py)描述可恢复的研究视图。[消息](../../grammosaic/research/user_messages.py)保存真实提问的来源与当时引用的研究对象。当前浏览位置变化不会重写这些引用。 |
| 数据解释与材料版本 | [测量存储](../../grammosaic/data/measurements/store.py)读取定义、解释和采用记录。[版本读取](../../grammosaic/research/material_versions.py)核对研究归属及采用内容，[探索输入](../../grammosaic/research/exploration_inputs.py)解析显示列和限定样本所需的列。数据层无须了解任务或界面状态。 |
| 报告与原件 | [报告内容](../../grammosaic/research/report_content.py)定义段落与引用位置，[报告证据](../../grammosaic/research/report_evidence.py)查找原件、交付代次与正文核读记录。[报告服务](../../grammosaic/app/reports.py)负责组织交付。独立读取引用位置不需要生成整份报告。 |
| 存储与通用设施 | [账户表](../../grammosaic/storage/accounts.py)和[研究表](../../grammosaic/storage/workspace.py)定义持久化结构。公共[数据模型](../../grammosaic/platform/contracts.py)、[时间](../../grammosaic/platform/time.py)和[正文解析](../../grammosaic/platform/prose.py)按各自职责导入。 |

[结构检查](../../scripts/check/structure.py)核对导入方向，包括函数内的局部导入。研究层可以使用存储与科学数据接口，不能反向依赖应用入口或助手调度。新增读取需求时，先核对已有研究对象是否已保存所需事实，再决定要增加的查询。

## 跨层变更

以研究中的配对纠正为例，共享配对规则由数据项目维护。研究者在某次分析中接受一条代理配对，修订产物及其适用范围保存在研究中。需要修改界面的选区时查图形读者；需要改变哪些记录进入分析时查材料采用与冻结；需要改变估计公式时查方法包。三种改变分别以原图元、原输入和数值结果核验。[操作与产物](research-contracts.md)

HTTP 类型由应用导出并生成浏览器类型；面向模型的工具契约另由工具注册与分派组成。修改同一研究操作，应同时检查界面和工具调用是否读写同一研究对象。模块命名使用 Python 小写下划线、R 小写下划线加 `.R` 扩展名、React 组件 PascalCase 及 hook 的 `use` 前缀。安装与测试见[操作指南](../operations/README.md)。
