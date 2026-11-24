# 资料准备、单宽表读取与纳入分析

准备服务位于 [preparations/](../../../grammosaic/app/preparations/)，独立纳入应用位于 [relationships/](../../../grammosaic/app/relationships/)。当前准备格式为 `analysis-wide-preparation-v1`，保存 `wide.csv`、`preparation.json` 和 manifest。`source_preparation_id` 与 `preparation_id` 指向同一宽表内容，`preparation_job_id` 是研究拥有的应用任务；内容身份与任务身份分别校验。

当前默认 `research_data_root` 指向相邻新数据项目，准备使用新来源观察与十四组固定配对，EA066 与 BirdRichness 等跨 dataset 测量按共同社会集成员关系选择集合。任务内额外保存 `context/context.json`，含原生对象、两端 Area、Glottolog 分类节点及补充 EDGE 根路径；保存读取使用该文件，不依赖当前公共来源。旧准备仅保留原格式读取，不能用当前公共资料补造缺失的采用信息。

## 方案与准备

工作台使用 `POST /api/researches/{research_id}/plans/{plan_id}/prepare`，按该方案自己的变量、明确的 Y 和集合准备资料。选择候选只进入背包，不自动准备。
`preparations/current` 是显式材料的后台入口，可带 `workspace_plan_id` 或 `material_ids`。不带方案时按所选测量解析本研究唯一采用；存在多份范围／解释必须明确材料，不能猜选。正式准备使用一个受支持来源的语言 Y 和所选社会 X，也支持无 X 的语言模型；社会空间分析仍需明确社会集合。自动集合只能由变量确定唯一启用集合。

创建任务的事务保存 `ExecutionInput`，包括实际采用的定义／解释引用、材料范围和执行参数；任务绑定保存对应完整内容。后台读取已冻结解释，应用语言／社会各侧范围并保存真实样本。准备头保存定义、解释、实际采用与范围排除原因，模型输入继续保存实际数值贡献和参数。当前材料变化不会修改原准备。继续已绑定准备直接使用其冻结输入；显式发起新准备时解析当前采用。读取结果沿结果引用定位原运行和输入。

创建任务及方案关联先共同提交，再派发。不同方案可以排队；开始新的准备不停止另一方案原任务，原输入不随后来的方案编辑变化。相同操作返回原回执。

队列记录阶段进度、停止与失败。单独请求准备概述时，`ready` 后调度只读概述，任务、委托状态与 `overview_task_id` 同事务保存，提交后执行。概述失败保留在交付任务和委托中，资料仍保持 `ready`。直接开始该方法时，准备完成后沿原委托排队模型输入与运行。普通研究可收到原准备及后续作业的各项完成通知，并在原委托范围内继续。

助手在同一用户消息下登记多项资料概述时，原对话结束后等待这组准备各自到达终态，再提交一份合并答复。答复沿各自的任务和代次回读已就绪资料，保留停止、失败或方案变化的分支原因。若整组没有就绪资料，系统直接在原对话记录各分支原因。若全部由用户停止，只记录各分支状态。组内各方案仍有独立的准备任务与状态。共同答复不代表各方案已使用同一样本。普通研究同一轮登记的多项纯资料准备也共同交付完成通知，后台分析继续沿其原作业推进。

ready 保存与读取通过 `FrozenPreparationReader` 构造绑定，分别保留原 automatic／explicit 请求和实际集合，不把自动选择回写为用户原请求。读取核对归属、ready 状态、原目录、代次与内容身份；返回前重新核对状态。停止拒绝迟到提交，重启不自动重新计算。

## 读取资料

基址为 `/api/researches/{research_id}/preparations/{job_id}`，下列读取均为 POST。

| 后缀 | 请求 | 响应 |
|---|---|---|
| `/wide/overview` | `WideSummaryRequest` | `OwnedWideOverview`：schema、summary、availability 和完整范围的 rows |
| `/wide/schema` | `WideRead` | `OwnedWideSchema`：测量、解释引用及范围排除目录 |
| `/wide/measurement` | `WideMeasurementRequest`（含 variable_id） | `OwnedWideMeasurement`：原准备的完整定义、解释、引用与 numeric |
| `/wide/summary` | `WideSummaryRequest` | `OwnedWideSummary` |
| `/wide/page` | `WidePageRequest` | `OwnedWidePage` |
| `/wide/classification` | `ClassificationRequest` | `OwnedClassificationTopology` |
| `/wide/export` | `WideRead` | CSV |
| `/availability` | `WideRead` | `OwnedAvailability` |

[读取请求](../../../grammosaic/app/preparations/read_requests.py) 共用 `source_preparation_id`、可选 `preparation_id`、`expected_generation` 和 `query`。`query.variable_ids=null` 表示全部，空数组只看 Y，省略 Y 时自动加入原 Y；scope 使用 family roots／社会 Area。summary 可带 specification；没有规格时不声称实际模型样本已确定。page 使用 offset／limit，返回 next_offset。

