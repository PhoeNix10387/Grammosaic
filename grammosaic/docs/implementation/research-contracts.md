# 共同研究对象的读写契约

这里列出修改应用时需要同时核对的生产者、读取者与身份字段。概念解释和实例见[系统设计说明](../system-design/README.md)。具体 HTTP 请求类型以[接口契约](../../frontend/openapi.json)为准。

各类对象的权威来源、直接依赖及已保存资料的引用规则见[研究对象与操作边界](research-object-boundaries.md)。

注释、比较判据和编码表的版本与材料采用各有独立的作用域。[研究笔记、分类版本与采用](research-knowledge.md)说明本研究、个人留存和其他研究的权限边界，以及如何比较实际引用的行与分类。

## 问题与概念

[研究接口](../../grammosaic/research/http.py)在每项研究的 `/api/researches/{research_id}` 下提供以下操作。工作台与助手共用[问题和概念的读取及写入逻辑](../../grammosaic/research/inquiry.py)。

| 操作 | 读取或写入范围 |
|---|---|
| `GET /history/work` 的 `inquiry` 字段、助手的 `workspace.read(part="inquiry")` | 初始提问、各问题和概念的当前版本、分析用途与所引位置、已发布报告、研究材料和共同样本中保存的测量版本。目录保留选区位置，原表内容按需读取。 |
| `POST /inquiry`、助手的 `workspace.inquiry.save` | 一次提交一个问题或概念的完整内容。新建时省略 `subject_id`，起始 `expected_version` 为 0。修改时指定该对象及编辑所依据的版本，保留仍有效的关系。 |
| [`GET /history/turns`](../../grammosaic/research/history_turns.py) | 从原消息、保存的测量与样本、加工与采用记录、成果、问题和判断的版本变更生成时间索引。无消息的工作也可以单独定位。返回轮次、总数及下一页位置。正文按各原件地址读取。 |
| `GET /history/work` 的 `items` 字段 | 每项保留实际目标和活动归属。代码成果的 `artifact_category` 沿用已保存的文件分类，`figure` 表示图，`table` 表示可读数表，`work` 表示运行或其他成果。读取具体文件需要同时使用运行标识与原文件名。 |
| `GET /inquiry/{subject_id}/versions` | 按版本倒序返回该对象在本研究中的记录，含内容、来源和保存时间。 |

问题的 `related_ids` 记录由本问题发起的关联，两端均可浏览。概念的每项 `readings` 绑定测量的 `id` 和 `digest`，并保存选择理由、可说明的范围与已知局限。

[问题的直接依据](../../grammosaic/research/question_evidence.py)写入 `evidence_uses[]`。每项含原件位置 `target`、用途 `purpose`，可选角色 `role` 和标题 `title`。角色与分析用途共用。提交时只解析新增的原件位置。同一位置可以承担不同角色，删除一项关系无需重新打开原件。无须先建分析或判断。

问题通过 `uses[]` 记录分析用途。每项 `AnalysisUse` 以 `analysis_id` 指定分析，`purpose` 说明用途。可选的 `role` 区分待解释的结果（`subject`）、比较起点（`reference`）、支持（`support`）、核查（`check`）、适用限制（`limit`）和反例（`challenge`）。省略 `table` 时关联整项分析。要指向其中一处成果，按下表填写 `table`（`AnalysisReading`）。

