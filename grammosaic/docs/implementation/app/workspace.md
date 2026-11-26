# 研究内容与多方案工作台

研究内容由 [research/objects.py](../../../grammosaic/research/objects.py) 定义，
[research/workspace.py](../../../grammosaic/research/workspace.py) 保存，
[research/http.py](../../../grammosaic/research/http.py) 提供直接操作入口。
浏览器和助手使用同一服务；没有按开发会话划分的资源共享副本。

## 研究内容

| 内容 | 保存与含义 | 修改影响 |
|---|---|---|
| 当前目标 `question`、`goal_origin` | 当前研究方向及真实保存来源；原始消息不随目标修改 | 单独更新研究目标不重写各方案问题或实际计算输入 |
| 材料架 `bag` 与引用目录 `materials` | `Material` 保存独立身份、measurement、名称与本侧范围；材料身份独立于测量、范围与解释，adoption指向确切采用，名称是展示属性；bag 仅保存材料 ID 与顺序 | 加工产生新材料；范围默认编辑当前采用，save_as_new另存；移出架不删除被方案／消息引用的材料 |
| 上传资料 `files` | 保存原件的身份、用途、哈希与可读状态；内容按需从研究内原件读取 | 上传不启动分析；代码执行冻结原件，文献读件保留实际页／行，见[用户上传资料](research-files.md) |
| 专业指导 `requirements` | 原意、提出者origin、整理者recorder、实际消息及材料／方案／试验指向；空指向表示整项研究 | 修改保留原修订，撤回保留记录；默认助手读取当前有效内容和确切record_id，原消息及历史按需读回 |
| 选择理由 | `exclusions`（kind/id/reason/origin）和方案 `choice_reasons` | 排除按材料或整个测量明确设置／解除，普通移出不创建排除；方案值变更后清除已不适用的理由 |
| 建议 `ProposalRecord` | 目标方案、局部改动、依据、处理状态 | 提出时不改方案；采用调用同一方案保存入口 |
| 独立探索 `exploration` | 材料／草稿 ID、共同样本选择及分页 | 后端从材料推导范围，不接收独立范围写入 |
| 加工页面 `view.processing_pages` | 保存有序材料 ID、操作类型、显示状态及草稿；首次编辑捕获input_materials及其采用 | 收起保留草稿；预览与实际加工使用同一副本，范围保存／另存沿材料入口执行 |
| 已存试验 `trial` | 保留原材料草稿、focus 和原加工配置 | 显式恢复时保存原输入并打开对应加工页 |
| 降维计算 `reductions` | 共同状态保存计算摘要及已取用轴，`workspace_reductions` 保存完整预处理、系数、得分与原观察 | 读取不计算；取用轴生成普通加工变量，同一轴重复取用复用原身份，不采用方案 |
| 分析 `ResearchAnalysis` | `payload.analyses` 保存标题、问题及原方法／执行／代码／图形 ID；首次实际工作自动登记或明确追加 | 查看／收起不修改归属；方法更新保留旧执行 ID，不挪走其他分析对象 |
| 方案 `WorkspacePlan` | 问题与目标、原变量、可未完成的采用定义和所需读数；一项研究可有多份 | 只修改该方案，版本用于避免覆盖同方案编辑 |
| 未完成委托 `delegations` | 原请求、真实来源、对象指向、可空方案、任务、后台等待与反馈 | 普通 `research` 可在没有材料或方案时开始，局部回复结束后仍可继续；单次解释与研究最终交付分别核对实际产物 |
| 数值产物 | 原准备、规格修订、模型输入、运行与结果 | 保持实际身份，不随后来的方案变化而重挂 |
| 研究记录与报告 | 原任务／产物及人工记录组成解释；报告保存生成内容和当时材料 | 纠正继承原对象；研究继续编辑不改写已生成报告 |

从材料架移出只改变成员列表；目录和既有方案不删除。明确排除一份范围材料用 material ID，排除整个测量用 measurement ID，发布和候选采用共用此规则，不能静默恢复。改名只更新目录展示名，已发送内容与实际输入保留当时快照。

