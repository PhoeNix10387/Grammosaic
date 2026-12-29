# D-PLACE

提供 D-PLACE 的数据集、社会、变量定义、编码和原观察读取。Python、Agent 和命令行共用同一份准备库。

## 当前产物

- `prepared/data.sqlite`：只读分析资料库，保存全部原字段和原单元格。
- `prepared/manifest.json`：来源快照、原始 metadata 位置、生成信息和表规模。
- `original/snapshot-6c2008c187a2/` 保存原始发行归档、来源清单和解包后的 CLDF 文件。准备库清单通过相对路径指向 CLDF 元数据。

本项目使用 [D-PLACE 聚合库 v3.3.0](https://doi.org/10.5281/zenodo.18229037)，对应[提交 `6c2008c187a297d1955b41d8ae80d8e31d404f6c`](https://github.com/D-PLACE/dplace-cldf/tree/6c2008c187a297d1955b41d8ae80d8e31d404f6c)。各组成库的版本和 DOI 见[贡献清单](https://github.com/D-PLACE/dplace-cldf/blob/v3.3.0/etc/contributions.csv)，也可从 `describe(variable_id)["dataset"]` 读取引文及 DOI。许可见准备库清单的 `source.metadata`。

| 内容 | 数量 |
|---|---:|
| Dataset | 14 |
| 社会 | 2,599 |
| Languoid | 4,085 |
| 变量 | 3,341 |
| 编码 | 16,150 |
| 观察 | 677,862 |

树和媒体各 114 条，全部 contribution 共 128 条。树文件和书目仍从原发布附件取用。

## 婚后居住的分类

聚合库收录[民族志地图集 EA v3.3](https://doi.org/10.5281/zenodo.17984267) 和[标准跨文化样本 SCCS v3.3](https://doi.org/10.5281/zenodo.18223072)。婚后最初几年的居住方式（EA010、SCCS213）和通常的居住方式（EA012、SCCS215）各有 10 个实质类别和 1 个缺失码。EA011、SCCS214 是来源根据居住分类派生的迁居方向。

EA012 的 `changes` 字段仍叙述曾增设两类偏向型双边居住。当前编码表将这两类分别归入 9 和 10。仅据当前 EA012 无法把这两类重新分离。查询时以 `describe("EA012")["codes"]` 和实际观察为准。详见[分类依据与覆盖](../../docs/dplace.md#25-婚后居住的分类与覆盖)。

## Python 读取

在仓库根目录执行 `source grammosaic/scripts/dev/env.sh`，再进入 `research-data` 目录。独立环境需先安装 `research-data`，将 `RESEARCH_DATA_ROOT` 指向含 `databases/dplace/prepared/data.sqlite` 的公开资料根。软件包不携带公开快照，详见[新环境重建](../../README.md#新环境重建)。

Grammosaic 已声明该包为直接依赖，开发环境使用本仓库可编辑安装。工作台的[公开资料读取器](../../../grammosaic/grammosaic/data/sources/foundation.py)从 `GRAMMOSAIC_RESEARCH_DATA_ROOT` 读取 D-PLACE、其他五个来源及三类关联。联合验收时将两个环境变量设为同一完整安装，见[隔离环境](../../../grammosaic/docs/operations/commands.md#隔离开发环境)。

```python
from research_data.access import open_database

with open_database("dplace") as data:
    datasets = data.datasets()
    variables = data.variables(
        dataset_id="dplace-dataset-jenkins",
        society_collection_id="dplace-dataset-ea",
    )
    definition = data.describe("EA066")
    societies = list(data.societies(collection_ids=["dplace-dataset-ea"]))
    for observation in data.observations(
        variable_ids=["EA066", "BirdRichness"],
        collection_ids=["dplace-dataset-ea"],
    ):
        pass  # 在这里消费观察；迭代应在 with 块内完成
```

也可传 `root` 指定公开资料根，或传 `path` 直接指定 `data.sqlite`。读取连接使用 SQLite 只读模式。

| 方法 | 当前返回 |
|---|---|
| `datasets()` | dataset 完整定义与社会、变量数量 |
| `variables(query=None, dataset_id=None, society_collection_id=None)` | 匹配变量的完整定义；query 为名称、定义、主题、ID 的本地文本子串查询 |
| `describe(variable_id)` | `variable`、`codes`、`dataset`、实际有观察的 `society_collections` 和 `coverage` |
| `societies(collection_ids=None, society_ids=None, columns=None)` | 社会记录迭代器 |
| `observations(variable_ids=None, collection_ids=None, society_ids=None, columns=None)` | 全部匹配原观察的迭代器 |
| `table(name, columns=None, filters=None, raw=False)` | 其他表或按列、按字段读取；filters 为原标量文本的等值或列表匹配 |
| `schema(name)` | 原字段映射保存在 columns，新增派生字段单列于 derived_columns |
| `coverage(variable_ids=None, collection_ids=None)` | 按变量和社会集读取来源记录覆盖统计 |
| `wide(variable_ids, collection_ids=None, society_ids=None, representation="auto")` | 返回 rows、columns、issues、query、source |

空列表筛选表示不选任何记录，省略筛选表示全部。目录与数据读取均不隐式截断，读取多少行由调用者决定。

## 原值和字段表示

SQLite 每个来源字段保存原 CSV 单元格文字，补充字段同样保留；新增的数值和缺失字段另存为派生列。普通 Python 读取按来源声明返回：空值为 `None`、列表为 list、坐标等 decimal 为 Decimal、整数字段为 int、ColumnSpec 为 dict。媒体 URI 保持字符串。

观察 `value_raw` 的非空内容始终保持字符串，包括 Continuous 变量的数值文字。缺失观察的 Code_ID 仍保留，不因为有编码便判为非空。

普通观察读取增加 `value_number`、`number_error`、`source_missing`，并联接 `code_label`、`dataset_id`、`society_collection_id`。可通过 `columns` 按需增加 `code_description`、`code_order`，或只取计算必需列。原始值为空但编码为 Missing data 时，标签仍可读，`source_missing` 为 1。

需要精确核对原单元格时：

```python
with open_database("dplace") as data:
    row = next(data.table(
        "observations",
        filters={"observation_id": "ea-83932"},
        raw=True,
    ))
    assert row["value_raw"] == ""
    assert row["code_id"] == "EA066-NA"
    original_columns = data.schema("observations")["columns"]
```

`raw=True` 同时返回 `_source_row`，它是跳过表头后从 1 开始的 CSV 记录序号。一条记录可能包含换行符，因此不能用文本行号代替。引用时同时标明版本、原表和记录 ID。普通读取可显式选列取出该字段。societies 和 languoids 分开保存，仍保留各自在原 societies.csv 中的位置。

主要字段对应：

| 原字段 | 读取字段 |
|---|---|
| data.ID / Soc_ID / Var_ID / Value / Code_ID | observation_id / society_id / variable_id / value_raw / code_id |
| societies.Contribution_ID | society_collection_id |
| variables.Contribution_ID / type / ColumnSpec | dataset_id / source_type / column_spec |
| codes.ord | source_order |
| languoids.Contribution_ID | contribution_id |

全部映射可通过 `schema()` 查看。原 `year`、`sub_case`、`source_coded_data`、`admin_comment`、`xd_id`、各类说明及来源列表均可读取。同一社会同一变量的多条观察原样保留。

## 数值、覆盖和宽表

Continuous 变量依 ColumnSpec 的数字类型和已声明上下界解析；缺省数字类型使用 decimal。数值支持符号、小数和科学计数法，integer 需要整数文字。有限数保存为 SQLite REAL，原始精度仍在 `value_raw` 中，需精确小数时可据其构造 Decimal。类别和有序变量不按编码顺序自动转成数值。

来源缺失由 Value 字段的 null 声明决定。无法解析、非有限数、REAL 溢出或下溢、违反已声明数值边界，都保留原值并给出 `number_error`，不改成来源缺失。其他类别中的“不知道”等解释仍由消费者判断。

```python
with open_database("dplace") as data:
    coverage = data.coverage(
        variable_ids=["EA066", "BirdRichness"],
        collection_ids=["dplace-dataset-ea"],
    )
    result = data.wide(
        ["EA066", "BirdRichness"],
        collection_ids=["dplace-dataset-ea"],
    )
    rows = result["rows"]
    definitions = result["columns"]
    issues = result["issues"]
    original_observations = list(data.observations(**result["query"]))
```

`coverage` 区分社会总数、观察行数、被记录社会数、有非空值的社会数、只有空值的社会数、没有观察的社会数、重复观察社会数和数值解析错误行数。若同一社会既有空观察也有非空观察，它计入有非空值社会，同时仍计入重复观察社会。解析失败的非空原值仍计为来源非空，并单列数值错误数量。

预处理保存实际有观察的 3,413 个变量—社会集组合。显式查询一个没有观察的组合时，接口返回对应社会总数与全未记录的概览。统计描述来源记录，不决定研究可用样本。

宽表规则：

- 每行包含 `society_id`、`society_collection_id` 和所选变量列。默认保留所选社会全集；不指定社会集时包含全部 2,599 条社会，也可通过 `society_ids` 选择子集。不会自动合并不同社会身份。
- `auto` 对 Continuous 使用数值，对有完整编码的变量使用 code_id。若所选范围中出现非空但未编码的值，该变量整列使用原值，实际表示写入 columns。
- 可指定 `representation="label"`、`"raw"`、`"code"`、`"number"`，或按变量传字典。无法成立的表示会明确说明，例如对类别变量要求 number、或对存在未编码值的列要求 code。
- 缺失保留为空，不自动只留完整样本。数值解析失败时该数值格为空，issues 同时包含原值、观察身份和原因。
- 一格多观察时抛出 `DuplicateObservationError`。其 conflicts 列出社会、变量及全部原观察 ID，query 可直接交给 observations 继续读取。不会自动取第一条、均值或优先非空值。消费者可在开放代码中明确选择或汇总。
- columns 提供定义、编码和实际表示；query 和 source 指向同一查询及来源快照。缺失明细可从对应长表读回。

## 重新生成

```python
import os
from pathlib import Path
from research_data.preprocessing.dplace import prepare

prepare(
    Path(os.environ["RESEARCH_DATA_ROOT"])
    / "databases/dplace/original/snapshot-6c2008c187a2/upstream/cldf",
    Path("/path/to/new-prepared-directory"),
)
```

输出目录须不存在、为空或仅有空 `.gitkeep`。生成时检查 ID 和必要关联，并在成功后发布完整数据库；不会覆盖已有准备库。来源数据异常的处理限于结构错误，不做样本筛除、数值重编码或社会合并。

## 验证

七张 CSV 共 704,393 条记录。真实快照测试逐项核对原单元格及来源顺序，检查 EA 和 SCCS 的婚后居住编码、EA 的派生迁居方向、缺失编码和原观察定位。另验证列表、精度、URI、只读访问和失败时不发布产物。

95 个 Continuous 变量的 56,224 个值成功解析，无数值解析错误。全部观察中有 189,477 条来源缺失。EA 上 EA066 和 BirdRichness 的非空社会数分别为 1,109 和 1,226，宽表保留全部 1,291 个 EA 社会。共同非空社会为 1,049 个，其集合与直接读取 CSV 得到的集合一致。CCMC1 有 1,007 条观察，其中 176 个社会存在重复观察，宽表会明确列出这些冲突。

当前读取格式为 `dplace-prepared-v2`。Agent 数据工具和 CLI 共用同一读取入口，见[接口说明](../../docs/agent-interface.md)。

完整设计见[设计书](../../docs/dplace.md)。
