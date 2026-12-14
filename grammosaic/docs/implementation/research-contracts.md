# 共同研究对象的读写契约

这里列出修改应用时需要同时核对的生产者、读取者与身份字段。概念解释和实例见[系统设计说明](../system-design/README.md)。具体 HTTP 请求类型以[接口契约](../../frontend/openapi.json)为准。

各类对象的权威来源、直接依赖及已保存资料的引用规则见[研究对象与操作边界](research-object-boundaries.md)。

## 问题与概念

[研究接口](../../grammosaic/research/http.py)在每项研究的 `/api/researches/{research_id}` 下提供以下操作。工作台与助手共用[问题和概念的读取及写入逻辑](../../grammosaic/research/inquiry.py)。

| 操作 | 读取或写入范围 |
|---|---|
| `GET /history/work` 的 `inquiry` 字段、助手的 `workspace.read(part="inquiry")` | 初始提问、各问题和概念的当前版本、分析与可选原表、已发布报告、材料架和共同样本中保存的测量版本。目录不读取表内成员。 |
| `POST /inquiry`、助手的 `workspace.inquiry.save` | 一次提交一个问题或概念的完整内容。新建时省略 `subject_id`，起始 `expected_version` 为 0。修改时指定该对象及编辑所依据的版本，保留仍有效的关系。 |
| [`GET /history/turns`](../../grammosaic/research/history_turns.py) | 从原消息、已保存的成果、问题版本与判断变更生成讨论索引。返回轮次、总数及下一页位置。正文按各原件地址读取。 |
| `GET /history/work` 的 `items` 字段 | 每项保留实际目标和活动归属。代码成果的 `artifact_category` 沿用已保存的文件分类，`figure` 表示图，`table` 表示可读数表，`work` 表示运行或其他成果。读取具体文件需要同时使用运行标识与原文件名。 |
| `GET /inquiry/{subject_id}/versions` | 按版本倒序返回该对象在本研究中的记录，含内容、来源和保存时间。 |

问题的 `related_ids` 记录由本问题发起的关联，两端均可浏览。分析用途以 `analysis_id`、`purpose` 和可选的 `table`、`role` 保存。`role` 说明该分析在这个问题下用于支持、复核、限制解释、作为比较起点或提出反例。用途未明时可省略。新增原表引用时核对运行归属和可读取的产物名称，不能用另一运行的同名表替代。概念的每项 `readings` 绑定测量的 `id` 和 `digest`，并保存选择理由、可说明的范围与已知局限。

每次写入在同一事务内追加对象版本和操作回执。重发同一操作返回原回执，基于过期版本的新修改返回冲突。来源由工作台按提交身份记录，助手写入关联当时的任务与消息。编辑最近一条消息时，随原任务撤回的变更按该轮新增的记录定位。对象版本与研究说明的版本各自独立。[操作回执](../../grammosaic/research/operation_receipts.py) · [本轮变更](../../grammosaic/assistant/tasks/turn_changes.py)

`GET /history/turns` 按原消息定位讨论。同一任务内按来源消息和执行代次区分请求，后台接续沿已保存的来源任务和代次回查。用户追问即使带有父任务，也保留独立轮次。没有明确归属的判断或工作单列。关键词与日期同时约束同一条事件，`matches` 标示命中项，分页保留完整轮次。消息原文、附带对象和公开的过程说明由 [原文读取接口](../../grammosaic/research/history_reading.py)提供。已撤回的执行代次、内部任务消息和报告草稿不进入讨论索引。

`notes` 保存本次读取所见的判断及其用途。采用、异议、修订等事件按决策记录的版本还原当时的问题表述。`scopes` 根据同一判断在每个问题下的当前用途给出状态、理由及后续判断。`later` 仅列出明确关联问题的后续澄清。`views` 绑定该轮交付的分布视图及选区。读取索引不写入新的判断或活动。

`GET /history/work` 的 `inquiry.findings` 由当前记录生成。`positions` 保留每个有效或需复核的用途，`analysis_ids` 指向所讨论的分析，`cited_analysis_ids` 与 `cited_records` 标明证据关系。`comparisons[].index` 定位原记录的 `/key_comparisons/<index>`，分子和分母按各自绑定读取。目录不复制成员列表。分析的 `figures` 和 `tables` 由运行与产物目录提供。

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

