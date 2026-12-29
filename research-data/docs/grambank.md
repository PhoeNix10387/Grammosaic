# Grambank：原始结构、预处理产物与读取接口

Python、Agent 工具与 CLI 共用同一准备库。可直接运行[数据库指南](../databases/grambank/README.md)中的示例。

## 1. 资料边界

目标是提供可以直接查询定义、读取原观察、形成分析表的 Grambank 数据。以来源发布的 CLDF 为入口，保存其全部记录和补充字段。具体研究负责解释、样本选择和重编码。

本次检查的是本地固定快照 `37f73da55cf8b426c82383f46a972bc59ce6cf76`，以下数字均指该快照。原资料位于 `databases/grambank/original/`，沿用同一固定快照。

资料依据：

- [来源 README](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/README.md)
- [CLDF 表说明](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/README.md)与[机器可读 schema](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldf/StructureDataset-metadata.json)
- [来源生成程序](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/cldfbench_grambank.py)
- [编码说明](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/raw/grambank.wiki/Basics-of-coding-Grambank.md)与[变量分组说明](https://github.com/grambank/grambank/blob/37f73da55cf8b426c82383f46a972bc59ce6cf76/docs/feature_groupings/README.md)

CLDF 已经过来源维护者的编码整理与发布筛选。这里复用其发布结果，不重新执行上游工作表冲突解决或恢复未发布观察。来源已有的注释、引用及编码人字段保留可读，不另建逐观察溯源系统。

## 2. 已核实的结构

### 六张核心表

| 来源文件 | 实际行数 | 内容 |
|---|---:|---|
| languages.csv | 2,467 | 被编码对象、名称、Glottocode、层级、语言层对应、坐标、分类路径 |
| parameters.csv | 195 | 变量问题、完整 Markdown 定义、负责编辑及分组属性 |
| codes.csv | 398 | 每个变量自己的编码、标签与说明 |
| values.csv | 441,663 | 对象×变量的原观察、原值、编码、注释、来源及编码人 |
| contributors.csv | 139 | 贡献者及角色 |
| families.csv | 215 | 来源附带的语系 Newick 分类树 |

`sources.bib`、本地 Wiki、许可与引用信息作为来源附件提供。两份 `feature_grouping_for_analysis.csv` 和 `feature_grouping_for_coding.csv` 保持各自身份：前者辅助按研究主题寻找变量，后者是来源编码组织资料。分类用于浏览，不限制变量用途。

实际编码分组表有 195 行，分析分组表有 207 行：后者额外列出 12 个二值化特征名，如 GB024a／GB024b。它们没有在本次 CLDF 的 195 个变量和观察表中作为独立测量发布。保留分组原表，但变量目录只列实际发布的测量，不因分组文件出现一个名字就声称存在对应观察，也不要求这 12 行通过原变量外键检查。

### 对象身份

`Language_ID` 指向 `languages.ID`，当前快照的 ID 与 Glottocode 可核对使用，但读件身份仍采用来源 ID。语言记录的 `level` 实际包含 2,393 条 language、70 条 dialect、4 条 family。

`Language_level_ID` 是对象所属的语言层标识，多个被编码对象可以共享它。读件保留两者，不把方言观察折叠成语言层观察。4 条 family 记录计入来源总体，但不参加[语言与社会配对](language-society.md)。

来源自己的 `Macroarea`、`Family_level_ID`、`Family_name`、`lineage` 与坐标原样提供。AUTOTYP Area、Glottolog 对应及 EDGE 参照由关联库提供，不覆盖此处来源属性。

### 编码与缺失

189 个变量的编码域是 `0/1`，另外 6 个为多类别：GB024、GB025、GB065、GB130、GB193、GB203。所有变量的 ColumnSpec 均为空。编码含义依所属变量读取，不能把数字外观当成连续量或排序依据。

例如 GB024 的 `1` 为 Num–N、`2` 为 N–Num、`3` 为 both。预处理保留三个类别，不自动拆成两个二值测量。

观察原值分布：

| 原值 | 观察数 |
|---|---:|
| 0 | 242,782 |
| 1 | 112,315 |
| 2 | 5,410 |
| 3 | 1,518 |
| ? | 79,638 |

CLDF 明确声明 `?` 是 Value 的 null 标记。其原观察行、注释等仍存在，Code_ID 为空。来源编码说明允许 `?` 表示信息不足或已有信息仍无法确定编码，不从符号本身推断原因。

当前没有重复的“对象×变量”观察组合。2,467×195 的完整矩形中有 39,402 个组合没有观察行。覆盖需要区分已编码、来源未知和未记录，不能把 0 当作缺失。

### 定义读取

195 个变量均有完整 Description，包含编码过程、示例和相关说明。主定义使用该发布 CLDF 的内容。对应本地 Wiki 可按需读取，不要求消费者进行两份文本核对，也不把说明抽取或模型生成摘要作为取数前提。

逐文本比较时，131 份 CLDF 定义与本地同名 Wiki 完全相同，其余 64 份并非逐字相同。本轮只确认两种表示存在差别，不判断哪一份较新或科学上更准确。选择 CLDF 作为默认读取，是为了与本次发布观察保持同一数据入口；Wiki 保留独立来源标识，不自动覆盖定义。

## 3. 预处理产物

以下路径相对于[公开资料根目录](../README.md#安装与读取)。

```text
databases/grambank/
├── original/
└── prepared/
    ├── data.sqlite
    ├── discovery.sqlite
    └── manifest.json
```

[预处理程序](../research_data/preprocessing/grambank.py)读取六张 CLDF 表与两份可选分组表，核对结构引用及编码所属变量，生成 `grambank-prepared-v2`。[发现索引](measurement-discovery.md)单独定位正文分节。

| 表 | 内容 |
|---|---|
| languages | 全部来源观察对象与原属性 |
| variables | parameters 的完整定义与原附属字段 |
| codes | code_id、variable_id、原编码文字与解释 |
| observations | observation_id、language_id、variable_id、value_raw、code_id，以及全部原附属字段 |
| contributors、families | 原贡献者和分类树 |
| analysis_groups、coding_groups | 两份来源分组资料，保留原列和原行 |
| variable_coverage | 每变量的对象规模、观察数、已编码数、来源缺失数、未记录数、重复组合数 |

原单元格文字按 D-PLACE 的方式保存，schema 保留原字段名、类型、分隔符、空值规则及字段映射。普通读取按 schema 解码，`raw=True` 可读原文字。Source、Coders、Patrons、lineage 按各自来源分隔符解析。

`source_missing` 作为派生字段表示来源声明的 null。它与 code_id、原值分开保存；不增加研究层的“可纳入／不可纳入”标签。Grambank 不需要连续数值解析列。

只生成一份准备库，不预存所有变量组合的宽表。完整原附件保持可寻址，manifest 记录来源位置与快照。

## 4. Python 读取

通过 `open_database("grambank", root=...)` 取得[只读连接](../research_data/access.py)。

| 接口 | 用途 |
|---|---|
| variables(query=None) | 按 ID、问题、定义和来源主题查找变量，返回精简目录 |
| describe(variable_id) | 完整定义、编码、来源分组、覆盖统计和附件位置 |
| languages(language_ids=None, levels=None, columns=None) | 按原 ID 与来源层级取对象属性；默认全部 |
| observations(variable_ids=None, language_ids=None, columns=None) | 完整匹配长表，包含来源缺失行 |
| coverage(variable_ids=None, language_ids=None) | 全库使用预生成统计，指定对象子集时按该子集计算 |
| wide(variable_ids, language_ids=None, representation="code") | 一行一个来源对象，列定义随表返回 |
| table(name, columns=None, filters=None, *, raw=False) | 所有来源表与补充字段的直接读取 |

宽表默认保留所选对象全集，以 code_id 表示类别。可显式选 `raw` 保留包括 `?` 在内的原值，或选 `label` 读取原代码说明；列元数据明确实际表示。默认 code 与 label 模式下来源缺失为 null，未记录也为 null，区别可从覆盖统计及长表读回。raw 模式中无行仍是 null，来源未知为 `?`。

例如 GB024 的 `code_id` 为 `GB024-3` 时，长表的 `code_value` 是字符串 `3`，`code_label` 是 `both.`。非缺失值若没有对应编码，宽表的 code 和 label 表示为空，`issues` 保留原因，仍可从 raw 取回原值。需要 0/1 矩阵时，调用者可取 raw 并按明确编码规则转换。本项目不自动决定事件方向、生成二值派生列或删除 complete-case 之外的对象。

若后续来源出现重复组合，长表全部保留，宽表返回冲突组合和长表入口，不任取第一条。只核对引用完整性、读取正确性及是否能够形成请求的表，不叠加科学准入条件。

Python 可直接取得完整迭代记录或只读 SQLite 连接，支持自定义 SQL 和开放代码。

## 5. Agent 与 CLI 接合

选择 `database="grambank"` 后，`data_catalog` 列出变量、对象和附件，`data_describe` 展开完整定义、编码及覆盖。`data_read` 以 `language_ids` 选择范围，命令行用 `--languages`。传入 D-PLACE 的社会集条件会报错。宽表的 `auto` 使用 code，`raw_fields` 列出实际返回的原值列。分页、导出及重复单元格的回查见[工具说明](agent-interface.md)。

## 6. 真实例子与核对方式

GB059 在该快照上有 2,387 条观察：0 为 1,070 条、1 为 961 条、? 为 356 条；另外 80 个来源对象没有该变量的观察。

因此，默认全范围宽表应有 2,467 行，其中 2,031 行为已编码类别、436 行为空。长表保留 2,387 行，允许区分未知编码和未记录。这个数是来源记录覆盖，不等同于任何后续配对或建模的样本数。

同理，GB052 的 2,428 条观察含 2,073 个 0、155 个 1 和 200 个 ?，另有 39 个未记录对象。读取层完整表达这些事实，研究再决定关注哪类观察和如何处理未知。

GB059、GB052 和 GB024 三项共同非缺失的对象有 1,751 个。[原表测试](../tests/test_grambank.py)逐字段对照来源及行序。[覆盖与宽表测试](../tests/test_grambank_step2.py)核对全范围和方言子集，另构造重复观察、非缺失但无码、空范围和继承空值声明等情形。[工具测试](../tests/test_grambank_tools.py)检查分页、冲突后的长表回查和导出重读。
