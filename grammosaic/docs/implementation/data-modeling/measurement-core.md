# 测量核心与来源读取

2026-11-13 · 测量、采用、正式冻结与新数据基础已接通；实际部署见[项目状态](../../status.md)。

新核心位于 `grammosaic/data/measurements/`，按[测量设计](../../design/domain-data-semantics.md)组织资料，不依赖 `VariableCard`。当前实现提供领域读者、调用方 SQLite 存储及共同 HTTP／Agent 入口。新定义与探索直接读取已安装的来源，复用原观察定位；原生／降维／代码派生已统一登记；正式准备与模型输入已按实际采用冻结定义、解释、范围和样本。

## 领域对象

- `MeasurementDefinition`：独立 ID、定义、对象类型、观察单位、值域、来源绑定与派生关系。对象侧别显式声明，不从数据库前缀推导。
- `SourceBinding`：固定源身份、原表、选择条件、对象键、值／编码路径及记录条件。支持复合键和嵌套值路径，不隐含共同样本过滤。
- `Observation`：测量内容引用、源行位置、原 ID、对象键、值、原编码、物理状态和实际存在的记录条件。物理状态区分 present、null、empty、absent_field；科学含义另由解释表达。
- `Interpretation`：确切测量内容、作者、依据、已知／未知及共享或研究内作用域。`category_rules` 保存类别含义、依据、支持状态与已知／未定信息；解释不等于重编码或准入批准。
- `Adoption`：本研究某材料当前采用的测量、解释引用、范围、表示和理由。
- `ExecutionInput`：一次冻结的采用内容与参数。在任务创建时保存确切采用，准备保存实际联立行，模型输入另保存数值矩阵、模型范围与贡献成员。它本身不表示计算已完成。

## 来源读取

### 新数据基础的接入读者

默认 `research_data_root` 指向相邻新项目。应用使用 `FoundationCatalog` 与 `FoundationData` 消费已安装 research-data 0.2；测试使用隔离 runtime。来源、探索、加工、正式准备及数值输入已接合，旧封存资料使用显式原格式读取，不参与新来源生产。

`FoundationData.open(database)` 只读打开六源。Grambank、WALS、D-PLACE 通过 `FoundationMeasurementSource` 构造测量，其余三个来源作为分类、树和 Area 基础资料读取，不生成虚构测量。定义保存原编码、来源声明的 scale／unit／datatype 和缺失标记，不把代码本行序解释成统计顺序。

观察定位使用新规范表名及保存的 `_source_row`，不能与旧 `records` 的 ordinal 互换。`Observation.object_key` 保留绑定的原字段，`conditions.object_id` 给出与新关联一致的规范身份；D-PLACE 同时保留 dataset 与社会集。原缺失标记解码为 null，`conditions.raw_value` 和定向 `read_location` 可读回原文字。重复观察不因相同对象或原 ID 合并。

HTTP `/api/measurements/{identifier}`、助手 `variables.read` 和材料采用读取相同定义与解释。来源章节另由 `/api/measurements/{identifier}/source` 与 `variables.source` 按需读取。前端来源页使用该接口，已删除旧 HTTP card 路由和前端读取方法。源文档阅读不覆盖研究已采用的解释。

新变量目录保存平面检索描述，不再拼装 parameter／context 卡片。现有材料引用的 `id + sha256` 继续作为引用契约，内部目录部分方法名仍待后续消费者统一后清理。关键词索引写在应用隔离目录 `runtime_root/data/foundation-search`，来源库不写入检索表。语义检索沿用原向量实现，但必须使用与新目录绑定的索引；本批没有生成新向量或切换正式索引。

### 固定关联与范围读取

`FoundationData.connections` 直接读取新包的三类关联资产。`FoundationConnections` 提供 profiles、decisions、candidates、objects、classification 和 phylogeny，保留原对象、未配语言、两端各自坐标与 Area，以及原叶／平均补枝／无树参照的区别。未知对象显式报错，读取不重配、不按当前变量值筛选。

HTTP `POST /api/researches/{id}/data-connections/read` 与助手 `data.connections` 使用同一个 `ConnectionQuery` 和返回值。目录、配对和对象明细分页，具体分类子树或数值参照按明确 ID 读取。公共分类响应不传本地 source_path，源库内容不变。范围选项目录也从这套 Glottolog／Area 读取，前端与助手保持同一结构；范围执行与完整材料探索已在第三批接通。