`analysis` 通过分析标识、运行和文件名关联已存在的成果。`judgments` 引用已保存的判断，或以 `claim:1` 起的一基序号指向同一答复的 `report.claims`。工作台解析到同一条记录，再调用[判断写入逻辑](../../grammosaic/research/judgment_decisions.py)。`research.record.save` 的 `targets` 与 `motivates` 指向工作或材料，来源原段及消息使用 `evidence_refs`，所依赖的其他判断使用 `related_record_ids`。

已交付答复的 `direction` 保存问题标识、当时版本与标题。重入时按标识查当前内容。问题版本冲突时保留现有版本和答复，停止写入依赖旧版本的变更。指向分析的引用失效时，仍可保存意图澄清。判断按提交顺序逐项核对，每一项只改变指定问题下的用途。相互独立的有效项可以保存，同一用途的第二次修订须依据第一次修订后的状态。

交付同时提交答复及有效变更。实际写入遇到可修正的分析或判断引用时，系统撤回本次尚未提交的写入并释放锁，在同一会话中返回通过的序号和可补正位置。助手有一次[补正引用](../../grammosaic/assistant/workflows/direction_repair.py)的机会。正文、判断内容、处置方式及已通过的引用保持不变。最终提交仍依据原先读取的版本核对。未解决项通过 `direction_notice` 说明。专家决定和版本冲突不交给助手自动重试。被替代代次的答复不能写入问题或判断。

## 材料、采用与执行

| 写入 | 读取和使用 | 必须保持的关系 |
|---|---|---|
| 研究者或助手修改材料采用 | 探索按指定材料读取，正式准备保存本次采用 | 一个来源可以有多个材料。读来源定义时指定来源，读一次采用时指定材料；历史执行读取冻结版 |
| 开放代码或加工产生新测量 | 材料架、探索、共同样本与正式准备沿同一测量读取 | 新测量保存直接输入、原对象键和加工含义。需估计参数时，记录估计范围、应用范围和产出值的成员 |
| 研究采用形成数值输入 | 拟合读取该输入与规格，结果和检查按各自身份读取 | 拟合绑定已就绪的输入作业、输入身份及其规格修订。修改工作方案的标题或说明后，原输入、拟合和预测复制仍对应当时的对象、值状态及计数单位 |

已保存方案可通过 `workspace.plan.update_dependence` 按当前版本局部修改。调用提供方案 ID、预期版本及要替换的依赖块，可附理由和已保存的证据引用。省略某块即沿用原设置，传入空值则关闭该块。实际变更才会增加版本。回执提供变更、方案版本和原冻结绑定，原冻结资料与拟合仍可按原 ID 读取。依赖变更后须重新绑定实际分析规格，观察资料能否复用取决于准备时采用的社会集合是否仍一致。

材料写入和依赖由[研究材料](../../grammosaic/research/materials.py)、[采用变更](../../grammosaic/research/adoption_changes.py)与[准备冻结](../../grammosaic/research/preparation_adoptions.py)处理。研究层负责决定使用哪份资料，数值方法接受已解析的观察、预测项和抽样条件。[单宽表读写](data-modeling/analysis-wide.md) · [模型起始配置](data-modeling/additive-relationship-v3.md) · [统计计算接口](../../../research-methods/README.md)

语言—社会共同样本按所选配对来源的原语言对象键查找固定配对。同一来源有多列测量时，所有列提供的对象键均参与定位，材料范围和可用观察按列判断。调整列序不改变候选配对或缺失原因。

### 共同样本的保存与使用

研究内的公共测量联合覆盖返回 `summary.matched_sample.sample_ref`，多材料探索返回 `descriptive.sample_ref`。每份样本绑定当时使用的数据版本、列及采用、范围、成员原键、原观察和取值。跨来源配对还绑定安装配对的版本与匹配类型。变更材料后再次探索会按新采用产生相应样本，先前引用仍能打开。

