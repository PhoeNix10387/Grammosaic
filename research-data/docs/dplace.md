# D-PLACE：原始结构、预处理产物与读取接口

2026-11-12 · 设计已采纳，三步已实现

## 1. 目标与本次依据

提供可以直接寻找变量、阅读定义、取出观察和形成分析表的数据基础。整理来源已有的定义与结构，集中完成格式解析和常用联接。研究中的变量解释、类别处理、观察选择、跨社会集研究设计由消费者决定。

本次直接读取保留项目中的 D-PLACE 聚合 CLDF 快照 `d82fbb6e955d3b33317b80ddc49455fe8a8b1b68`，核查原说明、schema、七张 CSV 表和原聚合程序。以下数量是该快照的实际值，不代表最新线上版本。未修改原资料、准备库、应用代码或服务。

来源文件：

- [原项目说明](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/README.md)
- [原表说明](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf/README.md)
- [CLDF schema](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldf/StructureDataset-metadata.json)
- [原聚合程序](https://github.com/D-PLACE/dplace-cldf/blob/d82fbb6e955d3b33317b80ddc49455fe8a8b1b68/cldfbench_dplace.py)

## 2. 已核实的原始结构

### 2.1 七张表

| 文件 | 行数 | 内容 |
|---|---:|---|
| contributions.csv | 128 | 14 个 dataset，以及 114 个树相关 contribution |
| societies.csv | 6,684 | 2,599 条 society 和 4,085 条用于树等资料的 languoid 记录 |
| variables.csv | 3,341 | 变量名称、定义、来源 dataset、类型、单位、主题及备注 |
| codes.csv | 16,158 | 变量的编码、标签、说明和 ord |
| data.csv | 677,862 | 观察 ID、社会 ID、变量 ID、原值、编码及原附属字段 |
| trees.csv | 114 | 树类型、枝长单位及媒体文件引用 |
| media.csv | 114 | 本地树文件的 URI 与格式 |

`sources.bib`、`trees/`、schema、许可和引用说明作为来源附件保留。读取接口提供入口，不在这一阶段展开独立的逐观察溯源系统。

### 2.2 dataset 与社会集

社会记录的 `Contribution_ID` 表示社会属于哪个社会集，变量的 `Contribution_ID` 表示测量来自哪个 dataset。这两个关系分别保存。

| 提供社会记录的 dataset | 社会记录数 | 自有变量数 |
|---|---:|---:|
| EA | 1,291 | 94 |
| SCCS | 186 | 1,781 |
| WNAI | 172 | 429 |
| Binford | 339 | 40 |
| Carneiro4 | 127 | 354 |
| Carneiro6 | 74 | 618 |
| CCMC | 410 | 1 |

另外七个 dataset 提供环境变量：ecoClimate 10 个、GMTED2010 2 个、GSHHS 1 个、Jenkins 3 个、Kreft 1 个、MODIS 5 个、TEOW 2 个。这些 dataset 在该快照中没有自己的社会目录，观察关联 EA、Binford、SCCS、WNAI 中的社会记录；各变量实际覆盖仍有差别。

因此，查询必须区分两个维度：

- `dataset_id`：变量定义来自哪个 dataset。
- `society_collection_id`：要读取哪个社会集上的观察。

使用来源完整 ID，例如 `dplace-dataset-ea`。界面可显示 EA 等简名。两者都指向同一份 dataset 目录，不另建一套同义身份。

### 2.3 核心关系

1. dataset 提供变量，社会集包含社会记录。
2. 观察以 `Soc_ID` 关联社会，以 `Var_ID` 关联变量。
3. 观察的 `Code_ID` 可关联该变量的编码定义。
4. 社会上的 Glottocode、语言层 Glottocode 列表、坐标、`xd_id` 均是可读取属性。
5. `xd_id` 等对应信息原样提供；EA 与 SCCS 的记录仍保持各自身份。读取时不自动合并，也不按 Glottocode 或坐标去重。

社会 ID 和观察 ID 沿用当前来源。原聚合程序为观察生成带 dataset 前缀的顺序 ID，故观察定位同时依赖来源快照，不能假定跨来源更新仍代表同一行。

### 2.4 会影响读取方式的实际数据形态

- 来源类型为 Continuous 的变量 95 个、Categorical 2,423 个、Ordinal 822 个，另有 1 个未声明类型。95 个 Continuous 变量均有 ColumnSpec，所有非空值均可解析为有限数。
- 原说明将空 `Value` 定义为缺失。该快照有 189,477 条空值观察，其中很多仍保留缺失类别的 Code_ID。例如 `ea-83932` 的 EA066 值为空，编码为 `EA066-NA`。
- 有 405 个“社会 × 变量”组合对应多条观察，共比一格一条多 994 行。所有观察 ID 在本次扫描中唯一。长表应完整容纳这些记录。
- CCMC1 的定义说明一条值代表一首歌，410 条社会记录对应 1,007 条观察。其来源 type 留空，但有歌曲类型编码。保留定义和编码即可，不补造社会级唯一值。
- 172 条来源标为 Ordinal 的非空观察没有 Code_ID。读取保留原值及实际编码情况，不从字符串自行猜出类别。
- EA066 被来源定义为 Categorical，编码也有 ord。因此 ord 可保留为来源顺序，不能仅凭 ord 将变量重判为 Ordinal 或连续数。
- `file:/trees/...` 是来源媒体 URI。应保持可用的 URI 字符串并解析本地位置，修正旧读取中 URI 被序列化为内部数组的技术问题。

这些差异由读件表达，不作为停用某个 dataset 的理由。

## 3. 建议的预处理产物

```text
databases/dplace/
├── README.md                 # 面向消费者的使用指南
├── original/                 # 来源发布资料与附件
└── prepared/
    ├── data.sqlite           # 可直接查询的预处理数据库
    └── manifest.json         # 来源快照、格式版本、生成信息与表规模
```

建议先采用一份 SQLite：当前规模适合本地查询，Python 标准库即可读取，并可被 Pandas 等直接使用。CSV、Parquet 等在用户请求时导出，不预先维护每个 dataset、每种列组合的重复宽表。

按 dataset 组织预处理规则和查询，不为每个 dataset 建一套框架。首先复用来源 CLDF 声明；确有结构差异时在 D-PLACE 预处理模块中明确处理。所有 dataset 均开放读取。

### 3.1 数据表

| 表或视图 | 内容 |
|---|---|
| `contributions` | 全部来源 contribution 及其类型、引用、DOI |
| `datasets`（视图） | contributions 中 type=dataset 的 14 条记录 |
| `societies` | 2,599 条社会记录及其原有属性 |
| `languoids` | 来源 societies.csv 中的 4,085 条 languoid，供附带树资料读取 |
| `variables` | 全部变量定义、dataset_id、source_type、ColumnSpec、单位和主题 |
| `codes` | code_id、variable_id、标签、说明和来源顺序 |
| `observations` | 全部原观察及可直接使用的数值解析 |
| `trees`、`media` | 来源附带资料目录，文件仍在 original 中 |
| `variable_coverage` | 按变量与社会集预生成的轻量覆盖统计 |

核心字段使用清楚的英文名称，原字段对应关系写入使用指南。补充字段保留于所属表，列表按 schema 解析，SQLite 中以 JSON 数组保存。无需另存一份整行 JSON 与核心列重复。

### 3.2 观察长表

主要字段建议为：

| 字段 | 含义 |
|---|---|
| observation_id | 原观察 ID |
| society_id | 原社会 ID |
| variable_id | 原变量 ID |
| value_raw | 原 Value，按来源空值规则解析 |
| code_id | 原 Code_ID，可为空 |
| value_number | 依来源 Continuous／ColumnSpec 解析的数值；其他变量不强制转换 |
| number_error | 数值转换或来源约束检查失败的原因，成功时为空 |
| year、sub_case、source、comment 等 | 原字段内容，便于需要时直接取用 |

dataset、社会集、编码标签和社会坐标通过索引联接读取。轻量长表默认提供观察身份、原值、编码标签和数值，详细备注与来源按列取用。

`value_number` 是便于计算的数值表示，`value_raw` 保留来源文字精度。高精度计算可按原 ColumnSpec 读取 Decimal。若原值为 `0001.2300` 且来源规定上限为 1，长表保留原文并在 `number_error` 中记录越界，`value_number` 和宽表自动数值均为空。宽表的 `issues` 可回查记录和原因，指定 `representation="raw"` 可读原值。不能仅因原文能转成浮点数就把它计为有效观测。

若 Continuous 变量的 ColumnSpec 无法解析为 JSON，`variables()`、`describe()` 和 `wide()` 的变量说明保留 `column_spec_raw` 原文及 `column_spec_error` 诊断，`column_spec` 为空。对应的非空观察仍可读取，来源缺失与约束错误分别记录。

### 3.3 缺失和覆盖

只预处理明确的结构事实：

- 有观察，Value 非空。
- 有观察，Value 按来源规则为空。
- 指定社会与变量没有观察行。
- 同一社会与变量有多条观察。

来源类别中的“不知道”“不适用”等文字保留定义，由研究判断用途；不建立全库启发式的“有效／无效”科学标签。

`variable_coverage` 统计社会集规模、观察行数、被记录社会数、至少有一个非空值的社会数、只有空值的社会数和重复观察社会数。没有观察行的社会数由社会集规模减去被记录社会数得到。明确区分观察数与社会数，均不称为“可用研究样本数”。

### 3.4 宽表

提供便捷宽表读取，默认保留指定社会集全部社会，或调用者明确给定的社会子集。缺失保持为空，不自动 complete-case 删除。

- Continuous：列值使用解析数值。
- 有编码的类别变量：列值使用 code_id，随表提供标签、定义和顺序；允许显式读取标签表示。
- 未具备明确编码的非空值：保留原值并标明该列的表示，不猜类别。
- 来源 Value 为空时，分析单元格为空，即使原 Code_ID 指向 Missing data；原编码仍能通过长表读取。
- 如果所选列存在“一格多观察”，默认不给出任意压成一值的宽表，返回涉及组合及长表读取入口。消费者可在代码中显式选择或汇总后自行 pivot。其他变量和长表照常读取。
- 允许读取多个社会集并列的记录；按原社会身份排列，不自动借 xd_id 跨集拼接，也不推断这些记录可在某项分析中直接混用。

宽表随结果提供列定义及观察行回查方式。缺失详情通过长表或查询概览取回，避免在每个单元格重复携带完整定义。

## 4. Python 读取接口草案

以下为目标接口。三步已接通本节 Python 接口，`describe` 包含定义、编码、dataset、实际覆盖的社会集及覆盖统计。先由 `access.open_database("dplace", root=...)` 取得只读数据读取对象，所有方法使用同一份准备库。

| 调用 | 用途与主要参数 |
|---|---|
| `datasets()` | dataset 定义、是否含社会目录、变量及社会规模 |
| `variables(query=None, dataset_id=None, society_collection_id=None)` | 按名称、定义、主题或 ID 找变量，同时可区分测量来源与编码社会集 |
| `describe(variable_id)` | 完整变量定义、编码表、来源类型／单位、各社会集覆盖及读法 |
| `societies(collection_ids=None, society_ids=None, columns=None)` | 社会目录和所需原属性 |
| `observations(variable_ids, collection_ids=None, society_ids=None, columns=None)` | 完整匹配长表，保留重复记录和缺失 |
| `coverage(variable_ids=None, collection_ids=None)` | 读取来源记录覆盖，显式未覆盖组合返回全未记录统计 |
| `wide(variable_ids, collection_ids=None, society_ids=None, representation="auto")` | 按前述规则形成便捷分析表与列说明 |
| `table(name, columns=None, filters=None)` | 读取其余来源表或额外字段，返回结构化记录 |

目录查询返回简短记录列表；观察读取返回可迭代记录，便于流式处理。宽表返回行、列定义及必要的表示说明。默认不引入 DataFrame 专用类型依赖。Python 使用者还可以直接通过只读 SQLite 进行自定义 SQL 查询，或交给 Pandas 读取。

`variables(query=...)` 首先提供本地文本查询，不承诺语义搜索。语义索引另行确定，消费者也可使用现有检索能力。

## 5. Agent 接口草案

保留三类工具职责，工具说明和 schema 使用英文，项目说明使用中文：

| 工具 | 输入概要 | 返回 |
|---|---|---|
| `data_catalog` | database、kind、query、来源 dataset 或社会集筛选、分页 | 数据集／变量／社会／附件目录，计数与明确可继续读取的位置 |
| `data_describe` | database、对象种类和 ID | 完整定义、编码、单位、实际覆盖和字段解释 |
| `data_read` | database、table 或 long/wide 形式、变量／社会筛选、列、输出方式 | 小型预览或供代码读取的完整数据引用 |

目录分页是可继续查询的结果组织，不截掉定义或科学信息。数据读取由调用者选择预览、完整读取或导出。默认大表返回行数、列定义、缺失／重复观察概要、实际查询条件，以及开放代码可直接使用的读取参数或文件位置；文件导出写入调用者指定的工作目录。

完整表不默认塞入模型上下文。Agent 可继续指定行、列或读取完整文件。输入错误或宽表重复冲突需说明可如何修改调用，而不将整份数据封锁。

数据工具共用 Python 读取实现；本项目不管理 Agent 的模型、循环、记忆、授权或研究状态。

## 6. 真实资料示例

用户想在 EA 社会上研究 class differentiation 与生态环境：

1. 查找变量，得到 EA 的 EA066、Jenkins 的 BirdRichness 等变量和 Kreft 的 VascularPlantsRichness。
2. 阅读定义，EA066 的来源类型是 Categorical；Richness 的来源类型是 Continuous。四个 Richness 变量自身的来源 dataset 不变。
3. 将 `collection_ids` 指定为 `dplace-dataset-ea`，按社会 ID 读取观察。
4. 生成 EA066 与 BirdRichness 宽表时，默认保留 EA 的 1,291 条社会记录，空值原样保留。
5. Agent 或分析代码决定如何选择共同样本、处理类别和开展分析，数据基础继续提供定义和原记录。

本次实际扫描中，EA066 在 EA 上有 1,291 行、1,109 个非空值；BirdRichness 有 1,291 行、1,226 个非空值。两者的共同非空社会数须按实际联接查询，不能从两个边际数量推算。

示例原记录：

| observation_id | society_id | variable_id | value_raw | code_id |
|---|---|---|---|---|
| ea-83916 | Aa1 | EA066 | Absence of distinctions | EA066-1 |
| jenkins-1959 | Aa1 | BirdRichness | 205.0519137 | 空 |
| ea-83932 | Ab16 | EA066 | 空 | EA066-NA |

数值读取保留来源精度，三位小数等展示格式由消费者决定。

## 7. 实施顺序与必要验证

审阅通过后按三个小阶段实施：

1. 建立目录、定义与原观察读取：核对所有 dataset、表规模、ID 和外键，保证 society 与 languoid 分开，来源补充字段可读取。
2. 增加数值解析、编码联接、覆盖概览和宽表：用真实 EA066、Richness、Binford、SCCS 及 CCMC 记录验证不同形态。明确测试空 Value 但有 Code_ID、多观察、缺 Code_ID 和本地媒体 URI。
3. 接通 Python、Agent 与 CLI：验证同一查询得到一致的资料，完整表能被开放代码取用，读取不修改准备库。该来源实现阶段不切换应用；后续 Grammosaic 消费者已完成替换。

每阶段均以来源实际记录作核对，并用少量合成边界例验证行为。保留全部原始资料和研究产物。三步已完成，实际读取方式见[使用说明](../databases/dplace/README.md)。

## 8. 已采纳的方向与实施边界

已采纳：一份 SQLite 作为主要预处理产物；完整长表作为基础读取；宽表提供便捷组装且不隐式合并多观察；缺失解释限于来源明确的结构事实；Agent 使用三类数据工具并可把完整资料交给自由代码。

D-PLACE 的三个工具与 CLI 已按本设计接通，其他来源的实际字段随各来源实现确定。配对、跨社会集合并的科学方法和研究层编码决定分别留待其对应工作。

## 9. 第一步实现记录

- `preprocessing/dplace.py` 从原 CLDF CSV 生成 `data.sqlite` 与 manifest，按来源 type 分开社会和 languoid。全部字段直接保存原单元格文字，schema 保留字段映射与表级声明。
- `access.py` 提供只读目录、定义、社会和观察访问。普通读取解码来源 null、列表、元数据数字和 JSON；`table(raw=True)` 可逐字段还原 CSV。数值派生与覆盖统计见下节第二步实现。
- 七表 704,401 条记录逐字段核对通过；14 个 dataset、2,599 条社会、3,341 个变量和 677,862 条观察均完整保留。原缺失编码、多观察和补充字段没有被删减。
- 新准备库位于 `databases/dplace/prepared/`，原资料已归入 `databases/dplace/original/`，manifest 以相对路径引用。该第一步历史检查没有切换 Grammosaic 的依赖与数据读取路径；当前应用已完成接合。
- 第一步后的数值解析、覆盖概览和宽表现已由第二步接通，见下一节。Agent 工具和 CLI 已由第三步接通。当前不维护重复的整行 JSON 或旧卡片。

## 10. 第二步实现记录

- 新增 `preprocessing/dplace_analysis.py`，在原观察上追加 value_number、number_error、source_missing。原字段与原单元格不变，派生字段在 schema 中单独列出；raw=True 默认仍只返回原字段和源行号。
- 预生成 variable_coverage 的 3,413 个实际变量—社会集组合，分别统计社会、观察、来源空值、未记录和重复记录。显式查询无观察组合时按所选社会集补零。
- 长表可直接联接编码标签、说明、顺序、测量 dataset 和社会集。新增 coverage 与 wide，宽表保留所选社会全集、列定义、查询条件、来源及解析问题。
- 自动表示在所选范围内确定：Continuous 用数值，其余有完整编码时用 code_id，否则整列原值。类别 ord 不改变其变量类型，原值与标签表示均可显式选择。
- 复用真实快照，56,224 个数值成功解析，189,477 条来源缺失保留。原七表逐单元格核对继续通过；EA066 与 BirdRichness 共同非空集合独立对照 CSV，CCMC1 多观察明确返回冲突。
- 新项目生成库更新为 dplace-prepared-v2。该第二步历史检查没有改变原发布资料、当时应用依赖、读取路径、账户和研究；后续应用接合已完成。

当前实现的数值解析支持来源声明的 decimal/integer/float/double/number，以及数字上下界。decimal 接受科学计数法；REAL 精度以原值回读补充，非有限、溢出及下溢有明确错误，不作为来源缺失。其余复杂 ColumnSpec 格式尚未作为通用 CSVW 解析器实现。

## 11. 第三步实现记录

`tools.py` 实现 data_catalog、data_describe、data_read 和统一调用入口，`cli.py` 复用同一工具调用。英文工具定义可供宿主注册；未引入 MCP 或模型客户端。详见[接口说明](agent-interface.md)。

默认概览、显式分页、完整读取和 JSONL／CSV 导出均可用。完整数据连同列定义和来源交给开放代码，原始字符串、空值、嵌套字段和精确小数的编码均有说明。模型参数通过 JSON Schema 边界检查，预期错误提供可操作反馈，意外异常继续抛出。

真实资料验证了目录发现、定义读取、宽表导出和代码重读的一致性，临时普通安装与 console entry 也已核查。该第三步历史验证没有替换 Grammosaic 的旧包、数据绑定或服务；当前应用已安装新包，保存研究保留原绑定。
