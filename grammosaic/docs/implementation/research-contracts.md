# 共同研究对象的读写契约

这里列出修改应用时需要同时核对的生产者、读取者与身份字段。概念解释和实例见[系统设计说明](../system-design/README.md)。具体 HTTP 请求类型以[接口契约](../../frontend/openapi.json)为准。

各类对象的权威来源、直接依赖及已保存资料的引用规则见[研究对象与操作边界](research-object-boundaries.md)。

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

## 开放代码、图形与原行

图元选区按每个标记保留其成员表、运行身份、原行和声明的观测单位。多选跨表时，用户可分别打开每个图元的成员，在同一依据上引用记录或交给计算脚本。汇总图的绘图行另行保留。一行对应一个社会时，同一语言的两个社会保留为两行。缺少地理定位键的表仍可逐行核查；地理分布只覆盖可定位的成员。

输入清单将各项材料、上传件和既有产物绑定到这次运行。产物以运行和文件名定位。原生图从保存的数表选取原行、列和图元标识，支持成员展开的汇总图还需绑定成员表。用户点选图元讨论时，工作台传递原图及其选区。图形作者保存的局部发现引用同一组对象，才能从发现返回图上高亮。领域图沿已保存的探索样本读取地图、分类森林及缺失组的成员。静态图可以作为证据呈现，其像素本身没有行身份。[开放计算输入](../../grammosaic/research/code_inputs.py) · [数表与图元映射](../../grammosaic/research/code_views.py) · [领域图形](../../grammosaic/research/visualizations.py) · [具体交互](../system-design/shared-workbench.md#观察与指向)

`workspace.plan.read`、`analysis.plan` 和 `analysis.job` 为已就绪的冻结宽表返回 `code_input`。可逐份复制到 `code.execute.files`，每份引用带有独立文件名。挂载按 `preparation_job_id` 查找本研究的准备作业，并按 `content_digest` 核对表的内容身份。省略查询或将查询的 `scope` 写为 `null` 时读取原准备保存的范围。运行的 `resolved_files` 和 `/work/files.json` 记录作业、内容摘要、查询与行数。挂载失败时，运行错误标识输入文件、作业及失败环节。[代码输入与来源](../../grammosaic/research/code_inputs.py)

`data.source_schema` 可直接列出数据库的原表和字段。选定表后还能查看来源声明的字段类型、缺失值和分隔方式。挂载公共数据库的原表时，`source_table.filters` 按原列值选择记录，同一条件的多个取值取并集，各条件取交集。选行先于选列，投影后的每行仍保留原表行号和来源身份。`/work/files.json` 是已挂载文件的清单。读取程序按清单中的路径及格式打开文件，原表 JSON 的 `rows[].values` 保存原字段。脚本的当前目录是 `/work`，写在 `outputs/` 下的文件随执行回执登记为产物。按运行身份和文件名调用 `code.artifact` 可读回该产物。`code.read(matching_file=…)` 读取挂载到这次运行的配对输入。

挂载清单和运行回执的 `preview` 按声明格式展示文件样例。JSON 预览展示顶级字段、集合长度及可用的首项，CSV／TSV 预览按原列位置展示前两条记录的完整短单元格。`code.read(run_id=…, input_file=…)` 核验指定冻结文件的摘要后返回预览，旧运行也可按该入口读取。需要完整原件时，将返回的 `mount_again` 放入下一次运行的 `files`。

在聚合图中，绘图行和成员行可以出自不同的已存运行。成员引用包含成员表、原行号和语言标识列。原表采用其他列名时，作者可用 `glottocode_column` 指明该列。成员数表按原行号显示所选记录，引用和后续探索使用同一选区。多份成员表可在展开的阅读区切换，绘图汇总表可单独核对。地图按具有位置的语言或点位绘制，成员行数仍按原观测计数。修订图可以更正同项分析中未能显示的原声明，原表和原声明均保留。[图形修订与成员](../../grammosaic/research/code_views.py) · [成员分布](../../grammosaic/research/sample_distribution.py)

## 原话、活动与研究判断

代码产物的发现接口接受 `artifact_name`，按研究、运行和文件名返回明确关联到该产物或引用其原件的当前判断。`code_targets` 保存判断的适用对象，`cited_code_targets` 返回本次查询匹配的已封存证据位置，包含记录时选定的行号或图元标识。讨论附图仅提供阅读位置，判断回查以实际关联或已封存的证据引用为准。[产物查询](../../grammosaic/research/code_views.py) · [判断投影](../../grammosaic/research/record_views.py)

研究说明按研究者实际改动的字段保存。并发修改同一字段且取值不同，需要重新核对；上传文件或修改其他字段可与此次编辑并存。原消息保留事件、任务与代次，讨论引用保存发送时选中的对象。待回答的问题归属原讨论，研究者后来切换证据仍可从该问题继续。研究活动组织问题、分支和成果，后台工作沿实际任务归属接回。研究判断记录支持它的依据、适用范围、相应材料和支持性判断。材料采用发生改变时，仅沿记录的依赖检查可能受影响的判断。保留、修改或撤回判断还需给出处置依据。活动的先后关系、用户打开的页面和助手写入的科学判断分别读取。[消息与历史](../../grammosaic/assistant/tasks/session.py) · [活动归属](../../grammosaic/research/activity_organization.py) · [判断依赖](../../grammosaic/research/judgment_dependencies.py) · [变更影响](../../grammosaic/research/judgment_impacts.py)

## 报告、证据和发布

报告对象保存生成时的 HTML、实际引用的材料与来源。正文的来源引用指向已阅读的段落，研究证据指向已存运行或产物，关键比例另绑定原表分子、分母和参照组。同一来源多次出现可共用书目项并分别保留返回位置。[数值比较](../../grammosaic/research/key_comparisons.py) · [正文及引文渲染](../../grammosaic/app/report_narrative.py)

同一写作请求可保存多份私有草稿。主助手核读当前草稿再按其身份发布；仅有经过核对的一处图注修订可沿用已读底稿。引用修订可用 `citation_edits` 在当前草稿中按 `claim_path` 替换确切的已读来源。修订改变引文后须核读新版正文。引用研究记录时，保存报告与单项读取使用同一份记录视图，包含依据对象和采用变更的确切读法。一次写入只解析报告实际引用的记录。发布操作在同一写事务中核对草稿归属、最新版本、来源引用、已存代码产物与作者的正文核读记录。持续研究委托还需核对收束判断及其依据，并确认相关后台工作已经结束；委托完成与该版本的发布一并提交。同时交付同一版本的有效任务请求取得同一份成稿。正式列表和预览按发布状态筛选，导出使用保存的原 HTML。修订已交付的解释时可用新稿沿用正确的原分析。[发布前核读](../../grammosaic/app/report_publication.py) · [报告保存](../../grammosaic/app/reports.py) · [委托交付读取](../../grammosaic/research/delivery.py)

助手按所需内容读取同一版报告。`body` 读取默认可见正文，`figures` 读取图题、图注及图内可读数据，`draft` 读作者稿，`details` 供核对支持材料，`html` 取得原渲染文档。图形位置和视觉遮挡须在实际渲染中核实。[报告阅读投影](../../grammosaic/assistant/workflows/report_reading.py) · [研究判断及其修订](../system-design/judgments-and-reports.md)
