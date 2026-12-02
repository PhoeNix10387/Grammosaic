# Grambank：原始结构、预处理产物与读取接口

状态：三步均已实现，Python、Agent 工具与 CLI 共用同一准备库。Grammosaic 已接入当前准备库。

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

`Language_level_ID` 是对象所属的语言层标识，多个被编码对象可以共享它。读件保留两者，不把方言观察折叠成语言层观察。4 条 family 记录也保留原层级，不沿用旧应用中的默认排除。

来源自己的 `Macroarea`、`Family_level_ID`、`Family_name`、`lineage` 与坐标原样提供。新增 AUTOTYP Area、与当前 Glottolog 的对应及 EDGE 计算信息在后续关联工作中处理，不覆盖此处来源属性。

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

## 3. 建议的产物

```text
databases/grambank/
├── README.md
├── original/
└── prepared/
    ├── data.sqlite
    └── manifest.json
```

采用与 D-PLACE 一致的产物形式和只读方式，结构仍按 Grambank 自身语义组织。准备库包含：

| 表 | 建议内容 |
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

只生成一份准备库，不预存所有变量组合的宽表。完整原附件保持可寻址，manifest 记录来源位置与快照。实施时可继续只读使用原资料所在目录，资产最终归拢单独处理。

## 4. Python 读取设计

通过 `open_database("grambank", root=...)` 取得只读 reader。复用现有接口中确实共通的职责，不为 Grambank 增加虚构社会集参数。

| 接口 | 用途 |
|---|---|
| variables(query=None) | 按 ID、问题、定义和来源主题查找变量，返回精简目录 |
| describe(variable_id) | 完整定义、编码、来源分组、覆盖统计和附件位置 |
| languages(language_ids=None, levels=None, columns=None) | 按原 ID 与来源层级取对象属性；默认全部 |
| observations(variable_ids=None, language_ids=None, columns=None) | 完整匹配长表，包含来源缺失行 |
| coverage(variable_ids=None, language_ids=None) | 全库使用预生成统计，指定对象子集时按该子集计算 |
| wide(variable_ids, language_ids=None, representation="code") | 一行一个来源对象，列定义随表返回 |
| table(name, columns=None, filters=None, raw=False) | 所有来源表与补充字段的直接读取 |

宽表默认保留所选对象全集，以 code_id 表示类别。可显式选 `raw` 保留包括 `?` 在内的原值，或选 `label` 读取原代码说明；列元数据明确实际表示。默认 code 与 label 模式下来源缺失为 null，未记录也为 null，区别可从覆盖统计及长表读回。raw 模式中无行仍是 null，来源未知为 `?`。

默认 code_id 能防止将 `1/2/3` 误读成数值测量。需要 0/1 矩阵时，调用者可取 raw 并按明确编码规则转换。本项目不自动决定事件方向、生成二值派生列或删除 complete-case 之外的对象。

若后续来源出现重复组合，长表全部保留，宽表返回冲突组合和长表入口，不任取第一条。只核对引用完整性、读取正确性及是否能够形成请求的表，不叠加科学准入条件。

Python 可直接取得完整迭代记录或只读 SQLite 连接，支持自定义 SQL 和开放代码。

## 5. Agent 与 CLI 接合

沿用 `data_catalog`、`data_describe`、`data_read`，扩展 database=grambank。

- catalog 增加 languages 目录，提供变量、对象、表及附件概览。
- describe 提供变量、language、表结构和来源读取。
- read 支持 long、wide、coverage、table，增加明确的 language_ids 选择。
- 保持默认概览、显式分页、完整读取和 CSV／JSONL 导出。定义和来源字段按需读取。
- 根目录、准备库路径由宿主配置，研究导出写入消费者目录，不回写数据基础。

工具按数据库解释参数；D-PLACE 的社会集选择仍有其原含义，Grambank 不接受该筛选并静默忽略。CLI 与 Python 使用同一读取实现。具体字段名在实施时同现有 schema 一并调整，不引入新的通用实体框架。

## 6. 真实例子与核对方式

GB059 在该快照上有 2,387 条观察：0 为 1,070 条、1 为 961 条、? 为 356 条；另外 80 个来源对象没有该变量的观察。

因此，默认全范围宽表应有 2,467 行，其中 2,031 行为已编码类别、436 行为空。长表保留 2,387 行，允许区分未知编码和未记录。这个数是来源记录覆盖，不等同于任何后续配对或建模的样本数。

同理，GB052 的 2,428 条观察含 2,073 个 0、155 个 1 和 200 个 ?，另有 39 个未记录对象。读取层完整表达这些事实，研究再决定关注哪类观察和如何处理未知。

## 7. 建议实施顺序