availability 只判断固定配对的测量共同可用性，坐标和谱系要求由实际启用的模型组件分别检查。它在分页前形成当前范围配对／语言的权威标签，调用方不能从当前页、非空值或连接数重新推算。宽表汇总、可用性和模型支持的科学规则由领域读者维护。

准备地图使用 overview 一次打开原资料、计算一次可用性并复用于全部行标签，表格在返回的完整范围内分页。它代替绘图时逐页重复打开和校验源文件；原分页接口继续用于按页读取的调用方。没有跨请求缓存，归属、代次、内容、范围和停止检查沿原读取边界保留。

classification 额外接收 `language_ids`：null 为全部，空数组为空，给定列表与原查询范围取交集。返回原 nodes／edges／languages 和显示起点 `display_root_ids`；缺祖先不跨断点连边。新准备读取研究内已冻结的 Glottolog 节点，旧准备沿原绑定核对安装表；分类森林与分析枝长树分别表达。

其他准备读取包括 binding、options、source-location。设计与原来源的绑定只由内部执行逻辑调用，界面无需投影另一份方案。`FrozenReviewService` 由 HTTP 和助手共用；模型支持通过 `plans/{plan_id}/support-review` 读取，贡献与结果来源沿关系输入入口读取。没有逐观察来源包时如实说明，不能补造来源。

准备后的助手概述只使用冻结 schema、summary 和 availability。定义明细通过 `data.wide_measurement` 按需读取，不再从当前公共变量补装另一套含义。

浏览器使用 [wide SDK](../../../frontend/src/shared/api/wide.ts)；助手调用 `grammosaic.app.preparations.wide.read`，透传同一个 owned 包。来源与原记录校验由共同服务承担。

## 独立纳入分析

基址为 `/api/researches/{research_id}/inclusions`，下列操作均为 POST。

| 后缀 | 请求 | 含义 |
|---|---|---|
| `/start` | `StartInclusion` | 明确请求准备、拟合及可选预测检查 |
| `/{job_id}/result` | `InclusionRead` | 原纳入结果 |
| `/{job_id}/members` | `InclusionMembersRequest` | 原成员及分页 |
| `/{job_id}/source` | `InclusionSourceRequest` | 原来源 |
| `/{job_id}/predictive` | `InclusionPredictiveRequest` | 读取原预测检查 |
| `/{job_id}/predictive/start` | `StartInclusionChecks` | 明确开始既有拟合的检查 |

start 需要 `operation_id`、`relationship_input_job_id`、`relationship_input_id`，可明确指定两个正态先验。默认 `predictive=true`、`draws=300`、`seed=20261014`。只补做检查时指定 prior／posterior／both，复用原输入和拟合；读取失败不触发计算。

`JobOut.kind=inclusion`。`input_job_id/input_id` 指原关系输入，`inclusion_input_id` 是独立纳入输入，`content_result_id` 是纳入结果，`result_handle` 使用纳入 job ID。查询和停止沿 `/relationships/jobs/{job_id}` 与 `/stop`；计划任务列表包含纳入工作。检查失败保留原拟合，状态与 errors 如实返回。

读取显式带 `inclusion_input_id` 与 `content_result_id`；members 加 query／offset／limit，source 加正式 location，predictive 加 kind。预测响应为纳入 S，不是语言 Y；不输出纳入 ESS，也不宣称偏倚已校正。纳入结果不交给关系 OR 渲染器。

前端使用 [inclusions SDK](../../../frontend/src/shared/api/inclusions.ts)，助手通过同一应用服务 start／read／start_checks。输入与结果由开始流程保存并绑定原关系输入，客户端不接受任意文件路径。

显式 `WideDiscussion` 与 `InclusionDiscussion` 捕获原请求和成员，返回使用 [DataPosition](continuity.md)。普通消息背景来自后端研究对象，当前分类分支高亮只是本地浏览状态。

## 原格式存量读取

旧宽表缺少当前采用字段时，使用 GET `preparations/{identity}/retained/schema`、`retained/rows`、`retained/wide.csv`，参数 `content_id`为原准备内容身份，rows支持 offset／limit。保持原字段和 CSV 字节，核对归属、代次、原内容和文件哈希，不自动接入新模型。

旧模型输入可下载 GET `relationships/inputs/{identity}/retained/archive.zip?input_id=...`；旧结果为 `relationships/results/{identity}/retained/archive.zip?input_id=...&content_result_id=...`。下载原 manifest 及其登记的 JSON，不重解释旧参数；原 RDS／CSV 仍保存于研究目录，下载时也核验登记文件。当前类型化数值读取保持原有科学要求。