查语言或社会时，`objects` 可按来源 ID、名称、Glottocode、Glottolog 直录 ISO 或各来源 ISO 候选精确匹配。零命中只适用于返回的查询条件。Glottolog 分类默认列出起点或指定节点的直接分支及后代数，`classification_view=topology`（亦接受 `include_subtree=true`）返回全部节点的标识、名称、层级、父键，以及全部边和祖先。按 Glottocode 传入 `classification_view=attributes` 可读取指定节点的完整公开属性，含来源文本和来源行号。`object_features` 接受一个来源对象，默认分页返回有记录的测量。传入该来源的公开 `measurement_ids` 后，按请求顺序返回各测量的原始记录、默认语义和可用情况。无观测时观测列表为空，原值未知时仍保留记录，同一测量有多条观测时各记录均带原始行定位。例如 D-PLACE 的一个汉代社会对象可关联上古汉语，其民族志测量属于该社会对象。

开放代码 matching 导出两端总体、全部决定、候选和未配语言；attributes 读取规范 object_id（参数仍名 object_keys）；phylogeny 按 reference_ids 导出完整原根路径、补枝和独立组效应。冻结 model_input／posterior 文件保持原绑定。新资料就绪状态列出七社会集，模型输入仍标记 not_prepared；正式准备和 BM 已在第四批接入；公共资源就绪并不代表已为某项研究生成输入。

### 材料、探索和加工的统一消费

`ResearchService.exploration_assets()` 在显式新根下返回 `FoundationData`，原环境继续使用保存读取资产。探索源总体由 `foundation_reading.read_population` 构造，原 `read_observations` 提取共用派生投影，不复制一套加工算法。新对象键为规范 object_id，原数据库 ID、来源版本与原观察位置分别保留。`read_assets_id` 继续作为读取版本字段，新基础使用本地准备版本身份，源对象身份不依赖它；准备文件变化时重新打开读者，不混用缓存。

每个变量按其声明总体保留无观察、缺值、多观察及来源属性。D-PLACE 测量 dataset 与社会集分开，环境变量覆盖多个社会集时可显式选择一个；EA066 和 BirdRichness 可读取同一 EA 总体。共同样本复用固定决定，语言层X按语言原对象对齐，社会层X须在同一社会有唯一可用值，再按语言均分贡献权重；纯语言设计的贡献权重为1。探索不因缺少 BM 或 SPDE 支持而删除原对象。

HTTP、助手与可视化共用实际采用；助手只省略绘图索引和完整拓扑，科学计数保持相同。专家修订进入描述、加工与共同样本比较，公开定义不改。范围修改另存材料且沿用原解释；已保存加工值和参数不重新估计。类别、数值加工与后续连续加工复用原实现，新产物仍经共同测量登记。

开放代码的 materials 保存材料采用，observations 在已有唯一研究采用时沿用它；若同测量存在不同采用，要求指定材料而不暗选其一。context／sample 使用同一总体和固定关联。source_table 按六源原生 schema 读取原值、列选择及精确记录选择，复合身份或无单列主键时显式以原 `_source_row` 定位。原表不伪装旧卡片或旧对象哈希。

### 当前保留安装的读取

`MeasurementSource(SourceDatabase(directory))` 从准备元数据取得 `database` 和 `provenance.commit/version`，核对绑定的来源版本。没有可用身份时明确失败，不从文件夹名称推测版本。

| 入口 | 行为 |
|---|---|
| `SourceDatabase.read_rows(table, ordinal=..., source_id=...)` | 返回原行号、原 ID、完整解析记录。行号从 1 开始，两个选择条件取交集；重复或无 ID 的行可按行号定位 |
| `MeasurementSource.read_location(location)` | 读取确切源行及嵌套字段，原 null 返回 null，缺行或缺字段明确报错 |
| `cldf_measurement(parameter_id, measurement_id=..., object_kind=..., observation_unit=...)` | 从原表、CLDF 字段声明及外键构造测量，保留代码本行依据；单位和量尺可通过显式 `unit_field/scale_field` 指定 |
| `observations(measurement, binding=...)` | 读取绑定的所有观察，不按标签判断科学可用性。多绑定需明确选择，不自动联立多个来源 |

CLDF 构造器核对 Value→Parameter、Value→Object、Value→Code 和 Code→Parameter 的实际外键，避免仅凭相同 ID 误接。可选记录条件按实际字段返回，未记录的条件不制造 null，也不使观察消失。原编码字段缺席与 null 可沿绑定及原行定向核查。相同对象、重复原 ID 和相同代码本 ID 的原记录均保留，后续科学采用需处理其含义。

显式绑定允许其他来源与复合对象键，不设数据库白名单。当前不会自动为全部 AUTOTYP／其他原字段创建测量，完整来源解释、目录发现及辅助属性采用仍待接合。准备表保存的是解析后的发布记录，原发布文件仍为原始资料权威；本批没有改动解析器或原文件。