选择与建议的共同类型和逻辑见 [research/choices.py](../../../grammosaic/research/choices.py)。持续要求保存当前文字和该条目的版本，来源由实际用户入口或有效助手任务填写；一轮临时请求仍属于任务，不自动提升为持续要求。删除变量和保存方案都可不填理由。`SaveWorkspacePlan.reason/evidence_refs` 是本次操作的说明，不是一份可编辑的 `choice_reasons` 副本：服务把它关联到实际改动；只补理由时关联当前整个方案。后来改变相应内容会移除旧的当前理由，原建议／消息继续保留原说明。

建议的局部改动直接使用方案类型，例如一个 X 的表示、材料选择或输出阅读偏好。它保存所针对的当前值及有关变量、Y、集合；采用时重新核对这些内容，保留无关编辑，不以研究总版本阻止操作。方案建议引用确切保存材料；`pending/adopted/dismissed` 由操作保存；尚待采用但已不适用的建议读取为 `outdated`，读取本身不写库。采用和不再考虑都不启动准备或计算。建议可从共同列表跨轮读取，不需要原助手任务仍在运行。

`WorkspacePlan` 是两端共同读写的采用内容，`SaveWorkspacePlan` 同时用于 HTTP 和助手 `workspace.plan.save`。保存不要求方法完整；共同保存入口通过 `research/plan_defaults.py` 复用现有 `design_defaults`，将缺少的起始先验／依赖设置及已采用 X 的表示写入同一方案，保留明确指定的值。原二元 0/1 的 Y 沿原编码映射；多类别事件、无法确定的尺度等研究选择仍可未定。`variables` 中的社会 X 都参与模型，备用材料留在背包，执行表单不另存启用列表。

| 内容 | 当前字段 |
|---|---|
| `POST /goal` | 修改当前研究方向，保留真实来源，不改变原发言或已有输入 |
| `POST /delegations` | 从明确请求开始普通研究，无须先有变量或模型方案 |
| 问题与回答目标 | `question`、`objective.kind/focus_variable_ids/detail` |
| 来源引用与角色／表示 | `variables` 的确切 Material 引用；科学字段沿其 measurement；`definition.y_id/y_codes/terms` |
| 资料与范围 | `definition.society_collection_id` 保存社会集合；只读 `WorkspacePlan.scope` 由已采用材料推导，语言按谱系、社会按 Area |
| 模型设置 | `definition.intercept_prior/parameters` 与各项的表示、先验；现行观察模型与依赖组成由方法确定 |
| 希望读取的结果和检查 | `outputs` 的解释尺度、两两对比、先验／后验预测和 ESS；表示阅读需求，不声称已计算，也不改变现有计算安排 |

前端本地保留输入过程中的文本缓冲。界面和助手使用同一方案保存契约。数值边界通过 `to_execution_design` 要求完整选择，再从原准备补入真实来源，形成实际执行规格；该规格属于计算，不是另一份可编辑采用值。

`prepare` 和 `compile` 只接受操作身份和目标方案版本，从已保存内容取 Y、集合和设置。准备不要求事件、解释项和先验完整；自动集合实际解析后保存回同一方案。`compile` 不从请求体、旧运行或隐藏默认值补值，不启动拟合。界面开始使用 `plans/{id}/start`，从当前保存方案接续完整执行，不传临时规格或伪造助手消息。

保存时仅在材料身份、顺序、实际内容、Y 和社会集合一致时保留准备关联，范围变体按确切材料身份处理。保留原准备后，表示或先验等 `definition` 改动解除当前执行规格关联。标题、问题、回答目标和输出阅读偏好不改数值绑定。移除变量同时清除它的角色／表示和关注引用，其他变量与参数保留。原准备、输入与结果不删除、不换挂。

## 直接操作

基址 `/api/researches/{research_id}`：