1. **原资料与定义读取。** 建库并接通语言、变量、编码、观察及补充表。逐字段对照六张 CLDF 表；核查 ID、关联及列表字段。保留 family 和 dialect 原记录。
2. **覆盖与分析表。** 接通来源缺失、编码联接、范围查询与宽表。用 GB059、GB052 和多类别 GB024 的真实资料核对，补充重复组合等少量合成边界例。
3. **Agent、CLI 与独立取用。** 接入现有三类工具，验证概览后按需读取、完整导出、开放代码重读以及 D-PLACE 读取不受影响。

每步更新使用说明。以上三步是独立来源实现的历史分批范围，不含跨库匹配、重新拟合或服务发布。三步及后续 Grammosaic 应用接合均已完成。


## 8. 第一步实际实现

`preprocessing/grambank.py` 导入六张 CLDF 原表和两份可选分组表，生成 `grambank-prepared-v1`。原单元格、原行序、补充列与 schema 完整保存。来源资料不被修改，附件以相对路径引用。预处理检查结构引用与编码所属变量，分组额外特征名原样保留。

`access.py` 中 GrambankReader 与 DplaceReader 共用只读表访问和字段解码，数据库自身查询保持分开。已提供 variables、describe、languages、observations、table、schema 和只读 SQL 连接。变量目录精简返回，完整定义通过 describe 或 table 读取。

实际普通读取将来源 `?` 解码为 None，raw=True 可读回原值；坐标按 Decimal 解码，编码保留字符串，列表按来源声明解析。source_missing 派生列、覆盖统计、编码标签联接和宽表现已由第二步接通。Agent 和 CLI 已由第三步接通 Grambank，详见接口说明。

真实资料核对覆盖全部六张 CLDF 表与两份分组表的逐字段原值和行序，同时核对额外特征名与目录搜索。自包含检查覆盖未知值、有效 0、多类别、方言和语言层对应、精确文字及列表、只读与错误引用。当前使用见[数据库指南](../databases/grambank/README.md)。


## 9. 第二步实际实现

准备库更新为 `grambank-prepared-v2`，原字段保持不变。`source_missing` 按来源 null 声明生成；`variable_coverage` 保存全部 195 个变量的总体统计。范围统计复用同一 SQL 计数方法，覆盖中区分观察行和来源对象，允许空范围和完全未记录的变量。

长表增加原编码文字与说明，GB024 的 `code_value=3` 与 `code_label=both.` 分别提供。wide 支持 code、label、raw 和逐变量表示，保留所选总体。默认不增添坐标等宽表属性，消费者可按 language_id 联接 languages。原缺失与未记录的差别可从原值、长表和 coverage 读回。

重复观察保留于长表，形成宽表时明确返回冲突及回读参数。无编码的非缺失观察保留原值；code／label 模式用 issues 说明无法表示的原因，不将其伪装成来源缺失。完整定义、代码本、列表示和来源随宽表返回。

用原 CSV 独立核对 GB059、GB052、GB024 的全范围及方言子集，检查三种表示和覆盖。原表逐字段核对继续通过，合成数据补验重复观察、无编码非缺失值、空范围和来源 null 声明继承。这些 Python 分析数据能力现已由第三步接入 Agent 工具和 CLI。


## 10. 第三步实际实现

沿用 data_catalog、data_describe、data_read，新增 database=grambank、languages 目录、language 定义和 language_ids 范围。默认 dataset 目录提供 Grambank 本身的规模概览，未构造社会集层级。来源和后续读取参数均保留数据库身份。

目录提供简短变量／对象信息，完整定义、代码本和覆盖可按需读取。附件目录给出本地文件／目录实际位置。长表默认提供身份、原值、缺失和编码字段，其他补充字段可通过 columns 或 table 读取。wide 的 auto 显式采用 code，逐变量表示也支持 auto。raw_fields 标明所选原值列，原缺失标记与无观察的 null 分开解释。

概览、分页、完整读取和 JSONL／CSV 导出均复用既有机制。重复单元格的错误回执保留 Grambank 和语言范围，指向可直接读取的长表。CLI 增加 --languages，其他命令共用同一工具边界。具体用法见[接口说明](agent-interface.md)。

实际验证包含 D-PLACE 回归、Grambank 的目录到完整导出、分页与重复冲突接续、原值及标签、来源缺失与未记录的保留。另在临时目录普通安装新包，从项目外执行 console entry，完成定义、覆盖和导出重读。GB059／GB052／GB024 宽表保留 2,467 条对象，其中三项共同非缺失 1,751 条；GB059 原值 CSV 的 356 个 ? 与 80 个无观察单元格保持可区分。没有安装覆盖应用依赖、调用真实模型或启动服务。
