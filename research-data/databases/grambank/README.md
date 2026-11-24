# Grambank

三步已实现：原始表预处理、Python 只读访问、来源缺失与覆盖统计、编码标签联接、便捷宽表，以及 Agent／CLI 接合。

## 已准备资料

当前准备库位于 `prepared/data.sqlite`，来源为固定快照 `37f73da55cf8b426c82383f46a972bc59ce6cf76`。原资料已归入本目录的 `original/`，manifest 从 prepared 记录相对路径。没有改变 Grammosaic 当前读取。

| 表 | 行数 |
|---|---:|
| languages | 2,467 |
| variables | 195 |
| codes | 398 |
| observations | 441,663 |
| contributors | 139 |
| families | 215 |
| analysis_groups | 207 |
| coding_groups | 195 |
| variable_coverage（派生） | 195 |

保留语言、方言及 family 层记录的原身份。原 ID、原值、代码、Markdown 定义、注释、来源、编码人、坐标、分类路径和两份分组资料均可读取。分析分组中的 12 个额外二值化名字只属于该分组资料，不会自动成为新变量。

## Python 使用

在本项目目录运行，或在独立环境安装本包后指定 `root`。当前不要将新包安装覆盖 Grammosaic 的旧依赖。

```python
from research_data.access import open_database

with open_database("grambank", root="/path/to/prepared-data") as data:
    candidates = data.variables(query="possession")
    definition = data.describe("GB059")
    objects = list(data.languages(columns=["language_id", "name", "level"]))
    values = list(data.observations(
        variable_ids=["GB059"],
        columns=["observation_id", "language_id", "value_raw", "code_id"],
    ))
    unknown_rows = list(data.table("observations", filters={"value_raw": None}))
    original = next(data.table(
        "observations", filters={"observation_id": "GB020-abad1241"}, raw=True,
    ))
```

`variables` 返回简短目录，可按 ID、问题、完整定义及来源分组文字查询。`describe` 返回完整定义、编码和分组资料。`languages` 支持 `language_ids`、`levels`、`columns`；`observations` 支持 `variable_ids`、`language_ids`、`columns`。不给对象筛选时保留原范围，空 ID 列表返回空结果。

`table` 提供所有表、指定列和等值／列表筛选；`schema` 提供原字段映射与声明。连接只读，可以直接使用 `data.connection` 执行自定义 SQL。迭代读取须在连接关闭前完成。

## 值与原记录

普通读取遵循来源 schema：`?` 读为 `None`，`0`、`1`、`2`、`3` 保持字符串类别，坐标读为 Decimal，来源和编码人等列表按原分隔符解析。`raw=True` 返回精确 CSV 单元格和 `_source_row`，包括 `?`、空字符串与原分隔符。

GB059 实际有 2,387 条观察：1,070 个 0、961 个 1、356 个 ?，另有 80 个来源对象没有观察行。coverage 已分别提供来源缺失、未记录和非缺失对象数。

长表默认追加 `source_missing`、`code_value`（原代码 Name，如 `0`）和 `code_label`（原代码 Description，如 `absent`）。可按 columns 精确选择；完整代码本仍可通过 describe 或 codes 表读取。没有自动完整案例过滤、方言折叠、类别拆分或研究准入标签。

来源附件在 `data.metadata["source"]["attachments"]`，路径相对准备库目录。包括本地 Wiki、BibTeX、许可及原说明，按需读取。CLDF 为默认定义，Wiki 不覆盖它。

## 覆盖统计与宽表

```python
with open_database("grambank", root="/path/to/prepared-data") as data:
    coverage = data.coverage(variable_ids=["GB059", "GB052"])
    dialect_ids = [r["language_id"] for r in data.languages(levels=["dialect"])]
    scoped = data.coverage(["GB059"], language_ids=dialect_ids)
    coded = data.wide(["GB059", "GB024"])
    labels = data.wide(["GB059", "GB024"], representation="label")
    original = data.wide(["GB059", "GB024"], representation="raw")
```

coverage 的对象单位是来源 languages 表的记录，包括语言、方言和 family 层对象。`object_count` 是所选总体，`recorded_object_count` 是有观察对象数，`nonmissing_object_count` 是至少一条非缺失观察的对象数，`missing_only_object_count` 是只有来源缺失观察的对象数，`unrecorded_object_count` 是没有观察的对象数。后三项之和等于总体。`observation_count` 和 `source_missing_observation_count` 以观察行计数，`repeated_object_count` 统计一对象同变量有多观察的组合。

默认全范围读取预生成统计，指定 language_ids 时按该范围计算。空对象列表返回零总体统计；未知 ID 明确报错，避免拼错 ID 被当作无观察。统计表达来源记录，不决定研究纳入。

宽表返回 rows、columns、issues、query、source。每行只有 language_id 和选定变量，名称、坐标、层级等可用 languages 联接。每列携带原定义、代码本和实际表示。默认保留所选对象全集，不删除缺失。

- `code`：Code_ID，如 `GB024-3`；来源缺失与未记录均为 null。
- `label`：原代码 Description，如 `both.`，不是代码数字；缺失同上。
- `raw`：保留原 Value，包括 `?` 和来源空字符串；没有观察行仍为 null。
- 可传每变量的表示字典，未指定者使用 code。

`query` 可直接交回 observations 读取同一范围的长表。重复单元格返回 DuplicateObservationError，其 conflicts 包含原观察 ID、query 可取回长表；不任意选择或汇总。非缺失值若没有代码，code／label 单元格为空并在 issues 中给出原观察及回读建议，raw 仍能完整读取。

来源缺失标记按 schema 的实际 null 声明生成，不依赖硬编码符号。`table(raw=True)` 默认仍只给原字段，需显式选择 source_missing 才返回该派生字段。

## Agent 与命令行

三个现有工具均支持 `database="grambank"`：data_catalog 查目录、data_describe 读完整定义、data_read 读表或导出。语言对象范围使用 language_ids，社会与社会集筛选属于 D-PLACE。

```bash
python -m research_data.cli --database grambank catalog --kind variables --query possession
python -m research_data.cli --database grambank describe GB059
python -m research_data.cli --database grambank read --form coverage --variables GB059 --mode full
python -m research_data.cli --database grambank read --form wide --variables GB059 GB024 --mode export --output-path /path/to/consumer-work/gb.jsonl
```

默认返回概览和可直接接续的查询，mode=preview 为明确分页，full/export 保留全部选中数据。CLI 的宽表 auto 等同于 code；原值表示使用 --representation raw。导出含完整列定义、来源和编码说明。附件目录可提供 Wiki、BibTeX 等本地资料位置。

宿主配置、序列化与错误接续详见[接口说明](../../docs/agent-interface.md)。当前 Grammosaic 仍使用旧依赖，本包在独立环境使用。

## 生成准备库

```python
from pathlib import Path
from research_data.preprocessing.grambank import prepare

prepare(Path("/path/to/upstream/cldf"), Path("/path/to/new-prepared"))
```

source 也可直接指定 CLDF metadata 文件。目标须不存在、为空，或仅有空 `.gitkeep`；已有准备库不能被覆盖。全部原字段保存为 TEXT，读取时按保存的 schema 解码。来源分组文件存在时一并导入，源码仍在原目录。

详细边界与后续计划见[设计书](../../docs/grambank.md)。