| 方法与后缀 | 用途 |
|---|---|
| `POST /bag`、`DELETE /bag/{material_id}` | 加入／移除研究候选 |
| `PATCH /materials/{material_id}` | 修改材料名称，不创建新科学身份 |
| `POST /exclusions`、`DELETE /exclusions/{kind}/{id}` | 明确排除或解除；解除不自动入架 |
| `POST /requirements`、`POST /requirements/{id}/remove` | 保存／修正专业指导及其适用对象；remove 撤回当前指导 |
| `GET /proposals`、`GET /proposals/{id}` | 读取建议和当前适用情况 |
| `POST /proposals`、`POST /proposals/measurements` | 提出方案局部修改／背包候选 |
| `POST /proposals/{id}/resolve` | 采用或不再考虑建议 |
| `PUT /exploration` | 保存探索条件 |
| `POST /exploration/read` | 从安装的原资料读取变量覆盖与分页观察 |
| `POST /exploration/map` | 同一查询一次返回完整地图观察、描述和分类拓扑 |
| `GET /plans`、`GET /plans/{plan_id}` | 读取明确方案 |
| `POST /plans`、`PATCH /plans/{plan_id}` | 新建／完整保存方案 |
| `POST /plans/{plan_id}/prepare` | 为这份方案准备资料，保存关联后派发 |
| `POST /plans/{plan_id}/start` | 一次明确开始：复用匹配的 ready 准备，或准备后自动接续模型输入、运行与解释 |
| `POST /plans/{plan_id}/compile` | 将设计绑定到该准备，保存可执行规格；本操作不拟合 |
| `GET /trial`、`POST /trial/discard` | 读取或明确丢弃原保存草稿 |
| `POST /trial/save-materials` | 恢复原草稿时按原版本及所选 item_ids 保存确切输入，相同内容复用 |
| `GET /material-scope-options` | 读取安装分类节点与社会 Area，供具名范围选择 |
| `GET /transforms/{variable_id}` | 读取固定加工参数和原观察 |
| `POST /materials/transform`、`POST /materials/scope` | 按确切材料加工或编辑范围，save_as_new另存，普通加工生成材料，降维先保存计算 |
| `GET /reductions/{calculation_id}` | 读取保存的 `ReductionFit`，不重估、不读取当前 focus |
| `POST /reductions/{calculation_id}/materials` | 按一基序号选择成分，使用保存得分生成或复用材料 |
| `POST /delegations/{id}/stop`、`POST /delegations/{id}/resume` | 停止原工作及后续交付，或继续读取已保存产物；不重新计算 |
| `POST /report` | 按当前研究及可选方案保存 HTML 进度快照；正式报告窗口通过助手提交写作请求 |
| `POST /delegations` | 从真实研究请求建立普通持续委托，无需先选材料或预建方法；正常首条兴趣消息同样进入该委托机制，无独立自动研究入口 |
| `GET /reports`、`GET /reports/{id}` | 列出报告摘要，或读取原身份、标题及保存 HTML 的预览投影 |

保存和计算请求携带操作身份；相同请求重试返回原回执，不改成最新方案。准备和规格绑定在写入时核对实际方案及准备，不能将外部读取期间被替换的准备挂回当前方案。
读取原数据在写事务外完成。不同方案可以排队，实际数值计算仍由现有单工作线程执行；浏览和无关方案编辑不被全研究锁阻止。

准备只要求原变量、明确的语言 Y 和一致的社会集合，不要求事件编码、先验或完整模型。`workspace.plan.prepare` 与 HTTP 使用同一入口，自动集合解析后将实际集合和 Y 保存到方案；已有非空选择不能被不同准备请求静默替换。准备完成后沿原任务生成资料概述，用户要求拟合时才进入模型执行。

直接开始使用 `StartWorkspacePlan`，回执含真实准备及已建立的规格／任务。原开始意图保存到现有准备绑定与委托，`initial_analysis.resume` 复用既有队列接续；浏览器不承担后台编排。显式按钮记录为 `user_action`，不制造聊天消息。停止后迟到完成不继续；新的明确开始可创建新准备，原停止记录保持。重复原操作只返回原回执，不能重新开始。实际方案或研究方向改变会阻止原请求的后续执行。