## 保存与更新

`MeasurementStore(connection)` 使用调用方提供的 SQLite 连接。`create_tables()` 显式创建四张表，调用方控制提交和回滚；该模块不打开正式数据库、不注册服务或执行计算。

| 表／入口 | 保存含义 |
|---|---|
| `measurement_definitions`／`save_definition` | 按 ID＋内容摘要保存确切定义。修订生成新内容引用，旧引用仍读原定义 |
| `measurement_interpretations`／`save_interpretation` | 保存共享或研究内解释。`latest_interpretation` 只读取指定作用域的最新保存内容，不替换已采用引用 |
| `measurement_adoptions`／`adopt` | 更新本研究材料的当前采用。拒绝无定义、错测量内容或其他研究的局部解释 |
| `measurement_execution_inputs`／`freeze_input` | 保存当时选用材料和参数；同一执行身份不能覆盖成另一份输入 |

通过内容引用可分别读取定义和解释。共享解释更新与研究当前采用独立；采用更新与冻结输入独立。原来源表始终经只读连接取得。派生测量具有自己的身份和输入关系，不复制父来源卡片；实际加工输出已在本研究内登记并作为材料采用。

应用调用方负责账户访问和实际研究存在性，新核心只校验领域引用与研究作用域。当前尚未将研究内派生产物发布为共享资源，也未提供跨研究授权取用入口。定义、探索、派生和方案回读统一读取实际采用；正式准备冻结同一测量内容。现有资产无需为语义替换重建，独立研究中的协作验证见当前状态。

## 验证范围

`tests/data/test_measurement_core.py`、`test_measurement_sources.py`、`test_source_row_reading.py` 使用临时合成数据库，覆盖来源精确定位、CLDF 外键、显式单位／量尺、重复与缺失观察、嵌套和复合键、共享／局部解释、采用更新、冻结输入、事务回滚及关闭重开后的读取。串联测试从来源构造测量，保存采用和输入，更新共享解释后重新打开数据库，核对原采用及来源仍可读。

新探索不再使用旧标签准入函数。接合验证复用来源资料及合成研究，未运行真实模型或重算科学结果。具体检查结果及遗留问题见[当前状态](../../status.md)。


## 共同解释与用途读取

`semantics.default_interpretation` 从确切定义生成可核查的共享起点，`compile_interpretation` 将所选解释编译为观察读者。`numeric_measurement` 是新探索的数值测量判断来源。`physical_state` 与 `semantic` 独立：null 可以同时具有已知 source_missing 原因；不可解释的代码仍保留原值、位置与原编码计数。

`SourceMeasurementReading` 返回定义、内容引用及共享解释。`MeasurementReading` 在此基础上给出材料身份、实际采用与解释引用。共同 HTTP 为 `GET /api/measurements/{identifier}`、`GET/PUT /api/researches/{research_id}/materials/{material_id}/interpretation`。Agent 的候选完整读取使用前者，`measurement.read`／`measurement.interpret` 使用后者。应用检查归属及当前引用，写入采用与研究引用目录在同一短事务完成。定义读取在写锁外完成，保存不修改源数据。材料附件的 `measurement_reading` 与探索／试验附件的 `measurement_readings` 保存实际采用引用，保留材料身份包含该引用；注册附件时在同一事务复制采用，之后修改原材料不影响该附件。

探索的 `measurement`、`interpretation`、`adopted_interpretations` 和 `source_code_counts` 供前端及 Agent 共同读取；`distribution_kind` 与 `recode_code_ids` 明确当前描述／加工入口的适用内容，前端不再查看旧卡片内部映射推断。原编码计数按当前范围、分页之前统计，不能把观察条数当成唯一语言数。未定代码在原编码视图可见，不混入当前有效分布。

共享维护通过 `MeasurementStore.save_interpretation` 完成。研究界面不提供修改公共解释的权限。候选读取当前共享起点，加入材料时固定所选内容；随后保存本研究解释只更新该材料采用。含混数值类别需依据，默认不全库自动解释。ordinal 源声明可展示，但没有显式类别等级时不计算累积比例。

新增合成检查覆盖类别冲突、数字裸码、物理与科学缺失分离、两研究采用、HTTP／Agent 同一描述、共享修订后读回及分页／范围计数；已有来源定义回归只读原发布资料。合成检查之外，第五批以全新 Sol 替身读取应用实际请求，完成来源核查、专家纠正、加工和共同样本准备；没有调用供应商模型 API。


## 派生登记与材料采用

