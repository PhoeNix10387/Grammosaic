# Agent 数据工具与命令行

使用前按[安装与读取](../README.md#安装与读取)指定 `RESEARCH_DATA_ROOT`。示例中的导出路径请换成资料目录之外尚不存在的文件。

## 使用边界

三个工具与命令行复用来源读取器与关联读取器，来源入口为 `access.py`，对象谱系参照入口为 `linking/language_references.py`，地理补充入口为 `linking/geographic_areas.py`，语言—社会配对入口为 `linking/language_society.py`。定义、覆盖、长表、宽表、补充树和 Area 赋值不在工具层重复计算。工具定义和反馈使用英文，本说明使用中文。

本项目提供普通 Python 函数和 JSON Schema。宿主负责将这些定义接入模型的工具调用，并把返回对象交回模型。这里没有模型客户端、Agent loop 或 MCP 服务。Grammosaic 已接入这些工具和只读资料。

## 三个工具

| 工具 | 参数与用途 | 返回 |
|---|---|---|
| `data_catalog` | 发现来源适用的数据集、变量、对象、章节、Area 或树目录，具体种类见下文；query 为本地文本查询 | 简短目录、total、next_offset、详情定位方式 |
| `data_describe` | 读取来源适用的变量、章节、对象、节点、树元数据、表结构或来源；identifier 为对象 ID 或表名 | 完整定义、编码、覆盖或来源／字段 metadata，不截断文本 |
| `data_read` | 来源形式为 long/wide/table/coverage/discovery/ancestry/subtree/tree，关联形式及选择参数见下文 | 行数、列定义、摘要、精确查询、来源，以及按所选方式返回的数据 |

`data_catalog` 与 preview 默认每页 20 条，offset/limit 明确指定页。目录末页和读取末页的 next_offset、read_again 为 null。full/export 不受分页 limit 限制。

同名表在不同来源中可能按不同单位记行。`data_catalog(kind="tables")` 的目录项、`data_describe(kind="table")` 的 `data` 和 `data_read(form="table")` 的 `summary` 共用[原表行含义说明](../research_data/source_catalog.py)。[WALS 语言表](wals.md)的 `record_kind` 说明如何区分语言和分类节点。Grambank 语言表、D-PLACE 社会与观察表、Glottolog 与 EDGE 节点表的 `population` 说明各自的标识和计数单位。说明所指的字段属于原表，实际返回哪些列仍由 `columns` 决定。原表行数按 `table_row` 统计，工具不会自动筛选或合并记录。

`data_read` 的 mode：

- `overview`：默认。返回选中资料的完整行数、列说明、空值计数及适用的来源缺失／数值错误统计，附下一次可用的预览查询。
- `preview`：读取明确的一页，同时返回总行数和下一页位置。
- `full`：返回全部选中记录，不设置隐式上限。
- `export`：把完整选中记录写入消费者指定位置，返回文件与 metadata 路径。数据文件和元数据文件都应写入消费者目录。指定路径和解析符号链接后的路径均须在受保护的原始资料、预处理资料和数据安装目录以外。

D-PLACE 长表默认给出观察身份、原值、编码、数值、来源缺失和数值问题，以及编码标签、变量 dataset、社会集。Grambank 长表默认给出观察 ID、language_id、变量、原值、Code_ID、source_missing、原代码文字 code_value 和原代码解释 code_label。备注、出处等补充字段可通过 columns 明确取出，或使用 table 形式读取全部字段。显式选列按调用者要求执行，查询条件仍保留在回执中。

省略 `columns` 或传 `null` 时使用默认列。显式选列须至少指定一列，每个字段名只能出现一次。原表、长表、宽表、覆盖统计、树和三类关联都按请求顺序返回行和列定义，并以同一顺序写入 JSONL 和 CSV。即使只需要计数，也请使用 `mode="overview"`，不要传 `columns=[]`。空结果仍有列定义，CSV 保留表头。发现资料 `form="discovery"` 始终按完整记录结构读取，不支持自选列。

覆盖统计 `form=coverage` 不提供 `_source_row`。如需已存覆盖表的行号，请使用 `form=table`、`table=variable_coverage`。

Glottolog 的 `ancestry`、`subtree` 和 EDGE 的 `tree` 可以在 `columns` 中指定 `_source_row`，回查同一快照 `nodes` 表中的原行。行号不会按请求中的路径顺序重新编号。Glottolog 祖先按从根到父节点的顺序返回，子树内的后代按节点表的顺序返回。EDGE 即使只读取一列，也保留所选末端到原树根的全部节点和共同祖先。若需追踪边，应同时读取节点标识和 `parent_id`。

表级 `filters` 支持字段等值或列表匹配。原字段按来源文字匹配，`None` 匹配来源声明的空值。派生数值列使用实际类型，布尔字段按来源声明匹配。特殊字段 `_source_row` 仅接受从 1 开始的 SQLite 正整数或其列表。传 `true`、`"1"`、`1.0`、`null` 或在列表中混入这些值都会使整个请求失败。普通字段查询和合法行号查询可以没有匹配行。

宽表保留所选对象全集。D-PLACE 的对象是社会，Grambank 的对象是来源 languages 记录，可能属于语言、方言或语系层级。长表按观察行计数。`raw_fields` 按输出列序列出以原值呈现的变量，`raw_cells` 表示所选列中是否有此类变量。只选择标识列时，列表为空，标记为假。

`null_cells` 只统计输出中的空值。Grambank 的原值宽表保留 `?`。D-PLACE 的原值宽表中，来源声明缺失和没有观察都可能成为空值，多条观察也无法直接归入一个单元格。应结合 `issues` 与长表的观察标识、`source_missing` 和 `number_error` 核对。需要逐字核对来源字段时读取 `form=table` 并指定 `raw=true`。

## 适用于变量发现的结构化资料

D-PLACE、Grambank、WALS 已提供独立的发现资料补充库，复用现有定义、编码与正文。生成方式与保存规则见[资料设计](measurement-discovery.md)。工具读取不会自动生成补充库。

- `data_catalog(kind="measurements")`：简短测量目录，query 匹配现有字段，D-PLACE 可指定 dataset_id。目录保留来源与详情入口，不附全部定义或代码本。
- `data_catalog(kind="documents"或"sections", variable_id=...)`：相关正文或分节目录；sections 还可按 document_id 选择。返回名称／标题路径与可直接调用的详情入口。
- `data_describe(kind="measurement", identifier=来源变量ID)`：完整来源字段及代码本，D-PLACE 包含所属 dataset。
- `data_describe(kind="document"或"section", identifier=目录返回的ID)`：完整原文或单节原文。
- `data_read(form="discovery", discovery_kind="measurements"/"codes"/"documents"/"sections"/"links")`：复用 overview、preview、full、export。所有种类可指定 variable_id；sections／links 可指定 document_id；measurements 可指定 query 及 D-PLACE dataset_id。

文档／分节 overview 不读取正文，full／export 包含完整选定正文。来源定义、全部代码和正文始终可读；分节没有 token 上限。WALS 共享章节以 `shared_context` 关联；`content_role` 与 `scope` 分别描述内容角色和适用范围，不能将共享章节一概视为背景或每项变量的专有定义。没有新建 Agent 工具或检索服务。

```bash
research-data --database grambank catalog --kind sections --variable-id GB059
research-data --database dplace describe --kind measurement EA066
research-data --database dplace read --form discovery --discovery-kind codes --variable-id EcoRegion --mode full
```

导出使用相同的 `--mode export --output-path <消费者文件> --output-format jsonl`，不写回源 prepared。源定义的位置、原顺序和嵌套字段保留。此目录是资料读取入口，尚无语义向量排名。

## 数据库与对象选择

WALS、Grambank 和 D-PLACE 的长表、宽表与覆盖率按来源目录核对指定的测量、语言、社会和资料集编号。混入任何未知编号时，整个请求返回 `invalid_request`，避免只读取部分对象而误判资料缺失。有效对象之间没有对应观测时，长表可以为空。直接读取原表时，`filters` 是按字段值查找，允许没有匹配行。

目录与 Python 读取器也核对显式指定的身份。地理、谱系关联按完整对象目录分别核对来源、社会集和对象 ID，再取交集并应用资格条件。配对则按指定方案及语言侧或社会侧核对对象。例如 `collection_ids=["dplace-dataset-ea", "typo"]` 会报告未知社会集，`collection_ids=[]` 选中零个社会集。已知对象不满足另一项有效条件时允许返回零行。对象 ID 列表重复列出同一成员只选一次。省略成员条件才表示不限该项。

`database` 接受六个来源 dplace、grambank、wals、autotyp、glottolog、edge，以及关联资源 language-references、geographic-areas、language-society，省略时沿用 D-PLACE。目录、定义、明细及导出回执都标明实际数据库；翻页和冲突恢复参数保留原数据库与对象范围。

宿主提供的 `path` 或 `root` 只用于定位。打开时先核对[准备库自身的身份](design.md#预处理清单与核对)。例如为 Grambank 指定 WALS 的 `data.sqlite`，即使两者都含 `observations`，也会在读取观察前返回 `invalid_request`。命令行退出码为 1。请核对实际文件和来源选择，不能通过改目录名重新指定来源。

| 需求 | D-PLACE | Grambank |
|---|---|---|
| 发现对象 | societies | languages |
| 对象定义 | society | language |
| 观察与宽表范围 | collection_ids、society_ids | language_ids |
| 覆盖范围 | 来源社会集 | 全部来源对象或指定 language_ids |
| 默认宽表表示 | auto 按来源类型取数值或代码 | auto 使用 code_id |
| 文字类别解释 | 原代码标签 | codes.Description，如 absent、present、Num-N |

Grambank 支持 code、label、raw 宽表以及逐变量表示；数字外观的类别不自动转换为连续数值。D-PLACE 专用的社会／社会集条件与 Grambank 语言对象条件不能互用，错误反馈会指出应使用的参数。

`table` 形式统一使用 filters。具体语言／方言层级、原分类、坐标和其他属性可以从 languages 表读取；不将 language_level_id 当作观察身份，也不折叠同语言层的不同对象。

附件目录提供原资料的可读位置，完整定义可按需读取；原附件保持只读。资料中的来源路径由宿主读取，不要求模型自行猜文件位置。

## 多来源资料组装

实际取用示例及真实核对见[完整消费链](consumption.md)。来源长表使用局部对象 ID，关联资源使用带来源前缀的 ID；D-PLACE 还需保留社会集身份。dataset 表示测量来源，不替代 society_collection_id。普通长表 value_raw 遵循来源 null 声明；核对 `?` 等原文字时使用 table＋raw，表定义给出规范字段与原列名映射。两端地理与谱系参照分别读取。

## Python 宿主接入

读取器的 `schema(table)` 给出字段解码实际使用的类型、空值标记和分隔符，列声明优先于表级默认值。显式空列表 `null=[]` 会取消继承的空值标记。核对来源原始声明时，读取 `metadata["tables"][table]`。

```python
from os import environ
from research_data.tools import TOOL_DEFINITIONS, call_tool

data_root = environ["RESEARCH_DATA_ROOT"]

# TOOL_DEFINITIONS: name、description、parameters。
# 宿主按模型客户端要求注册定义，并将模型返回的工具名和 JSON 参数传入。
result = call_tool(
    "data_catalog",
    {"database": "dplace", "kind": "variables", "query": "richness",
     "society_collection_id": "dplace-dataset-ea"},
    root=data_root,
)
```

`root` 或 `path` 是宿主配置，不属于模型可填写的工具参数。`root` 指向资料安装根目录，`path` 可直接指定准备库。工具入参通过同一份 JSON Schema 在边界检查，使用 jsonschema 库；内部读取继续依靠已有接口。

三个工具函数也可直接调用，返回同样的成功结果。模型与 CLI 应调用 `call_tool`，以获得统一的预期错误回执。

## 完整数据交给代码

```python
result = call_tool(
    "data_read",
    {"database": "dplace", "form": "wide",
     "variable_ids": ["EA066", "BirdRichness"],
     "collection_ids": ["dplace-dataset-ea"],
     "mode": "export", "output_format": "jsonl",
     "output_path": "/path/to/consumer-work/ea-birds.jsonl"},
    root=data_root,
)
```

导出结果包含：

- `artifact.path`：JSONL 或 CSV 文件。
- `artifact.metadata_path`：同名文件加 `.metadata.json`，含完整列定义、来源、查询、摘要和序列化说明。
- `row_count`：全部匹配记录数量。
- `query`：精确选择条件，之后可改变 mode 或 columns 重新读取。

开放代码可直接消费导出文件：

```python
import json
from pathlib import Path

rows = [json.loads(line) for line in Path(result["artifact"]["path"]).read_text().splitlines()]
metadata = json.loads(Path(result["artifact"]["metadata_path"]).read_text())
```

导出仅写入消费者的目录，不回写源资料、准备库或资料安装目录；已存在文件不被覆盖。输出失败时清理本次临时文件及尚未完成的导出。

通过 `root`、`RESEARCH_DATA_ROOT` 或标准安装路径选择资料时，保护范围覆盖整套安装。单独传入非标准位置的库文件时，按库文件、原件元数据、上游目录和附件记录划定范围。关联库还保护建库时记录的来源及迁址后可定位的来源。单个附件仅保护文件本身，目录附件保护整个子树。数据文件和元数据文件都检查指定路径和解析符号链接后的路径。

例如，宿主项目可以同时包含 `source/`、`prepared/` 和 `consumer/`。传入 `path="prepared/data.sqlite"` 后，可将结果写到 `consumer/`，宿主自己的 `pyproject.toml` 不会将整个项目划为来源目录。

## 序列化

JSON 保留 null、布尔、列表和对象。Python Decimal 转为精确十进制文字，类型可由列 schema 得知。`value_number` 已是数值表示，原始文字精度仍在 `value_raw`。

CSV 规则写入 metadata：

- None 写为 `\N`。
- 原空字符串保留为空字符串。
- 原字符串以反斜杠开头时，在前面再加一个反斜杠；读取时对这样的字符串去掉一个前导反斜杠。
- 列表和对象写为 JSON，布尔写为 true/false。
- 普通数字列按列定义解析，Decimal 的原文字保留。

这样原文字 `\N`、空字符串和真正的 None 可以区分。JSONL 是默认导出格式。

## 错误与接续

成功返回 `ok=true`。已知输入和文件问题返回 `ok=false` 及 error.code/message：

| code | 接续方式 |
|---|---|
| invalid_request | 按说明修正对象、参数或表示方式 |
| duplicate_observations | conflicts 给出重复单元格；顶层 read_again 指向同范围长表，消费者明确选择或汇总 |
| output_exists | 选择新的消费者输出路径 |
| io_error | 修正输出目录权限或文件系统问题 |
| unavailable | 由宿主检查准备库路径 |

程序中的意外异常继续抛出，便于宿主定位。不会把失败替换为空表或默认结果。完整读取和导出完成后不再提供回到第一页的自动续读回执。

## CLI

以下示例使用默认来源 D-PLACE。

```bash
python -m research_data.cli schemas
python -m research_data.cli catalog --kind variables --query richness --society-collection-id dplace-dataset-ea
python -m research_data.cli describe EA066
python -m research_data.cli read --form coverage --variables EA066 BirdRichness --collections dplace-dataset-ea --mode full
python -m research_data.cli read --form wide --variables EA066 BirdRichness --collections dplace-dataset-ea --mode export --output-path /path/to/consumer-work/ea-birds.jsonl
```

Grambank 示例：

```bash
python -m research_data.cli --database grambank catalog --kind variables --query possession
python -m research_data.cli --database grambank catalog --kind languages
python -m research_data.cli --database grambank describe GB059
python -m research_data.cli --database grambank describe abad1241 --kind language
python -m research_data.cli --database grambank read --form coverage --variables GB059 GB052 --mode full
python -m research_data.cli --database grambank read --form long --variables GB059 --languages abad1241 --mode full
python -m research_data.cli --database grambank read --form wide --variables GB059 GB052 GB024 --mode export --output-path /path/to/consumer-work/grambank.jsonl
```

在独立环境安装本项目后，也可使用 `research-data` 命令。`--root`、`--path`、`--database` 可放在子命令前或后；root 与 path 二选一。每次调用 stdout 输出一个 JSON 对象，成功退出码 0，工具错误为 1，命令行语法错误为 2。

## 核对导出中的缺失

按[固定快照](../README.md)读取，EA066 与 BirdRichness 的宽表有 1,291 条 EA 社会，两项共同非空的有 1,049 条。GB059、GB052、GB024 的宽表有 2,467 个来源对象，三项共同非缺失的有 1,751 个。核对 GB059 时用 `--representation raw` 区分 356 个未知标记和 80 个没有观察的单元格。

## WALS 章节与来源对象

WALS 使用来源语言 ID（例如 `eng`），不以 Glottocode 替换观察身份。`languages` 目录、覆盖和宽表只以来源语言对象为总体，分类节点保留在 `table("languages")`。没有观察的语言仍进入宽表，缺失与未记录的区别从长表或覆盖读取；研究类别不由工具重新编码。

`data_catalog(database="wals", kind="chapters")` 发现章节，`kind="topics"` 发现来源学科主题。变量定义返回代码本、覆盖及章节读取入口；同章多个变量不重复装配全文。`data_describe(database="wals", kind="chapter", identifier="39")` 一次返回完整 Markdown 正文、同章变量和原文位置，不按分页截断。原文标题、列表、例句表、IPA、链接及图片位置保留，类别表标注由本快照 codes.csv 与 values.csv 展开并给出实际观察计数。原 HTML/Markdown 仍可从附件位置读取。

WALS 长表默认字段包括观察／语言／变量身份、原值、code_id、source_missing、code_label（来源 Name）、code_description 和 code_number（来源编号）。宽表 `auto` 使用 code；`label` 使用来源 Name，`raw` 保留原 Value。分类节点不可作为 language_ids 传入。WALS 不接受 D-PLACE 的 collection_ids、society_ids、dataset_id 或 society_collection_id。

```bash
research-data --database wals catalog --kind chapters --query gender
research-data --database wals describe 31 --kind chapter
research-data --database wals read --form coverage --variables 31A --mode full
research-data --database wals read --form wide --variables 39A 39B --representation label --mode export --output-path /path/to/consumer-work/wals-pronouns.jsonl
```

## AUTOTYP、Glottolog 与 EDGE

六源共用原有三个工具，没有增加模型服务。`database` 还接受 `autotyp`、`glottolog`、`edge`。这三源提供的是地理参考资料、分类节点或来源树，不是变量测量库，因此不支持 `long`、`wide` 或 `coverage`；此类请求明确返回能力错误，改用 `table` 或来源树形式。

| 来源 | 目录 kind | 定义 kind | 完整资料读取 |
|---|---|---|---|
| AUTOTYP | languages、areas | language（LID）、area（来源 Area 名称） | table：register 原字段、areas 原定义、languages 方便视图 |
| Glottolog | nodes、roots | node（Glottocode） | table；ancestry；subtree |
| EDGE | trees、taxa（也可 languages） | tree（来源树名）、language（Translate token） | table；tree |

三者也都支持 datasets、tables、attachments 目录，以及 source、table 定义。`source` 返回原来源 metadata_path 和已解析附件位置；回执给出实际数据库、来源快照 commit 或原来源 version。不存在 commit 时不构造替代值。

Glottolog 节点目录省略原 md.ini 的 source_text 和 sections，节点定义按需返回完整原文。`form="ancestry"` 配合 `node_id` 返回从来源根到父节点的祖先记录；`form="subtree"` 默认把所选节点的祖先上下文一起保留，`include_ancestors=false` 只返回所选子树。摘要区分返回图的 root_id、所选 selected_root_id 与原来源 source_root_id。节点行中的 parent_id 连接原分类，不推导时间或枝长。

EDGE 的 tree 定义只返回树名、原根和规模，不返回整棵拓扑。`form="tree"` 必须明确 tree_id；可传 `language_ids` 选择原 Translate token，而非 Glottocode。输出为完整所选节点行，含 parent_id、来源标签、注释、原枝长文字及精确十进制枝长。所选叶到原全局根的全部路径和一度祖先都保留，不重新定根、折叠或缩放。全部原 NEXUS 仍从附件读取，Python 也提供 `rawtree()`。

树形式同样支持 overview、preview、full、export。默认 overview 只返回规模、字段和根等简短信息，不把全部节点或原文装入反馈；full/export 才返回完整选择。Glottolog 树形式默认省略 source_text、sections，可通过 columns 明确读取。完整表的 raw、筛选、CSV/JSONL 导出沿用既有规则，消费者输出不得落入来源、准备库或资料安装目录。

```bash
research-data --database autotyp catalog --kind areas
research-data --database autotyp read --form table --table register --mode preview
research-data --database glottolog describe stan1293 --kind node
research-data --database glottolog read --form subtree --node-id berb1260 --mode export --output-path /path/to/consumer-work/glottolog-subtree.jsonl
research-data --database edge catalog --kind trees
research-data --database edge read --form tree --tree-id STATE_1 --languages 1 87 --mode full
```

## 对象分类与谱系参照接合

`database="language-references"` 选择关联资源；它表示基于六源生成的对应资料，不是新增原始数据库。普通六源读取保持原行为。

| 需求 | 调用 |
|---|---|
| 全局对应概览及可读内容 | `data_catalog(kind="datasets")` |
| 来源对象目录 | `data_catalog(kind="objects", source="grambank")` |
| 单个对象的分类与采用参照 | `data_describe(kind="object", identifier="grambank:aghu1254")` |
| 单个数值参照 | `data_describe(kind="reference", identifier="graft:aghu1254")` |
| 统一方法说明 | `data_describe(kind="method")` |
| 对象、参照及原叶对应明细 | `data_read(form="objects" / "references" / "edge_matches")` |
| 分类路径与补枝候选 | `data_read(form="lineage" / "related_tips", node_id="aghu1254")` |
| 可供建模的补充树 | `data_read(form="phylogeny", reference_ids=["graft:aghu1254"])` |

此表所有调用均指定 `database="language-references"`。对象按来源 `source`、带来源前缀的 `object_ids` 及社会集 `collection_ids` 选择，目录的社会集参数沿用 `society_collection_id`。Glottocode 使用 `node_id`，数值参照使用 `reference_ids`。身份类型不互换。默认只读符合统一资格的分析对象，排除项以 `include_excluded=true` 显式查询；D-PLACE 多值语言列表不展开社会。

单对象明细保留原对象字段，另列分类路径 `lineage`、原码直接命中的树叶 `edge_matches` 和采用的 `reference`。继承时核对 `inherited_from`，不能把所继承的参照当作该对象直接命中的树叶。

谱系采用概览说明直接叶、方言继承、平均补枝及无树组效应。`data_describe(kind="method")` 提供完整英文方法含义：缺叶方言共享所属语言的谱系效应，缺叶语言在候选 EDGE 共同祖先处新增平均路径长度的末端枝，单候选使用等长姐妹枝。原枝和新枝均为未归一化长度，单位方差归一化由模型执行。组效应没有真实枝长。

所有关联读取支持同一 `overview`／`preview`／`full`／`export` 流程。概览给行数、结构和明细读取入口，不附完整候选、树节点或所有参照。完整数据无隐式截断。图形与建模应读取完整选择或导出，不能把分页预览误作完整树。

`columns` 选择每行的顶层字段。例如 `form="references"` 可以只读 `["kind", "candidate_count"]`，不适用补枝的参照在第二列返回 `null`，并计入该列的 `null_cells`。`form="phylogeny"` 可选 `record_type` 和 `record`，嵌套的节点和参照记录保持原样。

`phylogeny` 的行以 `record_type` 区分 `node` 与 `reference`，具体字段在 `record` 内。节点保存 `node_id`、`parent_id`、原单位枝长，原树全局根路径不压缩；参照保存与叶的对应或无树组效应。父子关系足以恢复边，不再导出一份重复边表。`synthetic` 标记新增补枝。JSONL 保留嵌套对象；CSV 的 `record` 列为 JSON，Decimal 长度序列化为十进制文字。

```bash
python -m research_data.cli --database language-references catalog --kind datasets
python -m research_data.cli --database language-references catalog --kind objects --source grambank --query Aghu
python -m research_data.cli --database language-references describe --kind method
python -m research_data.cli --database language-references describe grambank:aghu1254 --kind object
python -m research_data.cli --database language-references read --form related_tips --node-id aghu1254 --mode full
python -m research_data.cli --database language-references read --form phylogeny --reference-ids graft:aghu1254 --mode export --output-path /path/to/consumer-work/aghu-tree.jsonl
```

导出目录由消费者提供，来源、准备库和资料安装目录保持只读。通过标准路径 `associations/<名称>/prepared/data.sqlite` 打开关联库时，导出保护覆盖当前安装目录及解析符号链接后的资料路径。迁移不改写建库时记录的来源。单独复制到其他目录的关联文件仍依据原有来源记录定位依赖。方法依据和完整规则见[对象对应与谱系补充](language-references.md)。Grammosaic 已接入关联工具，研究内的对象选择和数值准备由应用负责。

D-PLACE 的 55 条多码社会仍各占一个对象。读取混合参照时，组效应的枝长为空，变量是否缺失须回到观察表核对。

## 地理坐标与 Area 关联

使用 `database="geographic-areas"` 读取已准备的地理补充资料。它是关联资源，原 AUTOTYP Area 定义和参照点仍来自来源数据库。现有三个工具与 CLI 共用相同数据，不重新匹配。

| 入口 | 参数 | 内容 |
|---|---|---|
| 目录 | `data_catalog(kind="datasets")` | 资源规模、状态与可读取形式 |
| 对象目录 | `data_catalog(kind="objects")` | 可分页查询原对象，支持 `source`、`society_collection_id` 和文本 `query` |
| Area 目录 | `data_catalog(kind="areas")` | 原 Area 标签，完整 `Definition` 通过详情读取 |
| 方法与来源 | `data_describe(kind="method" / "source")` | 赋值规则或简短来源信息，无需 identifier |
| 单对象明细 | `data_describe(kind="object", identifier=...)` | 原坐标、原／补充 Area、选中参照点、距离与等距候选 |
| Area／参照点 | `data_describe(kind="area" / "reference", identifier=...)` | 按原 Area 标签或 `autotyp:<LID>` 读取 |
| 对象数据 | `data_read(form="objects")` | 按 `source`、`object_ids`、`collection_ids` 选择 |
| 参照点数据 | `data_read(form="reference_points")` | 全部或按 `reference_ids` 选择的原参照点 |
| Area 定义 | `data_read(form="areas")` | 全部原标签和定义 |

`data_read` 沿用 `overview`、`preview`、`full`、`export`。概览提供选中资料的数量、状态及列结构，不携带完整对象和参照点；明细和完整数据按需读取，`columns` 可指定所需字段。JSONL／CSV 导出及其 metadata 复用统一出口，写入消费者工作目录。

Area 资源保留全部原对象，包括缺坐标和没有 Glottocode 的记录。`include_excluded` 是谱系资源的参数，在此不适用。来源 Area、最近点赋值和未赋值状态分别表达；缺少 `reference_id` 也可能是直接采用原 Area，不等于没有 Area。坐标和地区覆盖不代替变量观察覆盖或研究共同样本。

```bash
python -m research_data.cli --database geographic-areas catalog --kind datasets
python -m research_data.cli --database geographic-areas catalog --kind objects --source dplace --society-collection-id dplace-dataset-sccs
python -m research_data.cli --database geographic-areas describe --kind method
python -m research_data.cli --database geographic-areas describe dplace:dplace-dataset-sccs:SCCS1 --kind object
python -m research_data.cli --database geographic-areas describe 'S Africa' --kind area
python -m research_data.cli --database geographic-areas read --form objects --source wals --mode overview
python -m research_data.cli --database geographic-areas read --form objects --source wals --mode export --output-path /path/to/consumer-work/wals-areas.jsonl
```

科学规则及真实覆盖见[地理补充说明](geographic-areas.md)。

## 语言—社会配对

使用 `database="language-society"`。该资源按原社会记录提供固定对应，变量 dataset 复用记录身份。已有 14 个 profile（Grambank／WALS × 七社会集），profile ID 例如 `grambank:dplace-dataset-ea`。不接受变量条件，变量观察另从来源读取。

| 工具 | 读取方式 |
|---|---|
| data_catalog | kind=datasets 获取资源说明；kind=profiles 获取组合，可用 source 与 society_collection_id 筛选；kind=objects 需 profile_id，side 可选 language／society |
| data_describe | kind=source／method；kind=profile 时 identifier 为 profile ID；kind=object／match 需 profile_id，identifier 分别为对象 ID／社会对象 ID |
| data_read | form=profiles 支持 source／collection_ids；form=objects 需 profile_id，可用 side／object_ids；form=matches／candidates 需 profile_id，可按 language_object_ids／society_object_ids 读取 |

matches 可用 state 筛选 matched、no_eligible_candidate、coordinate_unresolved、missing_glottocode 等状态。所有 form 支持 overview／preview／full／export、columns、分页与既有导出规则。空成员列表返回空记录，空列列表会报错。

对象包含原 source_id、collection_id、主码、坐标、xd_id、资格和补充语言列表。候选包含关系、距离、是否可采用、是否获选及理由；默认配对保留每个社会的决定，包括未配对象。单社会 match 详情返回决定、两端对象与该社会候选。计数分别表示社会决定数和不同获选语言数，不将多个社会当作独立语言。

```python
profiles = call_tool(
    "data_catalog", {"database": "language-society", "kind": "profiles"}, root=data_root
)
summary = call_tool(
    "data_read", {"database": "language-society", "form": "matches",
                  "profile_id": "grambank:dplace-dataset-ea"}, root=data_root
)
nama = call_tool(
    "data_describe", {"database": "language-society", "kind": "match",
                      "profile_id": "grambank:dplace-dataset-sccs",
                      "identifier": "dplace:dplace-dataset-sccs:SCCS1"}, root=data_root
)
```

命令行也可指定同一配对方案。

```bash
python -m research_data.cli --database language-society catalog --kind profiles
python -m research_data.cli --database language-society read --form matches --profile-id grambank:dplace-dataset-ea --mode overview
python -m research_data.cli --database language-society describe dplace:dplace-dataset-sccs:SCCS1 --kind match --profile-id grambank:dplace-dataset-sccs
```

方法说明包含规则、种子、等距容差及抽签身份规则。导出保护覆盖准备源目录和源发布资料。概览不携带完整对象或候选列表，完整记录可按需要直接交给代码。

## 实现入口

[工具入口](../research_data/tools.py)负责选择数据源和执行查询。[来源说明](../research_data/source_tools.py)组织可检索的对象与字段含义，[来源行读取](../research_data/source_rows.py)按查询选择原对象和列。[读取响应](../research_data/read_response.py)消费行流并生成统计、页面或导出文件，[分页约定](../research_data/tool_response.py)生成续读参数。Python、命令行和 Agent 使用同一套查询与导出行为。