## 独立探索的单位

[data/exploration](../../../grammosaic/data/exploration/) 按每个变量的原来源分别返回覆盖和观察。
语言侧按原语言记录、社会侧按原社会记录计数；分类范围采用原记录的 Glottocode，尚未进行模型所需的跨来源配对。
社会集合缺少完整名录时明确说明分母范围，不能把已观察社会当成全部可能社会。
分页 `total` 是观察行及无观察占位的数量；实际单位数见各变量 `coverage.units`。重复原观察保留，不凭非空值推断模型支持。

`ExplorationResult.topology` 返回查询范围内原语言记录的完整分类闭包，分页只影响 observations。语言身份用原 `object_key`，同 Glottocode 的不同原记录不合并；真实节点、祖先和未知映射沿已安装 Glottolog 与读取资产保存。只有社会变量时不凭社会注释构造语言总体。前端复用 `ClassificationForest`，助手 `exploration.read` 保留节点／边数量、语言数与原来源摘要，不把完整绘图数组塞入工具正文。

地图与普通探索共用科学读者；地图用一次全范围调用替代逐页重算描述和拓扑。启用地图时不并发读取普通表页，原观察表从完整响应本地分页，范围和变量变更才重新读取。失败可重试，过期响应不能覆盖新范围，不发布部分地图作为完整总体。

这一路径用于先认识资料。准备后的单宽表、同一社会共同有效条件、模型纳入及数值支持仍沿现行领域规则读取，不能用独立探索覆盖率替代。

## 助手与界面接续

消息的 `references` 可同时附变量、方案、探索、实际输入、关系结果、预测检查、宽表和纳入对象。
宿主保留发送时的相关内容；写入时读取明确方案并检查变化和停止状态。浏览位置不决定工具读写对象。
变量完整定义由源身份按需读取；方案附件另保存当时实际规格修订。原始请求、附件和后台接续来源相互区分。
用户要求修改并运行时，开始操作可以采用同一任务、本代次实际保存的相应方案回执，不依赖“最后修改的方案”。

分析工具产物保留各自的原绑定，结果正文与 HTTP 返回的科学值相同。来源导航和研究记忆使用每条产物的实际参数、绑定和保存对象，不借任务页面恢复身份；同一轮讨论多份结果时，各条解释仍指向各自的原输入与规格。

编译和开始执行时，`PlanOut.workspace_plan` 保存采用时的方案内容；它属于实际分析的来源，不是可编辑副本。当前方案解除执行关联后仍可从这份来源找到原分析。`workspace.read` 按需返回当前研究 `value`、实际 `analyses` 和已保存报告的 `reports` 元信息；数值和研究记录继续沿原读者取用，不塞入每轮默认上下文。

具体分析的「查看方案」直接呈现助手保存的原问题、材料角色、模型组成及选择理由，并可将该方案附入讨论。研究者可要求助手调整材料或方法。

`SourceExploration` 按确切材料读取原资料。`MaterialProcessingWorkspace` 按有序材料和操作类型打开，加工草稿随该页保存。已有试验草稿可从分析目录明确恢复，按原版本保存所需输入，再把设置带入加工页。`Relationships` 按选中输入或结果的原绑定读取对应准备。`continuity` 保存原阅读和返回位置。报告见[事实报告](reports.md)。模型比较使用原两侧结果及同样本资格。

降维沿 `TransformMaterials` 的 `reduction` 方法区分 pca／mca／famd。`research/transforms.py` 在写事务外执行计算，保存一次 `ReductionFit` 及摘要。`select_components` 读取保存坐标，在短事务内保存普通 `TransformProduct`、对应材料和轴的测量身份。同一轴再次取用复用产物。助手停止仍在提交时核对。原估计范围、来源与嵌套观察随成分冻结进准备。