| 读取范围 | 定位字段 | 核对依据 |
|---|---|---|
| 整张表或图 | `run_id`、`artifact_name` | 运行属于指定分析，文件是该次运行可读的表或图。 |
| CSV 记录 | 另加 `row_indices` | 按表头后的逻辑记录从 0 起算。第 7、8 条数据分别为 `[6]`、`[7]`，排序、筛选和分页不改变原行位置。 |
| 原生图中的图元 | 另加 `selection_ids` | 标识须出自所引的 `.view.json`。图元与 CSV 行分开定位。 |
| 图元中的成员 | 在图元位置上加 `member_focus` | 成员表可来自另一运行。按所选图元的[成员绑定和比较范围](#开放代码图形与原行)核对。 |

同一问题内按分析、所引位置和角色三者区分用途。可以分别引用同表的两行，也可以将同一行用于支持和核查。行或图元的排列顺序不区分用途。完整提交中重复同一组合会被拒绝，修改 `purpose` 文字不能使两项成为不同用途。写入时仅对新增位置[核对原件](../../grammosaic/research/code_views.py)，同一文件的多处读数合并读取，成员范围仍按各自图元分别核对。

每次写入在同一事务内追加对象版本和操作回执。重发同一操作返回原回执，基于过期版本的新修改返回冲突。来源由工作台按提交身份记录，助手写入关联当时的任务与消息。编辑最近一条消息时，随原任务撤回的变更按该轮新增的记录定位。对象版本与研究说明的版本各自独立。[操作回执](../../grammosaic/research/operation_receipts.py) · [本轮变更](../../grammosaic/research/turn_changes.py)

`GET /history/turns` 按原消息定位讨论。同一任务内按来源消息和执行代次区分请求，后台接续沿已保存的来源任务和代次回查。用户追问即使带有父任务，也保留独立轮次。没有明确归属的判断或工作单列。关键词与日期同时约束同一条事件，`matches` 标示命中项，分页保留完整轮次。消息原文、附带对象和公开的过程说明由 [原文读取接口](../../grammosaic/research/history_reading.py)提供。已撤回的执行代次、内部任务消息和报告草稿不进入讨论索引。

保存的加工或降维结果通过 [`base_materials`](../../grammosaic/research/history_work.py) 列出来源材料的名称、标识和当时采用的版本。可按来源名称检索。版本取自该次操作的输入。若加工时还对工作副本做了筛选，材料版本只说明当时采用的范围，具体筛选和计算条件仍以加工记录为准。

读取指定版本或批量读取材料摘要时，`scope_labels` 只补充这些版本实际提及的 Glottolog 分类名称，供阅读时对照。分类名称查询按批合并，查询不可用时保留原编号。名称取自当前安装的分类目录，不进入采用版本或筛选规则。类别名称按本次材料的纳入次序从保存的测量定义读取，工作副本变更类别时不得沿用原顺序的标签。

`notes` 保存本次读取所见的判断及其用途。采用、异议、修订等事件按决策记录的版本还原当时的问题表述。`scopes` 根据同一判断在每个问题下的当前用途给出状态、理由及后续判断。`later` 仅列出明确关联问题的后续澄清。`views` 绑定该轮交付的分布视图及选区。读取索引不写入新的判断或活动。

`GET /history/work` 的 [`inquiry.findings`](../../grammosaic/research/inquiry_graph.py) 由当前记录生成。`positions` 保留每个有效或需复核的判断用途，`analysis_ids` 指向所讨论的分析，`cited_analysis_ids` 与 `cited_records` 标明证据关系。`readings[]` 沿用判断所引的 `RecordTarget`，包括代码产物及其选区、原文段落和共同样本的整张交叉表位置。`comparisons[].index` 定位原记录的 `/key_comparisons/<index>`，分子和分母按各自绑定读取。分析的 `figures` 和 `tables` 由运行与产物目录提供，不能仅凭目录中有某张图就认定判断引用了它。

### 随答复保存的变化

工作台在交付事务中确定 `discussion_only`，并把同一个值写入任务和结果事件。判断依据包括本次执行实际保存的问题、判断和成果变化。仅切换关注的问题、回读原件或接续已有活动不会单独产生研究进展。新问题和有依据的发现可以先于分析出现。

答复的 `report.claims` 中，`basis="operation"` 说明执行过的操作，`program_fact` 表示计算得到的研究观察。操作说明留在答复中，不生成判断，也不能用作判断引用。其他条目保留原列表的位置。因此同一答复在两项观察之间说明一次操作，第二项观察仍由 `claim:3` 指向。工作台不根据句式或附件类型推测其中的科学含义。

[发送任务](../../grammosaic/assistant/tasks/store.py)接收研究者明确选中的 `inquiry_id`，否则沿用所接续答复的问题。手动切换问题、从先前答复的建议填入草稿和围绕原话另起讨论分别使用其对应的来源。建议的 `reason` 说明要解决的疑问，`consequence` 可说明不同结果对解释或之后选择的影响。

主助手可以在最终答复的 `finish.direction` 中提交以下变化。工作台从模型实际读到的版本、当前任务、代次及消息定位原件。

| 操作 | 问题及适用范围 |
|---|---|
| `open` | 建立独立问题，无需先建立活动。 |
| `branch` | 从指定问题开出可独立作答的关联问题。新增用途属于分支，复核已有判断只作用于所指的原问题。 |
| `clarify` | 同一问题的意图发生澄清。保留概念、分析和原件关系，说明改变的理由与原证据可用范围。 |
| `focus` | 转向已有问题。可附分析及其用途，单纯定位不增加版本。 |

`finish.direction.analysis` 接受一项用途或一组用途。同一答复可以把同一分析的不同读数分别用于比较、核查和限定范围。[交付时](../../grammosaic/research/discussion.py)按分析、位置和角色查找该项。三者相同则更新这项用途的说明，位置或角色不同则追加，其余用途保留。需要解除某条关联时，通过 `workspace.inquiry.save` 提交调整后的完整问题及所依据的版本。解除关联保留原件。

`judgments` 引用已保存的判断，或以 `claim:1` 起的一基序号指向同一答复的 `report.claims`。工作台解析到同一条记录，再调用[判断写入逻辑](../../grammosaic/research/judgment_decisions.py)。`research.record.save` 的 `targets` 与 `motivates` 指向工作或材料，来源原段及消息使用 `evidence_refs`，所依赖的其他判断使用 `related_record_ids`。

同一判断可用于多个问题，且每个用途可以分别修订。工作台在筛选本步的研究上下文后，按[问题和判断记录](../../grammosaic/assistant/tasks/discussion_scope.py)保存助手看到的决定版本。当前问题的判断来自 `inquiry.findings`，共用分析的判断用途来自 `research_memory.entries[].question_uses`。从共用原表发问时即使没有选定单个问题，助手仍可明确指定其中一个已展示的问题。仅有问题标题、原表或历史用途不能授权修改现行判断。

比较方案的 `record_id` 和计算依据的 `record_ids` 可以引用同一项研究里已交付回答中的判断，也可以引用单独保存的判断。[读取依据](../../grammosaic/research/records.py)使用原判断标识，保留其所在答复的证据和适用范围。操作完成提示不构成科学判断。将一项判断列为比较对象不会改变它的采纳状态，也不会生成一份新的判断。

持续线程中，`research_memory.entries` 保存判断的当前表述、适用范围和复核状态。`research_memory.record_links_in_focus` 按同一判断标识列出与本次读取对象相交的证据位置和关系。切换图表或原表行可以改变这组位置。移出当前视野不撤销原始引用。专家纠正、判断用途或适用范围发生变化时，线程仍接收更新后的判断，压缩后重新取得当下的判断及证据关系。

已交付答复的 `direction` 保存问题标识、当时版本与标题。重入时按标识查当前内容。问题版本冲突时保留现有版本和答复，停止写入依赖旧版本的变更。指向分析的引用失效时，仍可保存意图澄清。判断按提交顺序逐项核对，每一项只改变指定问题下的用途。相互独立的有效项可以保存，同一用途的第二次修订须依据第一次修订后的状态。

交付同时提交答复及有效变更。实际写入遇到可修正的分析或判断引用时，系统撤回本次尚未提交的写入并释放锁，在同一会话中返回通过的序号和可补正位置。助手有一次[补正引用](../../grammosaic/assistant/workflows/direction_repair.py)的机会。正文、判断内容、处置方式及已通过的引用保持不变。最终提交仍依据原先读取的版本核对。未解决项通过 `direction_notice` 说明。专家决定和版本冲突不交给助手自动重试。被替代代次的答复不能写入问题或判断。

## 材料、采用与执行

### 加工草稿与浏览位置

工作台读取一项研究时，`processing_drafts` 给出仍可编辑的[加工草稿](../../grammosaic/app/research/processing_drafts.py)。同一组材料可以对应多套未完成的方案。每份草稿以研究标识和页标识定位，用自己的 `revision` 核对修改。查看、命名或另存方案均不改变已生成的测量。应用规则时另外确认实际使用的材料和计算条件。

| 操作 | 写入与冲突处理 |
|---|---|
| 保存加工规则 | `PUT /api/researches/{identity}/processing-drafts` 每次提交一份 `page` 和一个 `operation_id`。新草稿从修订号 0 开始。范围、原码及其类型、成分、名称与有序输入参与比较。相同编辑可以确认当前修订。页签和来路不构成新的编辑。 |
| 并发修改与放弃 | 同一版本出现不同编辑时返回 `409 processing_draft_conflict`。修改可另存，放弃需重新核对。以 `discard=true` 放弃后清空内容并保留修订号，旧窗口不能写回已放弃的原稿。回执保存请求摘要与确认版本，重试同一操作不再修改草稿。 |
| 保存位置 | `PUT /api/researches/{identity}/view` 按 `view_version` 核对。打开的加工页只引用标识。普通位置请求省略 `continuity`，由[服务端](../../grammosaic/research/workspace.py)保留现有书签与批注。工作台只有在普通位置请求被明确拒绝且版本落后时才自动刷新并重试一次。 |

| 写入 | 读取和使用 | 必须保持的关系 |
|---|---|---|
| 研究者或助手修改材料采用 | 探索按指定材料读取，样本和执行各自保存本次采用 | 一个来源可以有多个材料。读来源定义时指定来源，读一次采用时指定材料；历史执行读取冻结版 |
| 开放代码或加工产生新测量 | 研究材料、探索、共同样本与实际计算沿同一测量读取 | 新测量保存直接输入、原对象键和加工含义。需估计参数时，记录估计范围、应用范围和产出值的成员 |
| 研究采用形成计算输入 | 工作区按选定修订、挂载与参数执行，产物按该次运行定位 | 编辑脚本或更换材料不改写既有执行的观察、值状态、计数单位和原件 |

配对和计数的研究选择由样本形成及采用记录表达。调整估计方法，修改脚本相应部分并保存修订。比较多项候选前明确要求一致的是分析总体、训练成员、评分对象，还是三者。只修改区间算法时，应核对样本、估计目标和点估计仍然一致。改变纳入条件时，应另存新成员范围、已退出成员及原因。

[研究材料](../../grammosaic/research/materials.py)和[采用变更](../../grammosaic/research/adoption_changes.py)决定当前可用的内容。[样本形成](../../grammosaic/research/sample_design.py)读取已指定的材料与约束。[计算输入与执行](data-modeling/computation.md)根据所选对象冻结实际执行的依据。

[问题的材料用途](../../grammosaic/research/question_materials.py)由 `material_uses` 引用确切的 `adoption`，说明用途、角色和已有理由。同一材料在同一问题下只采用一个版本，其他版本可以列为候选或备选。修改问题时省略此项保留已有联系，明确提交空列表解除关联。形成样本时，`question_id` 将已选列中有采用关系的材料绑定到对应版本，其他列按实际选择读取。回执 `question_adoptions` 仅列受该问题约束的列。向 `measurement.read` 传入 `material_id` 与 `adoption_digest` 可读取当时的解释、范围及类别。

「加入研究」将所选来源变量保存到 `materials`，并在 `bag` 中固定。取消固定只移除 `bag` 中的标识，仍可从「全部材料」使用该材料。按材料或整个测量排除会同时取消相应固定，解除排除只撤销指定限制。旧样本、来源记录和说明仍可查，新样本在保存时复查所涉限制。覆盖查询涉及被排除的测量时仍返回来源计数，同时注明未冻结的原因。单独的反事实方案须在 `counterfactual` 中说明理由并列全本次试用的已排除材料。其受影响样本另存，连同原排除依据一起读取。原限制保持生效。

可复用测量的[交付](../../grammosaic/research/shelf_delivery.py)要求取得已登记的具体版本和正确的来源或派生类型。附件留存的读件、搜索候选、同名材料和临时文件不能替代指定版本。撤回一项要求只改变该项委托，原材料的保留与排除另行处理。

### 语言与社会的对应及复用

语言—社会共同样本先按参照库和社会集[确定每个社会的对应](../../grammosaic/data/exploration/pairing.py)，再连接测量。`exploration.form` 的 `matching_language_source` 和 `exploration.read` 的 `query.matching_language_source` 可指定 `grambank` 或 `wals`。未指定且未沿用配对时，在所选语言材料的对象来源中先取 Grambank，再取 WALS。参照库须有相应语言列。同一来源有多列时，所有列提供的对象键均参与定位，材料范围和可用观察按列判断。调整列序不改变候选配对或缺失原因。

公共测量覆盖 `data.connections(kind="coverage")` 同时包含两种语言库和社会测量时，用 `language_source` 指定参照库，实际选择见 `summary.matched_sample.matching`。只有一种语言来源时，该参数只核对所选来源。仅比较两个语言库时无需指定配对参照。指定 `society_collection_id` 须有相应的社会测量。[公共测量覆盖](../../grammosaic/research/data_connections.py)

换测量并沿用对应时，向 `exploration.form` 传入 `pairing_from`，或向 `exploration.read` 传入 `query.pairing_from`。其中 `sample_ref` 指向本研究保留完整形成过程的原样本，可另带来自该样本的 `scenario_ref`。省略方案时沿用原表。读取器按社会键取回[已保存的决定](../../grammosaic/research/pairing_tables.py)，包括没有可用观察、暂不配对或仅保留同码时排除的社会。来源版本、参照库或社会集冲突时停止复用。原表范围外的新社会标为 `outside_reused_pairing`，不自动补配。新样本重新检查各列取值和纳入条件，原样本仍按旧引用打开。

`matching.selection` 区分默认参照、显式指定和沿用原表。`table_ref` 标识该来源版本和社会范围内的具体决定，复用请求使用样本及方案引用。沿用时的 `reused_from` 给出出处，`retained_decisions` 和 `outside_table` 分别统计沿用决定和超出原表的社会数。实际对应数与共同可用数另见质量概览。

`POST /api/researches/{id}/samples/pairing/read` 和 `exploration.pairing` 共享[配对核查](../../grammosaic/research/pairing_review.py)。在 `view=quality` 中可按名称或对象键查到 `society_key`。用原样本和该键读 `view=evidence` 时，`sample_member.language_key`、`chosen_language` 和 `sample_member.fixed_match` 描述本表对应、状态及可用的取舍依据。`selected_language` 和候选的 `fixed_adoption` 只描述库内初选。翻动候选页不改变本表所选语言。

社会原行见 `society_record._source_row`。逐列读取 `measurement_evidence.materials[column_id]` 的全部 `object_keys`、`status` 和 `exclusions`。无对应对象、对象存在但该测量无原观察、有原行但值未定须分别处理。原观察见 `measurement_evidence.observations`，按观察编号、来源版本、表及 `location.ordinal` 回查。`candidate_read` 给出这一候选在样本形成过程中的读取参数。[测量证据](../../grammosaic/research/observation_scope.py)

[配对决定](../../grammosaic/research/pairing_authority.py)按研究问题和原样本生效。试算或设为对照保留当前采用。明确采用新配法会替代原选择，撤回当前选择、对当前选择暂缓或否决会回到原配法。暂缓或否决另一份方案不影响原选择。预览和提交都对照这个问题与样本最近一次决定及问题版本。对同一选择重新试算后仍需使用最新事件作前序。

[用途复核](../../grammosaic/research/pairing_dependencies.py)在原配法与备选、两套备选之间比较实际变化。比例要核对完整分母，按语言分摊时还要检查同一语言下其他社会的权重。缺失选区按当时的筛选条件核对。只依赖社会自身字段、划分也不受配对影响的独立预测保留原结论。预览分别列出新受影响和可恢复的用途。已明确限定到原样本的判断保留原范围；纠正原始事实仍沿证据关系传到各问题。

### 从候选到测量解释

检索按实际使用的渠道记录完成情况。只启用关键词时，无须为未配置的向量通道等待或补试；已启用服务的意外失败保留在检索路径上。卡片的 `definition_status` 区分尚未读、只看过编码、已读定义和核对过原文，适用性意见单独保存。检索状态不决定是否采用。查看某轮答复时只读至该轮的候选，分别按问题和概念展示。同一测量的后一次明确分类替代先前分类，初筛不会取消已有判断。尚未命名问题的初次检索可供后续问题回查。

### 共同样本的保存与使用

`POST /api/researches/{id}/samples/form` 与 `exploration.form` 共享[形成方案](../../grammosaic/research/sample_design.py)。`uses` 按分析提供所需材料，可标记各自的结局。预览返回采用版本与计算范围对应的 `preview_id`。冻结在单次事务内登记各自和共同的成员以及 `design_ref`。重开时只提交 `mode=read` 和该引用。成员名册以 `sample_ref` 定位，具体计数口径另由 `weighting` 约束，方案返回的 `mount` 同时绑定二者。相同成员可服务多个问题和多个口径。跨单位或配对底本的成员不直接计算差集。

同一服务进程内，同时到达的请求可共享同一安装的来源文件校验、分类节点表、表指纹和按数据库读取的语言或社会位置。服务在公开数据核验完成后异步预读分类信息。读取失败时，后续请求可以重试。上述信息不含账户、研究判断、材料范围或观测取值。每次形成样本时仍需检查来源文件是否改变，按本次选择的材料和范围读取记录并确定成员。

研究内的公共测量联合覆盖返回 `summary.matched_sample.sample_ref`，多材料探索返回 `descriptive.sample_ref`。每份样本绑定当时使用的数据版本、列及采用、范围、成员原键、原观察和取值。跨来源配对还绑定安装配对的版本与匹配类型。变更材料后再次探索会按新采用产生相应样本，先前引用仍能打开。

形成方案、[样本估计](../../grammosaic/research/sample_estimate.py)和[敏感性分析](../../grammosaic/research/sample_validation.py)采用相同的结局与分组规则。分组须用另一列类别测量，组码须含非空白字符。只有原定义列出空串、采用的解释确认其有实质含义且保留该码时，冻结列才标明 `empty_string_is_category=true`。这时 `category=""` 指定空串为事件，即使一次也没出现，分母有成员的组仍可得到比例 0。省略 `category` 无法指定该事件。仅凭名称或成员中的空串不能判定它代表零标记。

跨库比较语言测量时，先在各来源列举的语言对象中核对公布的 Glottocode，再判断测量取值是否可用。同一代码须在每个参与来源中各指向一个原始对象。例如，一个来源有两条同码记录，即便其中一条缺少该测量，也不能据此把另一条当作唯一对应。联合覆盖的 `summary.matched_sample.language_alignment` 给出这一条件。需合并方言、按语言层级重配或放宽同码条件的分析，应明确说明对应依据，并分别保留各方案的成员。

形成方案的 `relative_to_joint` 把共同成员按每种用途的列投回原对象键，再与单用成员比较。投回后不能唯一定位时返回 `ambiguous_projection`，单位或配对参照不同时返回 `different_unit_or_anchor`。例如，WALS 81A 和 Grambank GB059 的共同对象可分别按 WALS 和 Grambank 的原键在两边找回。

[样本诊断](../../grammosaic/research/sample_diagnosis.py)先在冻结资料中逐项核对成员、位置、分类路径、分组值和类别。合法条件的交集可以为空。未知条件会报错，即使另一项已选空集。`audit.base`、`base_codes` 和对照组确定参照范围，`complement=true` 只在该范围内反选，`matched_before_complement` 返回反选前的命中数。交叉表的 `column_ids` 仅适用于表及所选格的成员。公共原表回查的 `_source_row` 从 1 起，须为正整数。显式选列须非空且列名唯一。[来源选择与位置](../../../research-data/docs/agent-interface.md)

`POST /api/researches/{id}/samples/read` 与助手工具 `exploration.sample` 共用读取实现。概览只读取依据和计数，成员明细可分页。交叉表指定行列，以实际成员计数，也可返回每个语言等权时的加权量与比例。`exact_only=true` 在已经确定的配对中选取精确匹配，返回该子集的引用。开放代码用 `files[].kind=common_sample` 挂载整批成员，运行输入清单保存所用引用与权重口径。单列覆盖、未计算联合覆盖的读件只有各自的计数。[样本读者](../../grammosaic/research/common_samples.py) · [代码文件](../../grammosaic/research/code_inputs.py)

### 选区比较与名单复用

探索引用省略 `selection_mode` 时只高亮，`selected` 只看选区，`compare` 与其余候选比较。[`POST /exploration/selection`](../../grammosaic/research/exploration_selection.py) 按 `query` 和 `object_keys` 读取两侧的描述统计，不保存名单。指定 `site_indices` 时须同时给出 `common_sample_ref`，位置从原样本的 `sample_sites` 第 0 项起计。版本或对象与位置不符时拒绝读取。两侧按候选位置互补，`shared_objects` 列出两侧共有的原对象，便于核查同一语言的不同社会配对。

两项类别测量的交叉表用 `matrix_base` 表明比例分母。以原查询的列序为准，`joint` 取共同有效的总权重，`row` 取第一项测量本类的总权重，`column` 取第二项测量本类的总权重。显示时转置的表在提交前换回原列序。若仅高亮且选中成员的正权重集中在一格，[助手读数](../../grammosaic/assistant/workflows/sample_feedback.py)的 `selection_in_cell` 同时给出所选成员权重、该格全部权重、参照权重和格子占比。只点中格内一部分成员时，占比仍按整格计算。跨格选区没有单格占比。

[名单接口](../../grammosaic/research/member_lists.py)在本研究内按版本引用读写。助手使用 [`exploration.lists` 和 `exploration.lists.save`](../../grammosaic/assistant/tools/handlers/member_lists.py)，通过 `workspace.reference` 的回执引用传入原选区。

| 操作 | 请求和回读范围 |
| --- | --- |
| 保存名单 `POST /member-lists` | 提交 `title` 和原选区 `source` 或条件 `rule`。同时给出时，两者须选中完全相同的原对象或配对。重复对象无法区分多次观察时拒绝保存。 |
| 保存跨图交集 | `source.member_focus` 以 `records` 指定交集，以 `reference_rows` 保留本侧参照。`alongside` 指向另一处图表读数。两侧须共用成员表的运行、文件、内容摘要和单位。按原行核对交集，并核对交集中各行的对象键。 |
| 按条件重筛 `POST /member-lists/reapply` | 原 `rule` 由 `sample_ref` 和样本诊断的 `audit` 条件组成，不能用成员名单或原表位置代替条件。提交名单 `ref` 与新 `sample_ref`，按列标识核对测量和单位。相同样本返回原版，新样本生成关联前版的名单，允许全部退出。 |
| 回读 `GET /member-lists` 和 `GET /member-lists/{ref}` | 目录给出各版摘要。指定版本可查成员、保存时提供的原图或探索引用，以及相对前版的 `added` 和 `removed`。有条件的名单随 `rule_columns` 返回所用列名和来源类别释义。重筛后沿 `summary.parent_ref` 回到原选区。 |

换测量时把 `member_list_ref` 传给探索查询或代码的 `materials`、`context`、`sample` 输入。[名单对应](../../grammosaic/data/exploration/list_membership.py)按新表涉及的来源对象键核查。`member_list.count` 与 `matched` 都按原名单成员计数。`unmatched` 分列来源不对应、超出范围、配对改变和对应不唯一。已对应但新测量无观察或被排除的成员仍计入 `matched`，可用数另查新样本。

### 编码表的记录对应

`knowledge.compare` 与 `knowledge.contrast` 共用[记录身份判断](../../grammosaic/research/knowledge/identity.py)。同一版原表的投影和保留原键的局部修订，在单位和有序键一致时共用 `key_namespace`。独立录入的表各有自己的编号范围。相同列名、局部行号或相等的值不能证明记录相同。列含义的对应另由 `fields` 等参数说明。

| `identity.status` | 本次读件的含义 |
|---|---|
| `same_source` | 同源且沿用相同记录键，按完整键值对齐。 |
| `declared` | `key_alignment.basis` 说明两版为何共用编号，按各自声明的列序逐项比较。 |
| `mapped` | 另给 `key_alignment.pairs`。只对应列出的一对一关系，未列出的同号记录仍然分开。 |
| `unresolved` | 未确认对应。逐行比较保留两版定义，比例对照分别返回两端估计和分母，不计算共同成员、差值或变化分解。 |

每条对应以 `left` 和 `right` 两个字符串数组提供各自的完整键，保留前导零。两侧键的组成可不同。同一记录在一套对应中只能出现一次。分析单位不同或键含未定值时不能强行声明对应。语言归属可以是观察记录的一项属性，改配语言时仍按原观察键回查两侧各自的记录位置。

## 原件定位与引用查询

表格选区按原件标识、版本和记录位置定位。上传 CSV 或 TSV 的内部行号从表头后的第一条记录数起，起点为 0。工作台显示的表格行号包含表头，从 1 数起。引号内的换行属于同一条记录。一个单元格同时保留列名和所属记录，回读时可查看同一行的其他字段。

[原件位置](../../grammosaic/research/evidence_parts.py)通过 `location_key()` 比较。同一处选区重排表行、图元、成员行或参照行后仍是原位置。运行、文件、列、成员角色和参照范围各自参与定位。位置相同只用于合并入口或识别重复关系，用途、判断和采用仍须分别读取。

冻结样本的一条来源记录使用 `kind="observation"`，`id` 指向样本。`source_record` 的 `column_id` 和 `object_key` 定位列及对象，同时至少保留 `observation_id` 和 `ordinal` 中的一项。按原地址回读时从冻结列中取原码、类别和出处。同一对象有多条观察时不能只凭语言或社会名称选取。

共同样本和形成它的原始观测可以分别引用。引用 `exploration.sample` 的总数、表格单元或成员时，[位置解析](../../grammosaic/research/cited_objects.py)保留相应样本和读数。引用 `view=observations` 的整页时，打开当时读到的对象、原码、注释和出处。指向其中某条记录的链接只打开该条。即使某个对象没有进入共同样本，或该页为空，读者仍能核对这次读取的范围。形成过程、类别限制和关联资料也按当时返回的内容定位。

脚本、标准输出和运行诊断的节选按读取时的回执定位。节选标明起止行，运行中的读件注明当时状态。成功运行的标准输出节选还可以打开该次运行的完整输出。保存的引文不随同一脚本后来的改写改变。

工作台通过 `POST /api/researches/{research_id}/evidence/trace` 提交一项 `RecordTarget`，助手通过 `workspace.read(part="evidence", target=…)` 读取同一位置。[查询结果](../../grammosaic/research/evidence_trace.py)中，`original` 为当前位置的读件，`inputs` 和 `uses` 分别给出直接依据和使用处。继续读取时传入所选关系的 `target`。关系本身保存用途，无需复制原件正文。不同关系的判定见[证据位置与计算依据](research-object-boundaries.md#证据位置与计算依据)。

代码产物在 `RecordTarget` 中以 `kind="code"`、`id=运行标识` 和 `artifact_name` 定位。由问题用途、讨论引用转为证据位置时，`run_id` 对应这里的 `id`，选行、图元和成员范围原样保留。记录、研究图和报告可以指向同一位置。整表引用可用于查找相关记录，仅凭整表引用不能认定判断采用了其中某一行。定位单元格时还需保留 `column`。同名文件在不同运行中分别定位。

助手收到的[问题目录](../../grammosaic/assistant/tasks/discussion_scope.py)给出可直接调用的 `table_read`。短表选区可传给 `code.artifact`。成员参照或较长的记录清单通过 `workspace.read` 回读。较长清单的 `target.kind="question_use"` 仅用于助手工具，按 `question_id`、`version` 和从 0 起计的 `use_index` 解析该版问题中的位置。用途重排后，先前签发的入口仍指向原版本。版本已撤回或该项没有图表时返回未找到，不转到当前版本的同一序位。

[工具回执](../../grammosaic/assistant/workflows/tool_feedback.py)中的 `position` 说明范围、记录数和已有参照。`uses_read`、`readings_read` 或 `target_read` 分别可取回未展开的用途、判断依据或位置。研究记忆中的大选区通过 `record_read` 返回所引判断。写入长期引用时使用原件位置，不能用数量或临时的工具引用代替。

从报告查看段落依据时，`POST /api/researches/{research_id}/evidence/excerpts` 只读取所引位置。对话读件保留原文、事件编号和 `message_role`。研究者发言直接显示原文，助手长答复可按需展开，工作台使用受限的 Markdown 排版呈现表格与外部链接，不执行嵌入内容。指向同一著作同页或同节的多处引文在链接和文后定位中使用一致的引文序号。若同段不同著作的作者、年份与节名相同，链接额外列出文献序号。

引用已保存的网页或 PDF 时，默认给出引文与相邻文字。若 PDF 同页仍有上下文，`more_on_page` 提示可在原请求上加 `?include_page=true`。此时[原文读件](../../grammosaic/research/web_readings.py)只扩展本页的前后文，不改变引文范围，也不重新下载文件。工作台在抽取文本中查找，未找到字面匹配时还会尝试忽略空白定位分散的字形。页码按 PDF 文件顺序计算，印刷页码、特殊字形和跨栏次序需查阅原页。

共同样本的 `sample_reading` 保存计数口径、行列轴、单元格编码和所读的量。[交叉表读件](../../grammosaic/research/sample_table.py)以 `column_ids` 给出有序的两轴，以 `cell` 给出对应的两个编码。选取 `metric` 时，分子固定为两条件同时成立的成员，按下表确定分母。每种语言等权时，先在所选的完整样本内分配贡献，再对分子和分母分别求和。成员数与贡献量分别保存。

| `metric` | 分母成员 | 分母贡献量 |
|---|---|---|
| `row_proportion` | 与选格同行，数量见 `selected_cell.row_members` | `selected_cell.row_total` |
| `column_proportion` | 与选格同列，数量见 `selected_cell.column_members` | `selected_cell.column_total` |
| `joint_proportion` | 所选样本全体，数量见 `count` | `selected_cell.total` |

选格后，`view=members` 默认返回格内记录，`member_scope=denominator` 按指定比例返回完整分母，并以 `in_cell` 标明每个成员是否同时计入分子。两者都支持分页。`member_indices` 是返回成员在该样本内的原始序号，从 0 起计。读取一名成员的依据时，`source_records` 按列定位形成样本时的观察，派生观察沿直接输入继续回查。切换到精确配对子集后，序号随子集引用解释。

工具回执的 `selected_ref` 指向所选读数，`members_read` 和 `denominator_read` 给出成员查询，`code_file` 可以直接交给代码工作区。选格挂载仍保留完整 `members`，并标出 `numerator_indices`。选定比例时还提供 `denominator_indices`。重开一项引用只读取它对应的位置，完整表和明细按需读取。分析结果中的 JSON 指针以对应保存读件为起点。

## 开放代码、图形与原行

图中每个点都可以同时关联绘图行、样本成员和补充证据。只有注明 `sample_members=true` 的记录才进入样本成员清单。补充证据也可以指明记录单位、语言编号列。例如，一种语言的语境明细能支持该点的计数，却不会把每个语境当成独立的语言样本。指定的列仍须实际存在，分子、分母及样本分组只适用于样本成员。多处同类格式错误按位置合并列出，保留各个有问题的下标范围。

上传表的原件地址为 `kind="upload"`、文件标识与内容摘要。对 CSV、TSV 还可指定 `row_indices` 和 `column`。位置按表头后的逻辑记录从 0 起计，带换行的引号字段仍属同一条记录。工作台显示含表头的表行号，程序转换时不得按文本行数推算。[上传原件和范围](app/research-files.md#从结果返回记录)

对同一输出，`science_choices.rationale` 可以记录归并后的单位和仍须回到明细判断的区别。`calculation_inputs` 声明各输出使用的输入。若各输出行对应不同的记录，可由脚本在结果表的一列保存输入行位置或位置数组，并在该输入项中注明 `source_rows_column`。脚本可以保留多对多关系。没有对应行的空数组与无法确定对应的缺项含义不同。核实不了的可选映射在产物的 `unresolved_row_links` 中列出，不阻止交付其他结果。

行号的含义取决于所指文件。配对表第 0 条记录只确定该表的第一条数据。若要由此定位到两库各自的观测，需沿输入关系分别追溯，或在输出中保留两侧的来源标识和观测标识。导出列名应指明所用表及计数起点。

“连同来源下载”按保存的版本打包完整 CSV，当前勾选和筛选不裁剪原表。包内的 `sources.csv` 以 `output_row` 标明逐行对应，以 `declared` 标明计算声明的输入，以 `available` 标明可用材料。未核实的关系记作 `unresolved`。仅在输入清单中出现的记录不能按行序配给输出。[导出与校验](../../grammosaic/research/code_export.py)

以 `data.connections` 按对象读取测量时，输入可以是一页记录、其中一项测量或一条观察中的某个字段。导出按研究权限找到原始读件，在所选范围内逐条保留来源、版本、表名、观察标识与原表序号。列表中的第一个元素不一定是原表的第一行。同一测量有多条观察时分别列出。缺少可核实的来源行时不推算位置。这些记录只证明当时可读，输出行采用了谁仍需按上面的对应关系核对。

同一读件还可能返回测量定义、资料目录和章节正文。三者的定位依据不同。

| 输入 | 来源包中的定位依据 | 解释范围 |
|---|---|---|
| `variables.read` 或 `measurement.read` 中的定义 | 读件内的测量标识、`measurement_ref.digest` 和所选位置 | 整页选择可以包含多份定义。定义版本取自当时的读件，目录摘要和当前定义不能替代它。 |
| 已读章节或段落 | 来源版本、原文标识和内容摘要。选段另记段落标识。可核对的出版物保留题名、章节、作者和网址等公开信息 | `text_range` 仅在选取部分文字时记录，从所选正文的第一个字符起按 Unicode 码位从零计数，包含起点，不含终点。 |
| 只有目录、尚未读取的正文或无法核实的片段 | 不把题名或列表位置填成正文位置 | 这类输入不能用来证明原文内容。 |

[来源解析](../../grammosaic/research/knowledge/sources.py)和[原文选区](../../grammosaic/research/knowledge/scope.py)共用保存的读件。若要说明某个输出值为何取该编码，还要检查脚本使用的字段与逐行对应。

答复中的短引用仅在发出它的上下文中有意义。[临时链接识别](../../grammosaic/research/table_links.py)由计算产物登记和助手回执共用。保存 CSV 时，`session_link_count` 标记已识别的临时链接，供阅读和下载时提示。助手读取短表或选中行时仅检查本次可见内容，还能识别当前会话已分配的短引用。两处均保留原文件字节。纯编号、未能解析的文件和未识别的写法不会被强行关联到证据。没有提示不能证明文件内的引用离线可用。

离线引用需保留可核对的来源版本、记录编号或原文章节。可点击的工作簿可用表内链接指向一同保存的来源页。原文能否支持这一行判断、点开链接能否定位到对应段落，须分别检查。

保存计算时只解析明确声明的对应列。生成图表时记录实际的绘图行和成员行，包括分子与分母各自的原表。两种位置索引均随运行一同保存、删除，不保存第二份原始数值。打开一个汇总值或图元时可以逐层读回原件。反查更正的影响时沿相同关系向下游查找。[记录与图元位置](../../grammosaic/research/code_record_links.py)

[图元对应的原行](../../grammosaic/research/chart_records.py)沿绘图表的 `calculation_inputs.source_rows_column` 读取。位置可以指向同次计算生成的明细 CSV，也可以指向挂载的已存 CSV。挂载时若曾选行或重排，索引已将位置换算到初始文件。读图按首次使用顺序返回原位置。同一原表的不同对应列可以说明不同的计算步骤，即使所含记录相同，也分别保留列名与行序。

作者在 `chart.member_links` 中指明对应列和成员单位时，系统要求该列能唯一定位到一份有有效行索引的 CSV。分子和分母分别以 `member_role` 标注，跨测量核对时还需相应的语言键或社会键。由位置列解析出的成员与手工注明的成员按相同规则读取。编辑时只保存列的声明，避免原行数组随每次改图重复写入文件。其余可核实的位置列在 `linked_rows` 中提供计算原行，不能据此推定参加分析的对象或计算权重。

代码测量按文件、测量及冻结输入记录来源。每个输出的 `sources` 可用观察标识选原行，或用输入对象键选整组观察。原件位置由系统核对，参加计算的范围由脚本声明。整表参与、这一项未用、仅定位输出对象和没有说明贡献范围分别记录。输出键不推定其他来源的原行。样本页在直接输入旁区分对象定位和计算输入，同一记录可有两种作用。

上传列的身份包含原件、表、字段和采用的解释。修改挂载名、同时读取另一列不改变该列含义。原件位置与对象归属分别保存，重复的对象键不会覆盖记录。多表关联和逐行计算可以直接复用保存的表。登记单值测量时才按对应后的语言或社会核对输出唯一性。详见[原表标识、计算依据与测量登记](app/research-files.md#外部字段成为可分析材料)。

保存的 CSV 数表从表头后的第一条记录开始编号，接口从 0 计，界面从 1 计。空白记录保留原位，带引号的字段内换行仍属于同一条记录。成员表、分布视图和助手回读使用相同的原行编号。缺少语言标识的记录计入原表记录数，不生成语言点。

图元选区按每个标记保留其成员表、运行身份、原行和声明的观测单位。多选跨表时，用户可分别打开每个图元的成员，在同一依据上引用记录或交给计算脚本。汇总图的绘图行另行保留。一行对应一个社会时，同一语言的两个社会保留为两行。缺少地理定位键的表仍可逐行核查；地理分布只覆盖可定位的成员。

图表的 `denominator_columns` 记录制图时指定的原表列，`measure.weighting` 记录如何计权。前者本身不能证明汇总值的算式。按语系等权汇总时，覆盖多少种语言与平均了多少个语系是两个问题。报告的绘图数据保留列名，读法按图给出相应计权说明。共用一份数据的多张图可以采用不同规则。复算时应核对各组参与的成员和权重，不能用覆盖语言数替代参与平均的语系数。

类别散点图在列宽不足时按原类别顺序分行展示。各行共用纵轴范围和类别间距，同一类别保留各点在列内的相对位置。点、区间和框选使用相同的坐标。工作台和报告可随可用宽度采用不同的行数，换行不影响图元关联的原行或记录单位。一个点表示一种语言时，其依据可以是数百条语境。未注明单位的明细只显示行数，不继承图元的单位。

绘图行决定显示的数值，计算原行说明哪些记录用于计算，成员行说明该数值涉及哪些对象。研究者可以从这些范围中另取一组记录用于讨论。一次讨论中的选区和参照范围随引用固定。[图形读数](../../grammosaic/research/chart_reading.py)和[成员引用](../../grammosaic/research/objects.py)按以下规则分开处理。

| 读数或操作 | 可以据以确定的事实 | 信息不全时的处理 |
| --- | --- | --- |
| [比例读数](../../grammosaic/research/chart_reading.py) `group_rates.cells` | 核对图元绑定的分子和分母成员、单组等权的语言贡献，或已声明的比较在同一原表行里使用的计数单元格。逐行核对量纲、分母和未舍入的绘图值，按原表顺序留存。 | 仅有计数不能推出具体成员。加权比例和两组之差不显示为未加权人数比。 |
| 组内构成 `group_rates.partition` | 同一组的各类使用同一批分母成员，分子互斥且并集覆盖该组。 | 两根柱的分母不同，即使两者相加恰好为 100%，也不能叠成一根柱。 |
| [组内贡献](../../grammosaic/research/contributions.py) | 并列比例按方案和组别共同定位，每根柱子只绑定本组成员。两组比例差按方案定位，`focal` 指定被减数，每组内部单独归一化。一个成员可在两组各占不同份额。 | 只保留汇总时不能倒推出每个成员的权重。 |
| 计算原行 `linked_rows` | 按图元和对应列回到有来源的原表选区。 | 没有对应列时仍可以核对绘图原表，不能从条形的高度恢复名单。 |
| 成员引用 `member_focus` | 保留成员表的运行、文件、所选原行、角色及指定的参照行。记录单位从图元所绑定的来源读取。 | 仅因联动而点亮一根柱时，不把整根柱的成员加入引用。
| 区间和抽取 | `chart.measure` 声明统计量、单位、比较方向、区间类型和适用范围。逐次差值按同一次联合抽取定位。 | 只保存差值时可以读差值，不能借用另一范围的预测值还原两端。缺少区间类型时保留上下界。 |

`member_focus` 以 `run_id`、`artifact_name` 指定成员表，以 `row_indices` 指定不重复的原行。角色为 `numerator`、`denominator` 或 `remainder` 时，所选集合必须分别等于图元声明的分子、完整分母或分母中其余成员。提供 `reference_rows` 时必须等于该分母。角色为 `records` 时可以指定非空子集，若另给参照行，参照须包含所选行，且均属于所选图元在该表中绑定的成员。同一组 58 条记录分别以 93 条和 510 条为参照时，可以保存为两处读数。成员数只说明集合大小，计权规则须另行核对。

明确的空数组在 `empty_members` 中记为零条。仅知道分母时可以打开全组。只有同一来源、同一单位和同一组对象键下的分子已经列明，或完整分组等核验已确定分子为零，才可以列出分子和组内其余成员。合选多根柱时逐根核对，再按原行合并。将纵轴换成另一列时，编辑器撤下原数值的比较、比例角色和分母说明，保留原行定位。

同一图元在同一成员表上用 `member_role="excluded"` 单列未纳入的原行，不得与参与计算的记录重叠。回读这些行时指定 `member_focus.role="excluded"`，不附 `reference_rows`。代码输入 `kind="chart_members"` 分开提供绘图位置、成员表 `tables` 和排除表 `excluded_tables`。将原行用于换测量还须明确指定 `language_key_column` 或 `society_key_column`，以来源限定的对象键识别条目。仅有行号或 Glottocode 时仍可查原表。[图元绑定与核对](../../grammosaic/research/code_views.py)

通过证据查询读取原图时，未另选成员的图元在 `inputs` 中按来源区分绘图行、分子和分母。指定成员后，[工具读件](../../grammosaic/assistant/workflows/code_feedback.py)的 `original.selected_marks.member_input` 可挂载非空选区。显式参照可经 `original.selected_marks.focus.denominator.member_input` 单独挂载。原表选行使用 `selected_file`，整表使用 `complete_file`。大选区的 `row_indices` 可以是宿主签发的 `{selection_ref: …}`。[解析时](../../grammosaic/assistant/tools/selection_bindings.py)按原回执恢复行序，核对运行和文件名后才交给 `code.artifact` 或 `code.execute`。同一引用不能换用另一运行或另一文件。

图元只有计算原行时，屏幕选区、附件和图形原件的读件均按图元提供 `record_inputs`。非空选区的 `read` 可以打开原始记录，`selected_file` 可以将同一选区挂载到脚本。空选区仅说明零条，不提供整表挂载。长选区复用已签发的引用，原始参数和已读行仍可从该次回执核对。

自由代码可用 [`science_choices.calculation_inputs`](../../grammosaic/research/code_basis.py) 按产物声明使用的文件。`name` 指向已挂载的文件，`output` 指向本次实际保存的文件或 `stdout`。载入 CSV 时，`files[].row_indices` 按原表选行。声明产物使用的记录时，`calculation_inputs[].row_indices` 按挂载后文件中的顺序定位。两处均从 0 开始，不计表头。使用整个挂载文件或不能确定具体行时，省略声明中的行索引。某个产物的声明不延伸到同次运行的其他产物。未声明时仍可核对挂载清单。对 `pairing_scenario`，`pairing_side` 可指明使用原配法、替代配法或同时比较两侧。同一程序保存的两个单侧估计和两者差值可以有不同依据。单独挂载未声明使用、不知使用哪一侧、已明确使用某一侧三种状态分开呈现。由系统独立计分的预测结果直接绑定唯一的封存输入。

输入清单将各项材料、上传件和既有产物绑定到这次运行。产物以运行和文件名定位。原生图从保存的数表选取原行、列和图元标识，支持成员展开的汇总图还需绑定成员表。用户点选图元讨论时，工作台传递原图及其选区。图形作者保存的局部发现引用同一组对象，才能从发现返回图上高亮。领域图沿已保存的探索样本读取地图、分类森林及缺失组的成员。静态图可以作为证据呈现，其像素本身没有行身份。[开放计算输入](../../grammosaic/research/code_inputs.py) · [数表与图元映射](../../grammosaic/research/code_views.py) · [领域图形](../../grammosaic/research/visualizations.py) · [具体交互](../system-design/shared-workbench.md#观察与指向)

读数引用与脚本挂载由宿主根据对象和记录范围产生。已保存的样本可通过 `common_sample` 挂载，重用一次运行的输入可通过 `run_input` 按原件名称指定。若两次运行都有名为 `data` 的输入，可分别指定原运行和 `input_name=data`，再用 `name` 区分两份文件在新脚本中的路径。两份原件各自保留其内容校验值和来源。具名结果的 `source_pointer` 可按该结果所指的原表或字段定位，不能以另一次运行中的同名文件替代。读取 `code.artifact` 时指定 `result_keys` 可以仅核对所需量。原表需要完整分析时，可独立挂载已保存的文件。 [输入解析](../../grammosaic/research/code_inputs.py)与[原件定位](../../grammosaic/research/code_results.py)共同决定读回范围。

`data.source_schema` 可直接列出数据库的原表和字段。选定表后还能查看来源声明的字段类型、缺失值和分隔方式。挂载公共数据库的原表时，`source_table.filters` 按原列值选择记录，同一条件的多个取值取并集，各条件取交集。选行先于选列，投影后的每行仍保留原表行号和来源身份。`/work/files.json` 是已挂载文件的清单。读取程序按清单中的路径及格式打开文件，原表 JSON 的 `rows[].values` 保存原字段。脚本的当前目录是 `/work`，写在 `outputs/` 下的文件随执行回执登记为产物。按运行身份和文件名调用 `code.artifact` 可读回该产物。`code.read(matching_file=…)` 读取挂载到这次运行的配对输入。

挂载清单和运行回执的 `preview` 按声明格式展示文件样例。JSON 预览展示顶级字段、集合长度及可用的首项，CSV／TSV 预览按原列位置展示前两条记录的完整短单元格。`code.read(run_id=…, input_file=…)` 核验指定冻结文件的摘要后返回预览，旧运行也可按该入口读取。需要完整原件时，将返回的 `mount_again` 放入下一次运行的 `files`。

在聚合图中，绘图行和成员行可以出自不同的已存运行。成员引用包含成员表、原行号和语言标识列。原表采用其他列名时，作者可用 `glottocode_column` 指明该列。成员数表按原行号显示所选记录，引用和后续探索使用同一选区。多份成员表可在展开的阅读区切换，绘图汇总表可单独核对。地图按具有位置的语言或点位绘制，成员行数仍按原观测计数。修订图可以更正同项分析中未能显示的原声明，原表和原声明均保留。[图形修订与成员](../../grammosaic/research/code_views.py) · [成员分布](../../grammosaic/research/sample_distribution.py)

若来源用同一张表记录不同层级的对象，且资料包声明了派生字段 `record_kind`，原表说明会列出判别依据和筛选字段。每行的类型放在 `rows[].record_kind`，与 `rows[].values` 中的原文分开。文件及运行回执的 `record_kind.counts` 统计这一次选中的各类行数，冻结后复用同一份统计。以 [WALS 目录](../../../research-data/docs/wals.md#22-语言对象与分类节点)为例，按 `record_kind=language` 选行可排除分类节点。直接打开全表则保留这些节点，便于考察来源的分类依据。

## 原话、活动与研究判断

代码产物的发现接口接受 `artifact_name`，按研究、运行和文件名返回明确关联到该产物或引用其原件的当前判断。`code_targets` 保存判断的适用对象，`cited_code_targets` 返回本次查询匹配的已封存证据位置，包含记录时选定的行号或图元标识。讨论附图仅提供阅读位置，判断回查以实际关联或已封存的证据引用为准。[产物查询](../../grammosaic/research/code_views.py) · [判断投影](../../grammosaic/research/record_views.py)

研究说明按研究者实际改动的字段保存。并发修改同一字段且取值不同，需要重新核对；上传文件或修改其他字段可与此次编辑并存。原消息保留事件、任务与代次，讨论引用保存发送时选中的对象。待回答的问题归属原讨论，研究者后来切换证据仍可从该问题继续。研究活动组织问题、分支和成果，后台工作沿实际任务归属接回。

[新提问](../../grammosaic/assistant/tasks/store.py)的 `question` 只含本次输入。引用消息时，`references` 保存消息事件及可选摘录，原话可与数据引用并存。明确移除数据指向时，`reading_cleared` 禁止自动沿用页面或上一轮的数据，仍保留引文和讨论归属。接续讨论由 `parent_id` 指定任务，`parent_message_event_id` 可进一步指定该任务内的可见消息。服务端核对研究、任务、可见性和消息所属代次，按原轮次解析问题与证据。已撤销或与该任务无关的消息不能用作接续依据。

研究判断记录支持它的依据、适用范围、相应材料和支持性判断。材料采用发生改变时，仅沿记录的依赖检查可能受影响的判断。保留、修改或撤回判断还需给出处置依据。活动的先后关系、用户打开的页面和助手写入的科学判断分别读取。[消息与历史](../../grammosaic/assistant/tasks/session.py) · [活动归属](../../grammosaic/research/activity_organization.py) · [判断依赖](../../grammosaic/research/judgment_dependencies.py) · [变更影响](../../grammosaic/research/judgment_impacts.py)

判断引用多次代码运行时，系统在同一研究内按引用批量读取成功运行的输入来源。共用范围限于本次读取，尚在运行的作业逐项查询当前状态。每条判断仍分别核对所依赖的材料版本和适用范围，无需打开运行生成的数表。

[答复中的原件](../../grammosaic/research/history_reading.py)由仍可见、已成功交付的正文链接和所存地址共同确定。目录可以列出没有附属分析的引文。仅在检索中出现或已随旧消息撤回的链接不进入这一组。同一活动下相同的原件位置合并，书目相同但段落不同的引文分开。

## 按问题采用与复核判断

助手代为记录研究者决定时，为每项决定附上当前研究者消息中的明确原话 `instruction`。[写入逻辑](../../grammosaic/research/judgment_decisions.py)核对原话确实存在于所接续的输入中，保留记录者与决定者。原话的意图和适用范围由助手解释。引文的存在只证明出处，不能证明授权涵盖其他决定。手工提交的决定直接记录研究者身份。

判断正文沿用研究记录标识。记录上的 `scope_basis` 指明判断随当前条件解释（`current`）、仅陈述原版本（`frozen`）或尚未说明（`unspecified`）。具体问题可以在采用时另行指定用途范围。原始版本始终保留。对事实本身的纠正适用于三种范围。

核对材料变化时，[问题所采用的版本](../../grammosaic/research/question_materials.py)优先。只有 `material_uses` 中角色为 `adopted` 的条目指定该题的版本。未指定的材料随工作材料变化。服务按判断依赖的测量定义、解释、范围、纳入类别或数值表示逐项比较。复核原因指向该题开始采用这组相关条件的版本。改题名、调整备选顺序或修改无关条件不重开已处理的复核。改回原条件后再选另一版，会产生新的复核事项。

用复核原因的 `source` 读取问题原件时，`original.material_uses` 保留这版问题所列的采用、备选和候选，`inputs` 按测量及其版本定位定义。查看某份材料的具体解释时使用所选条目的 `adoption.id` 和 `adoption.digest`。同一测量的多个采用可以共用一份定义。

工作台的 `POST /api/researches/{research_id}/judgments` 与助手的 `workspace.judgment.save` 共用[决定契约](../../grammosaic/research/judgment_state.py)。每次操作提供 `operation_id`、`reason` 和 `decision`。服务记录决定来源、时间和所涉版本。用相同操作标识重试同一请求可取回首次回执。

| 操作 | 直接依据与效果 |
|---|---|
| `apply` | 用 `question_id` 和 `record_id` 指定用途。若解释仅依赖部分概念，以 `concept_ids` 指明。空列表表示不依赖概念解释。固定读数默认不绑定概念，其余用途默认采用问题当时的概念。 |
| `adopt` | 为这个问题指定 `condition` 和 `basis`。指定 `analysis_id` 时，该分析必须已用于这个问题。更换采用条件时，`previous_id` 指向上次采用决定。 |
| `challenge`、`retain`、`withdraw` | 指定问题、判断和该用途最近的 `decision_id`，将后者作为 `previous_id`。保留判断时，`addressed` 列明这次实际核清的原因标识。 |
| `narrow` | 限定用途时，`resulting_record_id` 留空，`reason` 写明原判断仍成立的条件。该用途保留原判断及依据，`scope_basis` 为 `frozen`，`scope_limit` 保留限制文字。用另一项判断替代时使用 `revise`。 |
| `revise`、`coexist` | `resulting_record_id` 必须指向本研究中不同的判断。替代将原解释转为本问题下的历史判断。并存保留原解释及其未解决事项。 |
| `correct_fact` | 通过 `source` 定位有误的原件或选区。已有更正原件时用 `replacement` 引用。操作记录影响范围，保留原始观测和已经完成的计算。 |

同次答复澄清意图并明确保留或收窄某项判断时，系统将刚生成的澄清版本记入该项的复核依据。其他判断不会据此自动通过复核。事实纠正、异议及依据修订仍需分别处理。

[判断修订前后的读数对照](../../grammosaic/research/reading_updates.py)优先沿明确的替代关系查找。若仅收窄原判断，新判断须在同一问题版本中应用，且两项判断引用的证据须分别覆盖原问题与当前问题中同一分析的指定位置。用作比较起点、反例或限制的关联不参与这项推断。原问题指定表中第 7 条时，仅引用第 8 条或整表均不足以建立对应。每版判断只在有唯一原生图位置时给出 `chart`，多处位置仍可从原判断分别查看。

`GET /api/researches/{research_id}/inquiry/{question_id}/judgments` 与 `workspace.read(part="judgments", question_id=…)` 读取同一投影。`current` 返回仍在使用的判断、适用条件与未解决原因。`history` 包含已退出的判断和历次决定。`changes` 另用 `transitions` 标明变化前后的具体对象，便于核对原始选区。问题和概念的版本仍从各自的版本入口取得。仅当原问题的含义有变时，随问题修订填写 `clarification`。

每个用途分别呈现 `current`、`pending` 或 `history`。无具体问题的索引在存在未完成复核时给出提示，同时列出各用途。不得将索引提示解读为所有问题都已失效。工作台的[问题判断面板](../../frontend/src/features/research-history/QuestionJudgments.tsx)可以按问题保留、质疑和撤回判断，点击每版依据可读回原件。

## 持续委托的范围和交付

持续委托保存研究者允许继续推进的工作。助手结合上下文判断请求含义，通过 `workspace.delegation.start` 引用真实消息的原句。服务核对原话、当前任务及代次，保存整条请求和对应对象。研究者直接发起委托时，以该操作提交的要求为准。单独生成报告的操作、后台通知、上传材料和助手建议均不授予持续研究权限。[登记委托](../../grammosaic/research/delegations.py)与[消息绑定](../../grammosaic/app/research/user_messages.py)共同确定请求来源。

| 字段或操作 | 含义与生效条件 |
|---|---|
| `requested_outputs` | 答复以外约定保存的成果种类。空列表表示只需答复。`table`、`figure` 和 `report` 分别表示数表、图形和正式报告，可同时指定。具体对象、科学要求和交付顺序由原话说明。明确要求保存为可复用测量的内容另按 `shelf_delivery` 逐项核对 |
| `delivery_change` | 有权处理原工作的后续任务可引用本次原话，列明调整后仍需交付的全部种类。`change_source` 保留最新消息位置和原句，初始请求继续保留。重复到达的同一次变更只生效一次 |
| `delivered_reply` 与 `delivered_artifacts` | 交付答复的任务、代次及对应图表的原件引用。答复正文、局部行列及选区仍由原答复提供。委托报告另由正式版本上的 `final_for_delegation_id` 绑定 |

阶段答复随当前代次的进度事件保存正文和当时可用的原件引用。完成交付时，系统优先按最终答复的明确引用查找所需图表，再查同一委托的阶段答复和稿件所引原件。没有明确引用时，只有该委托下同类成果唯一才能自动认定。先前其他工作产生的表可以明确引用。已被替换的版本、失效任务或其他研究的成果不能作为新的交付依据。交付后另作修订仍保留当时绑定的版本。

答复交付和任务结果在同一写事务中确认。尚有约定的报告、待交材料或必要后台工作时，局部答复可读，委托保持未完成。研究者明确缩小范围且剩余要求均已满足时，停止该委托内不再需要的后台工作。报告交付的确认点是指定版本通过核读并正式发布。

`GET /api/researches/{research_id}/delivery` 读取最近创建的委托。尚未完成时返回空值。已交付答复返回 `task_id`、`generation` 和 `artifacts`，调用方据此打开答复和图表。已发布报告返回 `report_id`、收束判断和相关依据。此后单独发表的报告不会改写原交付关系。[成果目录与读取](../../grammosaic/research/delivery.py)　[追问处置](../../grammosaic/assistant/tasks/interjections.py)

## 报告、证据和发布

事实更正与解释修订分别处理。更正一个原始值时，`correct_fact` 固定原件的版本和所选范围。系统按[计算关系](../../grammosaic/research/judgment_evolution.py)区分以下情况，不启动重算。

| 已知关系 | 复核范围 |
|---|---|
| 结果行指向所改记录，或图元绑定该行 | 该值、图元及实际引用它们的判断和段落进入复核。 |
| 图元内另有明确的成员范围 | 依所引成员表和参照行核对。更正只落在 510 条参照中、未落在 93 条参照中的记录时，不因共用图元而要求两处判断同时复核。 |
| 已注明使用整表，缺少所改记录或字段的对应 | 标明关联待查。读者可核对脚本，不能据此断定计算受影响。 |
| 已知使用其他行，或只有挂载记录 | 不推定受影响。挂载记录单列在可展开的运行清单中。 |

只改变解释适用的研究问题时，通过该问题下的 `narrow`、`revise` 等决定记录。原始数值、其他问题下的用途和直接引述数值的段落不随之改变。

报告保存生成时的 HTML、实际引用的材料与来源。研究证据指向已存运行或产物，关键比例另绑定原表分子、分母和参照组。引用文献时，定位由每段话对来源的实际用途决定。[数值比较](../../grammosaic/research/key_comparisons.py)和[正文及引文渲染](../../grammosaic/app/report_narrative.py)分别处理两类关系。

同一来源可以在一段中作为书目线索，在另一段中作为引文。前者指向书目，后者指向读过的具体位置，各自保留返回链接。仅保存整页时，工作台可展示该次抓取的网页内容，不能据此声称留存了某一页码的原文。原生搜索返回给助手的内容与工作台另行抓取的网页可能不同。核查离线引文时，应以报告关联的实际读件为准。

加权比较在表内和图注使用同一个权重显示规则。权重和最多显示六位有效数字，有舍入时标为近似值。比例和差值直接由未舍入的权重计算。展开依据可核对原始单元格，同时下载多份同名来源的引用切片时，下载名以序号区分，文件内的运行、原表名、行列位置和原值均保持不变。

报告中的判断引用以段落或图注为单位。作者可直接指明沿用哪一项判断，也可以引用该判断的读件或它所绑定的比较。仅引用原表、选区或文献时，作者可以从同一原件提出独立解释。原件相同、措辞接近或属于同一研究问题都不足以建立判断依赖。[原件定位](../../grammosaic/research/cited_objects.py)和[报告引用](../../grammosaic/app/report_judgments.py)分别负责确定原件与适用范围。

| 写入或读取 | 约定 |
|---|---|
| 正文或图注取材 | 在该处的 `judgment_uses` 中给出 `record_id` 即可直接引用已有判断。引用判断读件或使用 `comparison_refs` 时，系统也会登记对应的判断。读件已限定问题时沿用其 `question_id`。共享判断需确定所指问题，各问题下的解释分别成段。 |
| 用途和位置 | 默认作为现行判断使用。回顾历史解释时将该处的 `use` 指定为 `historical`，成稿明确标明回顾用途。`scope_basis` 描述对采用条件或固定样本的依赖，独立于历史用途。`judgment_citations` 保存位置、判断、适用问题、当时的决定和适用限制。 |
| 资料与文献 | 上传数据及其说明、原始记录和计算结果通过 `evidence_refs` 引用。文献读件（含标为文献的上传件）、网页和测量定义通过 `source_refs` 引用。判断依据由 `basis` 指明，研究者的核定与资料中的原值分别保留。 |
| 核读与修订 | 以 `report_id` 指定私有草稿，以 `claim_path` 定位 `text_edits` 和 `citation_edits`。后者可调整正文的依据类别、来源用途及所指引用。仅替换明确提交的字段，清空来源用途须显式传入 `source_use=null`。实质修订须核读新版正文。仅限原有依据和用途都未变、且通过差异核对的单处图注文案修改可沿用底稿的核读记录。 |
| 发布与回访 | 保存草稿和交付时分别在写入事务内核对现行引用。已修订、已撤回或待复核的用途返回具体位置。发布后正文和材料随版本保存。预览附上后续变化，重访同一报告时可用 `GET /api/researches/{research_id}/reports/{report_id}/judgments` 单独取得旁注。此读取限本研究可见的报告。 |

同一任务可以先生成报告，在提交答复时再将新判断用于某个问题。现行引用尚未指定问题时，研究图、助手和报告阅读页只在该任务对这项判断有唯一一条明确的应用决定时补全关联。其他任务中的应用、历史用途和已经指定的问题均不参与推定。[交付时的判断关联](../../grammosaic/app/report_judgments.py)

[报告中的判断归属](../../grammosaic/app/report_judgments.py)同时用于发布核对和交付后的阅读。起草时尚未注明研究问题的现行判断，若在同一任务同一代次内有且仅有一次明确的适用决定，可在读取时补足该问题及决定依据。没有唯一依据时保留未确定状态。其他任务的采用、不同代次的决定和后来新增的用途不能代替原判断的归属。已经指明的问题、用于历史回顾的引文和归档原文均保持原样。

复核沿被引用问题下的判断关系追踪。现行判断受到质疑或当时的适用限制发生变化时，引用处显示待复核的原因。回顾某一历史解释的段落保留原来的用途。判断已有后继或被撤回时，旁注说明其去向。缺少可核实的问题关联时，阅读页标明关联未确定，不能借用另一问题中的判断。所有旁注在阅读时生成，发布的 HTML 保持不变。

报告预览与复核刷新返回 `affected_passages`。每处正文或图注以稿内路径定位，保留它所引用的各项判断及具体原因。同一异议经多项判断传到同一问题的同一段落时，按异议标识显示一次。不同异议各自保留，可分别处理。助手修订稿件时仍可通过 `judgment_updates` 按位置和原判断标识寻址每条引用。

段落直接引用数据时，[引用位置](../../grammosaic/research/report_evidence.py)按稿内路径与原件地址关联。保存草稿、核读和交付时，助手从 `evidence_updates` 读取各处所引原件的事实更正。工作台在 `affected_passages` 中按位置给出 `evidence_changes`。同一位置的同一更正已由判断引用说明时，直接引用处省略重复提示。更正发生在成稿之前或之后均可查到。只改标题、重用旧读件或原样投影已更正的单元格，仍保留提示。研究者用 `replacement` 明确指定了修正后的单元格时，单独引用这一格不会因它可能继承旧值而再次提示该项更正。

直接引用的更正以旁注显示，允许保留原值并说明其历史用途。已打开的报告能刷新旁注并返回更正处。报告原文、当时使用的依据和下载文件保持原样。

`inquiry.reports` 按报告版本列出可见成稿，提供标题、标识和所引判断的用途。只有来源任务、代次与研究均吻合且任务未撤回时才提供任务入口。每处位置只计一次。多种状态并存时依次计入待复核（`passages_to_review`）、关联未确定（`unresolved_passages`）或已撤回与修订（`revised_passages`）。位置总数用于导航，点开仍可查看全部相关引用。助手的讨论上下文取同一目录中的标题、标识和复核数量。聚焦某问题时仍保留需复核的报告和没有沿用判断的成稿。

同一写作请求可保存多份私有草稿。发布操作在同一写事务中核对草稿归属、最新版本、来源引用、已存代码产物与作者的正文核读记录。持续委托明确要求正式报告时，草稿与发布操作须引用同一项当前有效的收束判断。先写了阶段稿时，可用 `report_id` 和 `closure_record_id` 在原稿上补充绑定，重新核读该版本。发布时还需确认相关后台工作已经结束，其他约定成果可读。委托完成与该版本的发布一并提交。同时交付同一版本的有效任务请求取得同一份成稿。正式列表和预览按发布状态筛选。[发布前核读](../../grammosaic/app/report_publication.py)、[报告保存](../../grammosaic/app/reports.py)与[委托交付读取](../../grammosaic/research/delivery.py)共同确定可交付版本。

助手按所需内容读取同一版报告。`body` 读取默认可见正文，`figures` 读取图题、图注及图内可读数据，`draft` 读作者稿，`details` 供核对支持材料，`html` 取得原渲染文档。图形位置和视觉遮挡须在实际渲染中核实。[报告阅读投影](../../grammosaic/assistant/workflows/report_reading.py) · [研究判断及其修订](../system-design/judgments-and-reports.md)