`TransformProduct.definition` 和 `ReductionFit.input_definitions` 使用测量核心。产品同时保存实际输入定义、解释、输出解释及操作事实。`derived_definition` 只从明确锚点取对象类型与单位，`Derivation.inputs/input_interpretations` 指向实际采用，来源绑定不复制。输出原对象定位在探索的 `object_binding` 中，与派生定义分开。

`register_product` 在当前事务登记已执行产物的输入与输出内容；`publish_materials` 同事务固定材料采用和共同状态引用。源定义在写事务外读取。材料范围另存通过原材料采用复制，改名与材料架显示不影响科学内容。派生值域由执行声明确定，`compile_value_interpretation` 供源与派生读者共同使用；原输入行定位仅属于源观察。

材料详情保存明确的 `card_material_id`，与公共候选定义读取分开。同测量的多份材料不按列表第一项选取。旧讨论附件保留原采用，试验草稿通过实际 `source_material_id` 继承材料解释。重新取用已有派生测量时只读定义与解释，不为材料采用装载整份观察。产物默认概览省去完整输入定义与解释，完整产物仍可按需读回。

## 正式准备与数值输入

`PreparationService.create_in_session` 根据分析的实际材料或显式 `material_ids` 解析采用，`freeze_preparation` 在同一事务保存 `ExecutionInput` 与任务。任务绑定中的 `measurements`、`interpretations` 为完整冻结内容，派生数值仍取保存产物。多份同测量材料不能按列表第一项猜选。

当前解释的修改由 research/measurement_interpretations.py 保存。准备创建时，research/preparation_adoptions.py 从本次选择读取并冻结材料采用。模型定义中实际选定的 Y 和预测项决定所用材料，方案还可保存备选材料。

`prepare_analysis_wide` 必须接收定义、解释和 execution_input。源记录按冻结来源绑定读取，`compile_interpretation`／`compile_value_interpretation` 统一决定源和派生值的语义。`WideHeader` 保存完整定义、解释、采用和范围，宽表保存实际原语言／社会成员及观察定位。重开不读取当前源定义。保留运行链中的源卡片仅用于原记录定位和集合元信息；显式新数据根的准备直接读来源定义和集合成员关系。

模型 `codebooks.json` 只保存新测量定义；`input.json` 保存 `measurement_readings`、`execution_input`、`model_scope`、`sample_members` 和明确原来源。数值矩阵、贡献和方法表示随同一输入保存。输入读取核对这些内容与原贡献的一致性，前端和 Agent 的结果定义使用该份冻结内容。

准备的 `wide/schema` 返回 `measurement_readings` 定向引用，`wide/measurement` 返回完整 `FrozenMeasurementOption`。Agent 的 `data.wide_measurement` 走同一读者；自动准备概述使用冻结 schema，不重读当前公共变量。继续或编译原分析前核对实际采用，已修改含义的当前材料不能静默复用旧输入；复用准备时读取冻结的编译范围，不重新用当前分类树展开原分支。旧结果继续沿原输入读取。

新数据根通过 `prepare_foundation_wide` 进入同一宽表投影。`WideHeader.object_keys` 保存原 ID 到规范来源对象 ID 的对应，既有空映射头仍使用原保存身份。`FrozenFoundationContext` 将实际来源对象、Area、Glottolog 祖先闭包、数值参照及完整根路径保存在任务自己的 `context.json`。`open_analysis_context` 按保存格式打开原上下文，不按当前公共根替换。派生输入读取保存值，范围与解释从 `ExecutionInput` 及冻结采用取得。

数值支持按所启用的组件要求结构：BM 要求明确数值参照，SPDE 要求有效社会位置。`availability` 只说明测量共同可用，不强制这两个可选组件。补枝和原叶按保存类型处理，模型保存明确的 `phylogeny_reference_kind`，PPC 距离检查也识别补枝。旧贡献没有此字段时维持原读取。

## 安装资产与实际来源接合

来源定位、原表、固定配对和辅助属性继续从已安装资产读取，测量定义与解释从原声明建立。正式安装先核对当前六源，CLDF 验证失败、缺失 Glottolog tree 或全空库存均终止安装。复用资产时校对来源库存与安装报告。语义结构调整没有触发重建配对或检索索引。

方案读取使用材料已采用的 `MeasurementDefinition` 和解释，类别来自 `value_domain.categories`，数值能力来自共同语义函数；不再从派生 `values.codes` 或当前公共卡片猜测。描述方案未指定角色时可看全部原类别，保存或读取本身不授予执行授权。

类别合并反馈区分不存在的代码与明确缺失／未定代码，给出代码和状态，并说明省略这些映射会自动保留缺失；有新依据时应先修订实际解释。该提示不改变未知值的科学准入规则。