加工页面草稿保存有序材料、方法、估计依据和名称。执行请求提交当次确切输入及方法。`TransformSummary` 保存 `input_variable_ids` 与 `method`，完整产物另存原始依赖和嵌套输入观察。准备与模型输入投影实际保存值。

助手执行或委托等待后台工作时，前端同步刷新共同研究内容，工作结束再取得最后状态。材料、方案和委托从共同研究内容读取，页面草稿随浏览位置保存。

委托由 [research/delegations.py](../../../grammosaic/research/delegations.py) 保存在 `ResearchRecord.payload.delegations`，不新增表或队列。新研究初始问题只创建普通助手任务。用户明确要求自主推进并完成研究时，助手引用真实当前请求中的授权原文登记持续委托，不能用生成的归纳替换用户原话。用户明确启动某项分析时，沿该项分析的交付要求保存局部委托，不将其扩成整项研究。实际准备／计算行的 binding 和交付任务携带 `delegation_id`，后台提交后接续原任务链；重复或过期反馈不创建第二份交付。普通研究的一轮回复后回到 `active`，已有后台工作仍为 `waiting`；前端结合任务实际状态区别正在执行与可继续。普通研究不要求先有结果才允许恢复。等待澄清时回答原对话；显式停止后只允许明确恢复，迟到任务不能改写研究。单次结果解释仍只读原产物；主循环的局部回答、等待和最终交付分别核对实际工作与交付要求。

[autoresearch.py](../../../grammosaic/research/autoresearch.py) 是所选材料的便捷启动入口，创建与兴趣启动相同的普通 `research` 委托。原选择保存在 `initial_materials`，后续可在真实请求内继续检索和加工，不形成永久材料白名单；方法设置沿 targets 记录。`background_work` 从实际准备、拟合、代码和预测检查行汇总未完成工作与通知，一项完成即可接续；不能用最后一个等待指针覆盖其他工作。开始和排队分处事务提交前后；报告保存时关联原委托并完成工作，不在委托另存一份报告 ID。前端选择、进展和报告读者消费同一对象。

`Delegations` 直接显示共同状态中的原要求、等待内容和反馈，独立于当前对话。后台说明通过原交付任务查看，不抢走新消息焦点。方案的研究问题、目标、变量或定义变化会阻止旧方向的后续动作；已经完成的原产物仍可明确继续交付，标题和无关浏览变化不阻断。

`ResearchChoices` 提供可收起的持续要求与建议列表，主动刷新不依赖活动任务。采用前先保存当前编辑，再调用共同采用入口；若编辑使建议不再适用，保留编辑并返回具体原因。原选项回复使用 `adopt_proposal` 引用同一提案，替代仅处理测量的独立采用路径。

`ResearchElement` 通过浏览器原生拖拽将研究身份及 `ResearchObjectReference` 传入助手。输入区核对传输对象，保留原参数并允许移除。发送时沿 `references` 初始化任务，范围保存、准备、开始和停止各自使用独立入口。

`POST /references/read` 接收同一 `ResearchObjectReference`，沿发送时使用的原读者返回只读对象内容，不创建任务或写研究状态。前端 `ReferenceReading` 共用于待发预览与已发 `TaskOut.references`；后者直接读消息保存值。探索选集通过 `object_keys` 解析原查询及共同样本变量的原观察，保留重复观察与同码不同原记录；宽表选集通过 `row_ids` 解析完整原查询，独立于显示分页。`ExplorationSelection.coverage_scope` 与 `WideDiscussionSnapshot.summary_scope` 均为 `query`：变量覆盖和资料汇总仍属于完整查询，只有 `members` 是精确选择。现有助手上下文／讨论读者直接消费这些附件，不增加鼠标、页签或地图视野上下文。

## 观察选集与描述读取

观察页保存确切材料 ID 和读法。`sample_variables` 可以固定较大的共同样本以阅读子集。

描述沿 `POST /exploration/read` 返回完整查询的 `descriptive`，分页只影响原观察。单变量使用各自有效记录，联合阅读使用指定共同样本。范围由确切材料提供。树和地图点选用于原对象高亮。