`POST /api/researches/{id}/samples/read` 与助手工具 `exploration.sample` 共用读取实现。概览只读取依据和计数，成员明细可分页。交叉表指定行列，以实际成员计数，也可返回每个语言等权时的加权量与比例。`exact_only=true` 在已经确定的配对中选取精确匹配，返回该子集的引用。开放代码用 `files[].kind=common_sample` 挂载整批成员，运行输入清单保存所用引用与权重口径。单列覆盖、未计算联合覆盖的读件只有各自的计数。[样本读者](../../grammosaic/research/common_samples.py) · [代码文件](../../grammosaic/research/code_inputs.py)

## 原件定位与引用查询

工作台通过 `POST /api/researches/{research_id}/evidence/trace` 提交一项 `RecordTarget`，助手通过 `workspace.read(part="evidence", target=…)` 读取同一位置。[查询结果](../../grammosaic/research/evidence_trace.py)中，`original` 为当前位置的读件，`inputs` 和 `uses` 分别给出直接依据和使用处。继续读取时传入所选关系的 `target`。关系本身保存用途，无需复制原件正文。不同关系的判定见[证据位置与计算依据](research-object-boundaries.md#证据位置与计算依据)。

共同样本位置中的 `sample_reading` 保留权重和交叉表坐标。按单元格读取成员时，`member_indices` 按返回顺序给出这些记录在完整样本中的序号，从 0 起计。分析结果中的 JSON 指针以对应保存读件为起点。

## 开放代码、图形与原行

保存的 CSV 数表从表头后的第一条记录开始编号，接口从 0 计，界面从 1 计。空白记录保留原位，带引号的字段内换行仍属于同一条记录。成员表、分布视图和助手回读使用相同的原行编号。缺少语言标识的记录计入原表记录数，不生成语言点。

图元选区按每个标记保留其成员表、运行身份、原行和声明的观测单位。多选跨表时，用户可分别打开每个图元的成员，在同一依据上引用记录或交给计算脚本。汇总图的绘图行另行保留。一行对应一个社会时，同一语言的两个社会保留为两行。缺少地理定位键的表仍可逐行核查；地理分布只覆盖可定位的成员。

自由代码可用 [`science_choices.calculation_inputs`](../../grammosaic/research/code_basis.py) 按产物声明使用的文件。`name` 指向已挂载的文件，`output` 指向本次实际保存的文件或 `stdout`。只有能够确定 CSV 原行时才填写 `row_indices`。某个产物的声明不延伸到同次运行的其他产物。未声明时仍可核对挂载清单。

输入清单将各项材料、上传件和既有产物绑定到这次运行。产物以运行和文件名定位。原生图从保存的数表选取原行、列和图元标识，支持成员展开的汇总图还需绑定成员表。用户点选图元讨论时，工作台传递原图及其选区。图形作者保存的局部发现引用同一组对象，才能从发现返回图上高亮。领域图沿已保存的探索样本读取地图、分类森林及缺失组的成员。静态图可以作为证据呈现，其像素本身没有行身份。[开放计算输入](../../grammosaic/research/code_inputs.py) · [数表与图元映射](../../grammosaic/research/code_views.py) · [领域图形](../../grammosaic/research/visualizations.py) · [具体交互](../system-design/shared-workbench.md#观察与指向)

`workspace.plan.read`、`analysis.plan` 和 `analysis.job` 为已就绪的冻结宽表返回 `code_input`。可逐份复制到 `code.execute.files`，每份引用带有独立文件名。挂载按 `preparation_job_id` 查找本研究的准备作业，并按 `content_digest` 核对表的内容身份。省略查询或将查询的 `scope` 写为 `null` 时读取原准备保存的范围。运行的 `resolved_files` 和 `/work/files.json` 记录作业、内容摘要、查询与行数。挂载失败时，运行错误标识输入文件、作业及失败环节。[代码输入与来源](../../grammosaic/research/code_inputs.py)

`data.source_schema` 可直接列出数据库的原表和字段。选定表后还能查看来源声明的字段类型、缺失值和分隔方式。挂载公共数据库的原表时，`source_table.filters` 按原列值选择记录，同一条件的多个取值取并集，各条件取交集。选行先于选列，投影后的每行仍保留原表行号和来源身份。`/work/files.json` 是已挂载文件的清单。读取程序按清单中的路径及格式打开文件，原表 JSON 的 `rows[].values` 保存原字段。脚本的当前目录是 `/work`，写在 `outputs/` 下的文件随执行回执登记为产物。按运行身份和文件名调用 `code.artifact` 可读回该产物。`code.read(matching_file=…)` 读取挂载到这次运行的配对输入。

挂载清单和运行回执的 `preview` 按声明格式展示文件样例。JSON 预览展示顶级字段、集合长度及可用的首项，CSV／TSV 预览按原列位置展示前两条记录的完整短单元格。`code.read(run_id=…, input_file=…)` 核验指定冻结文件的摘要后返回预览，旧运行也可按该入口读取。需要完整原件时，将返回的 `mount_again` 放入下一次运行的 `files`。

在聚合图中，绘图行和成员行可以出自不同的已存运行。成员引用包含成员表、原行号和语言标识列。原表采用其他列名时，作者可用 `glottocode_column` 指明该列。成员数表按原行号显示所选记录，引用和后续探索使用同一选区。多份成员表可在展开的阅读区切换，绘图汇总表可单独核对。地图按具有位置的语言或点位绘制，成员行数仍按原观测计数。修订图可以更正同项分析中未能显示的原声明，原表和原声明均保留。[图形修订与成员](../../grammosaic/research/code_views.py) · [成员分布](../../grammosaic/research/sample_distribution.py)

## 原话、活动与研究判断

代码产物的发现接口接受 `artifact_name`，按研究、运行和文件名返回明确关联到该产物或引用其原件的当前判断。`code_targets` 保存判断的适用对象，`cited_code_targets` 返回本次查询匹配的已封存证据位置，包含记录时选定的行号或图元标识。讨论附图仅提供阅读位置，判断回查以实际关联或已封存的证据引用为准。[产物查询](../../grammosaic/research/code_views.py) · [判断投影](../../grammosaic/research/record_views.py)

研究说明按研究者实际改动的字段保存。并发修改同一字段且取值不同，需要重新核对；上传文件或修改其他字段可与此次编辑并存。原消息保留事件、任务与代次，讨论引用保存发送时选中的对象。待回答的问题归属原讨论，研究者后来切换证据仍可从该问题继续。研究活动组织问题、分支和成果，后台工作沿实际任务归属接回。研究判断记录支持它的依据、适用范围、相应材料和支持性判断。材料采用发生改变时，仅沿记录的依赖检查可能受影响的判断。保留、修改或撤回判断还需给出处置依据。活动的先后关系、用户打开的页面和助手写入的科学判断分别读取。[消息与历史](../../grammosaic/assistant/tasks/session.py) · [活动归属](../../grammosaic/research/activity_organization.py) · [判断依赖](../../grammosaic/research/judgment_dependencies.py) · [变更影响](../../grammosaic/research/judgment_impacts.py)

判断引用多次代码运行时，系统在同一研究内按引用批量读取成功运行的输入来源。共用范围限于本次读取，尚在运行的作业逐项查询当前状态。每条判断仍分别核对所依赖的材料版本和适用范围，无需打开运行生成的数表。

## 按问题采用与复核判断

判断正文沿用研究记录标识。记录上的 `scope_basis` 指明判断随当前条件解释（`current`）、仅陈述原版本（`frozen`）或尚未说明（`unspecified`）。具体问题可以在采用时另行指定用途范围。原始版本始终保留。对事实本身的纠正适用于三种范围。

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

`GET /api/researches/{research_id}/inquiry/{question_id}/judgments` 与 `workspace.read(part="judgments", question_id=…)` 读取同一投影。`current` 返回仍在使用的判断、适用条件与未解决原因。`history` 包含已退出的判断和历次决定。`changes` 另用 `transitions` 标明变化前后的具体对象，便于核对原始选区。问题和概念的版本仍从各自的版本入口取得。仅当原问题的含义有变时，随问题修订填写 `clarification`。

每个用途分别呈现 `current`、`pending` 或 `history`。无具体问题的索引在存在未完成复核时给出提示，同时列出各用途。不得将索引提示解读为所有问题都已失效。工作台的[问题判断面板](../../frontend/src/features/research-history/QuestionJudgments.tsx)可以按问题保留、质疑和撤回判断，点击每版依据可读回原件。

## 报告、证据和发布

报告对象保存生成时的 HTML、实际引用的材料与来源。正文的来源引用指向已阅读的段落，研究证据指向已存运行或产物，关键比例另绑定原表分子、分母和参照组。同一来源多次出现可共用书目项并分别保留返回位置。[数值比较](../../grammosaic/research/key_comparisons.py) · [正文及引文渲染](../../grammosaic/app/report_narrative.py)

报告中的判断引用以段落或图注为单位。作者可直接指明沿用哪一项判断，也可以引用该判断的读件或它所绑定的比较。仅引用原表、选区或文献时，作者可以从同一原件提出独立解释。原件相同、措辞接近或属于同一研究问题都不足以建立判断依赖。[原件定位](../../grammosaic/research/cited_objects.py)和[报告引用](../../grammosaic/app/report_judgments.py)分别负责确定原件与适用范围。

| 写入或读取 | 约定 |
|---|---|
| 正文或图注取材 | 在该处的 `judgment_uses` 中给出 `record_id` 即可直接引用已有判断。引用判断读件或使用 `comparison_refs` 时，系统也会登记对应的判断。读件已限定问题时沿用其 `question_id`。共享判断需确定所指问题，各问题下的解释分别成段。 |
| 用途和位置 | 默认作为现行判断使用。回顾历史解释时将该处的 `use` 指定为 `historical`，成稿明确标明回顾用途。`scope_basis` 描述对采用条件或固定样本的依赖，独立于历史用途。`judgment_citations` 保存位置、判断、适用问题、当时的决定和适用限制。 |
| 核读与修订 | `judgment_updates` 以段落路径与原判断标识组成的键区分各处引用，给出当前去向、状态和已有的变更理由。修订私有草稿时用 `report_id` 指定底稿，以 `claim_path` 定位 `text_edits` 和 `citation_edits`。只替换明确提供的引用列表。实质修订须核读新版正文。仅限原有依据和用途都未变、且通过差异核对的单处图注文案修改可沿用底稿的核读记录。 |
| 发布与回访 | 保存草稿和交付时分别在写入事务内核对现行引用。已修订、已撤回或待复核的用途返回具体位置。发布后正文和材料随版本保存。预览附上后续变化，重访同一报告时可用 `GET /api/researches/{research_id}/reports/{report_id}/judgments` 单独取得旁注。此读取限本研究可见的报告。 |

复核沿被引用问题下的判断关系追踪。现行判断受到质疑或当时的适用限制发生变化时，引用处显示待复核的原因。回顾某一历史解释的段落保留原来的用途。判断已有后继或被撤回时，旁注说明其去向。所有旁注在阅读时生成，发布的 HTML 保持不变。

`inquiry.reports` 按报告版本列出可见成稿，提供标题、标识和所引判断的用途。只有来源任务、代次与研究均吻合且任务未撤回时才提供任务入口。`passages_to_review` 按待复核的段落或图注路径去重。同一段落中的两条质疑只计一处。助手的讨论上下文取同一目录中的标题、标识和复核数量。聚焦某问题时仍保留需复核的报告和没有沿用判断的成稿。

同一写作请求可保存多份私有草稿。发布操作在同一写事务中核对草稿归属、最新版本、来源引用、已存代码产物与作者的正文核读记录。持续研究委托还需核对收束判断及其依据，并确认相关后台工作已经结束。委托完成与该版本的发布一并提交。同时交付同一版本的有效任务请求取得同一份成稿。正式列表和预览按发布状态筛选。[发布前核读](../../grammosaic/app/report_publication.py)、[报告保存](../../grammosaic/app/reports.py)与[委托交付读取](../../grammosaic/research/delivery.py)共同确定可交付版本。

助手按所需内容读取同一版报告。`body` 读取默认可见正文，`figures` 读取图题、图注及图内可读数据，`draft` 读作者稿，`details` 供核对支持材料，`html` 取得原渲染文档。图形位置和视觉遮挡须在实际渲染中核实。[报告阅读投影](../../grammosaic/assistant/workflows/report_reading.py) · [研究判断及其修订](../system-design/judgments-and-reports.md)
