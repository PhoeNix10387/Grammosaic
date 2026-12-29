# 科研数据基础

为消费者提供预处理好的分析数据、来源定义和必要的结构信息，并提供面向 Agent 的数据工具接口。

六个来源的 Python 只读接口、Agent 工具和 CLI 共用预处理后的资料。[公开来源清单](research_data/preprocessing/public_sources.json)记录各版本、提交与归档校验值。下表对应同一组已核对的资料。

| 来源 | 提供内容 | 真实资料规模 |
|---|---|---|
| [D-PLACE](docs/dplace.md) | dataset、社会、变量、观察、数值解析、覆盖和宽表 | 七张原表 704,393 行 |
| [Grambank](docs/grambank.md) | 原对象、定义、编码、观察、覆盖和宽表 | 2,467 个对象、195 个变量、441,663 条观察 |
| [WALS](docs/wals.md) | 原表、完整可读章节、编码、覆盖和宽表 | 2,662 个语言对象、192 个变量、152 章 |
| [AUTOTYP](docs/autotyp.md) | Register、原 Area 定义与原地理参照点 | 3,054 个 LID、24 个 Area 定义 |
| [Glottolog](docs/glottolog.md) | 完整节点属性、分类边、祖先和子树 | 27,275 个节点、26,847 条边 |
| [EDGE](docs/edge.md) | 两棵来源汇总树、叶标签、注释、精确枝长和根路径 | 每棵 6,636 叶、13,271 节点 |

[语言—社会配对](docs/language-society.md)提供 Grambank、WALS 与七个社会集的 14 组对应。[地理 Area](docs/geographic-areas.md)保留来源坐标及最近参照点的赋值依据。[谱系参照](docs/language-references.md)分别提供 Glottolog 分类和 EDGE 建模参照，支持回读候选及补充树。如何将三种资料用于同一组观察，见[消费指南](docs/consumption.md)。

## 安装与读取

Python 3.12 及以上可用 `python -m pip install /path/to/research-data` 安装。软件包包含读取器和预处理程序，公开资料单独安装。已有完整资料时，在任意工作目录运行以下命令。没有资料时先按[新环境重建](#新环境重建)准备。

```bash
export RESEARCH_DATA_ROOT=/path/to/public-data
research-data --database wals read --form coverage --variables 81A --mode full
```

数据根下的 `databases/<来源>/original/` 保存原始快照，`prepared/` 保存读取库。关联库位于 `associations/<关联>/prepared/`。Python 的 `open_database("wals")` 和关联读取器默认使用上述环境变量。可用 `root=` 或命令行的 `--root` 指定另一份安装。与 Grammosaic 联合使用时，将工作台的 `GRAMMOSAIC_RESEARCH_DATA_ROOT` 指向同一安装。

## 目录

| 位置 | 职责 |
|---|---|
| `databases/` | 各数据库的使用说明，原件和生成物见数据根下的同名目录 |
| `associations/` | 对象谱系参照、语言—社会对应与地理 Area 补充资料 |
| `research_data/preprocessing/` | 各数据库的预处理程序 |
| `research_data/linking/` | 跨来源关联与补充程序 |
| `research_data/source_catalog.py` | `source_directory()` 列出每个公开来源是否可读原表、检索测量及定位原语言或社会对象 |
| `research_data/access.py` | Python 数据读取入口 |
| `research_data/discovery.py` | 测量、编码、正文分节及关联的只读投影 |
| `research_data/snapshot.py` | `prepared_digest(path)` 计算已完成预处理的只读库内容摘要，供工作台核对迁址与重建后的资料 |
| `research_data/tools.py` | Agent 工具定义与调用入口 |
| `research_data/cli.py` | 命令行入口 |
| `docs/design.md` | 来源、关联与研究采用的边界 |
| `tests/` | 来源保留与读取行为检查，包括可选真实快照核对 |

数据库入口：[D-PLACE](databases/dplace/README.md)、[Grambank](databases/grambank/README.md)、[WALS](databases/wals/README.md)、[AUTOTYP](databases/autotyp/README.md)、[Glottolog](databases/glottolog/README.md)、[EDGE](databases/edge/README.md)。

关系入口：[对象谱系参照](associations/language-references/README.md)、[语言—社会](associations/language-society/README.md)、[地理 Area](associations/geographic-areas/README.md)。

工作台按[预处理清单](docs/design.md#预处理清单与核对)逐一核对六个公开数据库与三类关联。打开时先核对库内来源身份。计算科学摘要时，实体表和公开 SQL 视图的字段、行定位、按行读取的值都参与核对，包括缺失、重复和二进制资料。安装路径、固定归档的下载时点和 SQLite 索引布局不改变内容身份。重新安装后需同时核对来源与关联，单独恢复某张表不能证明研究输入一致。

## 开发验证

在仓库根目录执行 `source grammosaic/scripts/dev/env.sh` 后，切换到本目录运行以下命令。

```bash
python -m pytest tests
RESEARCH_DATA_ROOT=/path/to/public-data python -m pytest -ra tests
```

第一条执行自包含测试及可用本地准备库的核对。第二条指定含 `databases/` 和 `associations/` 的公开数据安装目录。测试从同一目录读取准备库，按 `public_sources.json` 锁定的版本定位原件，重新生成的测试库写到临时目录。只核对单个来源时可用 `RESEARCH_DATA_WALS_SOURCE` 等变量显式指定原始资料目录。未安装的快照可能跳过，完整验收需核对 `-ra` 列出的原因。测试依赖为 `.[test]`。

Agent 工具注册、完整导出和命令行使用见[接口说明](docs/agent-interface.md)。

## 变量发现资料

[适用于变量发现的结构化资料](docs/measurement-discovery.md)提供 D-PLACE、Grambank、WALS 的 3,728 项测量、17,691 条编码及 8,941 个正文分节。`prepared/discovery.sqlite` 仅保存位置、分节与关联，定义、编码和正文直接复用原库。三个 Agent 工具及 CLI 支持简短目录、按需正文和完整导出。

编码、分片、向量与排序由消费者维护。Grammosaic 的选择见[变量检索设计](../grammosaic/docs/implementation/variable-retrieval.md)。数据包的取数与关联规则见[设计](docs/design.md)。

## 新环境重建

安装本包后运行 `python -m research_data.preprocessing.prepare_public_data /path/to/new-data`。目标目录必须尚不存在。输入版本、下载地址和 SHA-256 见[公开来源清单](research_data/preprocessing/public_sources.json)。程序依次下载并校验归档，生成六个准备库、三个发现索引及三类跨库关联。生成后将 `RESEARCH_DATA_ROOT` 指向新安装。

已有完整的固定来源安装时，可在新目录[独立重建地理关联](docs/geographic-areas.md#独立重建地理关联)。核对通过后再为数据包和工作台选择同一数据根。