正式消息冻结明确附件的原范围和对象。早先已保存的 `trial_focus` 仍可随原消息读取。


## 加工产物进入准备与执行

`PreparationService.create_in_session` 根据研究拥有的产物身份解析变量和实际社会集合，在任务绑定中冻结所选产物。执行时向 `prepare_analysis_wide` 传入该快照；单宽表及其读者保存派生定义、观察和来源。原变量仍经原目录验证。方案的全部范围条件通过 `ResearchDesign` 进入模型规格与共同样本筛选，不在助手或前端另算一套规则。

## 材料范围与执行

用户界面和助手通过同一 ResearchService 提交方案。[plan_adoption.py](../../../grammosaic/research/plan_adoption.py) 保存可编辑的材料清单和模型定义。判断准备是否仍可用时，只比较定义中实际采用的结局、预测项及对应材料，并核对社会集。例如，材料架仍有 X₂，将模型从 Y ~ X₁ + X₂ 改为 Y ~ X₁ 会解除旧准备关联。仅修改备选 X₂ 的范围时，Y ~ X₁ 的执行关联仍然有效。

[preparation_adoptions.py](../../../grammosaic/research/preparation_adoptions.py) 读取所选材料当时的采用并写入准备快照。[plan_execution.py](../../../grammosaic/research/plan_execution.py) 负责准备、编译和启动，沿已保存的准备与模型输入接续计算。[operation_receipts.py](../../../grammosaic/research/operation_receipts.py) 供写入入口核对重复请求。已有分析按自身绑定读取冻结样本与结果。

语言材料按谱系节点包含或排除，社会材料按 Area 包含或排除。另存范围时验证实际目录并规范化祖先冗余，未知组、全部和空范围分别保存。`ResearchExplorationQuery` 使用确切材料 ID 与阅读选项，已有草稿引用可沿原身份读取。

方案 `scope` 为材料派生的只读摘要，`definition` 不再有独立范围。执行前谱系分支编译为确切 Glottocode 条件，保留未知成员含义，再交给现行准备／数值读者。多个同侧材料范围不一致可暂存草稿，但不能准备或执行。方法、似然和拟合算法不因材料身份变化而改变。

加工使用所选材料的范围。产物保存参数估计、实际覆盖和 `input_materials`，原分布比较沿确切输入材料读取。图形共同覆盖读取描述层同一次计算返回的 `common_member_keys`。

## 讨论中的具体指向

`trial` 引用携带 `draft: TrialContent`（variables、focus、transform_draft），可以来自未保存编辑，不要求试验 ID 或版本。服务核对所属材料、测量和草稿内部指向，保存发送内容与后续读取所需材料；不保存为当前试验、不改架上成员、不改共享材料名称或模型方案。`exploration` 引用保留确切材料、描述条件、选中记录与可选 reading。后续读取使用发送快照，当前页面切换或编辑不改变原讨论。

普通消息和加工草稿附件沿当前明确讨论对象发送。明确方案引用仍沿现有方案保存路径。普通 `research` 委托可接收原后台结果，带原输入归属及当前研究内容进入接续。

直接材料加工由 `TransformMaterials` 给定有序的保存材料和方法，沿 `transforms.execute` 保存产物。普通加工直接生成材料，降维保存 `ReductionRow` 后再显式选取成分。另存范围与原结果各自保留实际材料身份。

## 当前阅读状态

`ViewState` 保存实际页面和原对象的阅读位置。`center` 可取 `overview`、`exploration`、`processing`、`analysis`、`candidates`、`preparation`、`source`。`reader_return` 表示来源窗口返回的原现场。`processing_pages` 保存按有序材料定位的加工页及草稿，`active_processing_id` 定位当前页。具体分析用 `active_analysis_id`、`open_analysis_ids` 和 `analysis_section` 定位，方案和报告不再各占一个固定页面值。

`analysis_scroll`、候选选中项、来源页码和助手显隐仍有实际消费者。阅读保存只更新 `view_version`，研究内容版本及输入、结果绑定保持不变。HTTP 与前端类型由同一契约生成。


## 稳定材料与确切采用

`measurement_adoptions`保存当前采用，`measurement_adoption_contents`保存被引用的不可变采用内容。当前材料的`adoption`携带材料身份和内容摘要，工作副本直接沿用确切引用；用户无需填写这些字段。当前API仍提供材料解释读取和保存，`materials.scope`默认更新原ID，`save_as_new`明确另存。

`ResearchExplorationQuery`、`TransformMaterials`与`ScopeMaterials`可携带`input_materials`读取工作副本，否则读取当前保存材料。来源一致性、研究归属和对象侧别在操作边界核对。发送附件保存原内容，当前修改不会改变旧讨论。分析编辑引用当前材料，实际准备在创建任务时冻结；修改已入模材料会解除可编辑方案的旧准备绑定。仅修改备选材料时，方案更新其工作副本并保留执行关联。已有任务和结果继续引用原输入。

## 意见与实际操作

`research/operation_basis.py`解析可选的操作理由、确切指导记录与已有发现，并复用`MemoryRow`保存实际操作的推进理由。材料解释记录采用前后引用；范围、工作副本和加工记录原输入与真实输出；代码记录指向保存运行以回读完整输入，避免复制大表。原生加工、降维和代码保存均在成功事务中登记，重试复用原事实。

`PrepareCurrentSelection`与`CreatePreparation`在准备输入中固定操作依据，记录实际提交而非计算完成。`prepare_plan`传递真实操作者；`start_plan`将实际排队／接续关联到具体准备或运行。任务失败与停止仍由原任务状态负责，指导没有自动完成标记。历史指导更新不会改写已经发生的操作。

`SaveRequirement.author`区分Agent自己的判断和代记用户意见。代记用户时校验`source_message_event_id`属于本研究真实用户输入，允许引用先前轮次的意见，保存原话及双方身份。普通界面操作不用提供这些Agent字段。HTTP、助手和前端SDK共用契约，未新增操作面板。


## 派生测量的加工事实

原生加工、取用降维轴及代码登记共用派生定义和产物。定义提供输入含义、实际规则、输出单位／类别与适用条件。产物分别保存`estimation_status`、可空的估计和应用成员、逐项输出；代码参数与成员未声明时保持空值，并保留作者声明依据。固定加工不读取共同样本来伪造估计事实，降维仍按指定估计范围拟合。

加工概览优先供给定义、状态和对象数量，完整参数／成员及直接观察按需读取。连续加工通过确切输入定义引用读取已保存产物，单份产物只记本步操作；准备冻结共享依赖字典，不递归复制祖先。用户继续使用原有查看、加工和保存动作。

## 删除确认

永久删除保留原子事务、账户归属、研究版本与幂等回执。浏览器30秒超时不表示后台事务已取消。发生网络／超时错误后，前端最多4次读取研究摘要列表，每次最多3秒、间隔2秒；目标消失即确认完成，不重复提交DELETE。仍无法确认则保留列表及原operation_id，用户主动重试沿用同一操作身份。认证或服务错误按原错误报告。

2026-11-17真实旧研究删除后已不存在且有成功回执。发布前备份中该研究有1,152条任务事件（179,435,264字节JSON）和148份工具读件（120,134,141字节JSON）；共享磁盘繁忙时只读扫描分别耗时37.508秒与10.495秒。原实现超时后仅即时回读一次，可能看到尚未提交的旧研究，过早要求重试。本轮修复确认接续，未改变科学资料保存或永久删除范围；没有逐语句删除耗时，磁盘数据用于定位原因，不当作删除性能基准。

开放代码首次创建分析时，工作台沿用研究标题。具体计算步骤的名称用于运行记录。通过已有分析保存入口可单独命名该分析及其研究问题。部分旧分析继承了首项运行的名称。当分析名与首项运行同名，且没有独立研究问题或方案时，打开具体图形的页签使用图题，悬停可见原分析名。目录与存量对象保留原名。
