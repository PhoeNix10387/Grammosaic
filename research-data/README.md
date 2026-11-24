# 科研数据基础

为消费者提供预处理好的分析数据、来源定义和必要的结构信息，并提供面向 Agent 的数据工具接口。

六个来源已提供预处理与 Python 只读访问，Agent 工具和 CLI 复用同一读取。当前能力如下：

| 来源 | 提供内容 | 真实资料规模 |
|---|---|---|
| [D-PLACE](docs/dplace.md) | dataset、社会、变量、观察、数值解析、覆盖和宽表 | 七张原表 704,401 行 |
| [Grambank](docs/grambank.md) | 原对象、定义、编码、观察、覆盖和宽表 | 2,467 个对象、195 个变量、441,663 条观察 |
| [WALS](docs/wals.md) | 原表、完整可读章节、编码、覆盖和宽表 | 2,662 个语言对象、192 个变量、152 章 |
| [AUTOTYP](docs/autotyp.md) | Register、原 Area 定义与原地理参照点 | 3,054 个 LID、24 个 Area 定义 |
| [Glottolog](docs/glottolog.md) | 完整节点属性、分类边、祖先和子树 | 27,254 个节点、26,827 条边 |
| [EDGE](docs/edge.md) | 两棵来源汇总树、叶标签、注释、精确枝长和根路径 | 每棵 6,636 叶、13,271 节点 |

原发布快照已归入各来源的 `original/`，预处理库在 `prepared/`。新项目自己的附件和章节引用直接指向本项目。Grammosaic 已安装新包并直接读取本项目。旧研究仅作为开发材料，不要求为旧结果扩展兼容。

[语言—社会配对](docs/language-society.md)已完成独立核心、真实资产及 Python／Agent／CLI 读取，提供 Grambank／WALS × 七个社会集共 14 组。旧十组的 3,700 条逐社会决定保持一致，新增 Binford／CCMC；dataset 的观察复用原社会配对。Grammosaic 已接入这些关联读取。[地理 Area 补充](docs/geographic-areas.md)已接通独立预处理、Python 读取及 Agent／CLI，保留来源坐标、原 Area 与最近点赋值；使用 `database="geographic-areas"` 获取概览、对象与按需匹配明细。来源对象与 Glottolog／EDGE 的[对应设计](docs/language-references.md)已完成真实资料梳理和统一规则确认，已生成关联索引并提供默认谱系参照与 Python 读取。默认保留 10,758 条分析对象，包含 412 个不同缺叶码的平均路径补枝；对应的 Agent 工具／CLI 已接通，使用 `database="language-references"` 读取概览、方法、参照、候选与完整补充树。AUTOTYP 目前只提供 Register／Area，未加入其主题测量。来源代码、分类、覆盖与参照点都作为数据开放，具体研究的解释、选择和重编码由消费者处理。

真实资料的完整消费链已核查：变量发现、定义和观察读取、固定配对、Area／谱系附加与分析表导出均可组合使用。GB059 × EA066、补入 BirdRichness、WALS 81A × SCCS72 的对象和值已核对。具体连接方式与实测结果见[消费指南](docs/consumption.md)。

## 目录

| 位置 | 职责 |
|---|---|
| `databases/` | 各数据库的使用说明、原始资料与预处理产物 |
| `associations/` | 对象谱系参照、语言—社会对应与地理 Area 补充资料 |
| `research_data/preprocessing/` | 各数据库的预处理程序 |
| `research_data/linking/` | 跨来源关联与补充程序 |
| `research_data/access.py` | Python 数据读取入口 |
| `research_data/discovery.py` | 测量、编码、正文分节及关联的只读投影 |
| `research_data/tools.py` | Agent 工具定义与调用入口 |
| `research_data/cli.py` | 命令行入口 |
| `docs/design.md` | 职责、数据组织与实施顺序 |
| `tests/` | 来源保留与读取行为检查，包括可选真实快照核对 |

数据库入口：[D-PLACE](databases/dplace/README.md)、[Grambank](databases/grambank/README.md)、[WALS](databases/wals/README.md)、[AUTOTYP](databases/autotyp/README.md)、[Glottolog](databases/glottolog/README.md)、[EDGE](databases/edge/README.md)。

关系入口：[对象谱系参照](associations/language-references/README.md)、[语言—社会](associations/language-society/README.md)、[地理 Area](associations/geographic-areas/README.md)。

项目目录与发行名为 `research-data`，Python 导入名为 `research_data`。Grammosaic 当前开发环境已安装 0.2.0，来源生产仍由本项目维护。

## 与旧目录的关系

本项目持有六源原件、当前预处理和三类关联资料。旧包已卸载并删除。旧研究的数据依赖归入 Grammosaic 的 runtime/data/retained-foundation，旧项目路径别名已移除，保留资料直接从上述目录读取；原始资料链接到本项目原件。当前设计和接口以本项目文档为准。

## 开发验证

在 Grammosaic 目录 source `scripts/dev/env.sh` 后，切换到本目录运行：

```bash
python -m pytest tests
RESEARCH_DATA_DPLACE_SOURCE=databases/dplace/original/snapshot-d82fbb6e955d/upstream/cldf RESEARCH_DATA_GRAMBANK_SOURCE=databases/grambank/original/snapshot-37f73da55cf8/upstream/cldf RESEARCH_DATA_WALS_SOURCE=databases/wals/original/snapshot-f97440d6edba/upstream/cldf python -m pytest tests
```

第一条执行自包含测试及可用本地准备库的发现资料核对；第二条增加完整真实快照核对。测试准备库均位于临时目录。新包的可选测试依赖为 `.[test]`，当前工作环境已具备。

Agent 工具注册、完整导出和命令行使用见[接口说明](docs/agent-interface.md)。

完整真实验证可另外指定 `RESEARCH_DATA_GLOTTOLOG_SOURCE` 为其 upstream 目录；其测试会逐一核对全部 INI 原文及祖先关系。AUTOTYP／EDGE 测试在本地固定来源存在时同时核对真实资料。

## 变量发现资料

[适用于变量发现的结构化资料](docs/measurement-discovery.md)已接通 D-PLACE、Grambank、WALS 的3,728项测量、17,699条编码及8,941个正文分节。新 `prepared/discovery.sqlite` 仅保存位置、分节与关联，定义、编码和正文直接复用原库。原有三个 Agent 工具及 CLI 支持简短目录、按需正文和完整导出。

编码模型、token分片、向量和排序由消费者维护。Grammosaic 已接入当前结构化资料，采用基础测量说明检索，完整来源保留供按需核查；检索资产 `basic-definition-20261113` 已准备，运行与发布状态见 [Grammosaic 状态](../grammosaic/docs/status.md)。当前数据基础进入维护阶段，原数据、关联和发现资料的职责边界见[设计](docs/design.md)。

## 新环境重建

安装本包后运行 `python -m research_data.preprocessing.prepare_public_data /path/to/new-data`。输入版本、下载地址和 SHA-256 在同目录的 public_sources.json 中。程序依次下载并校验归档，生成六个准备库、三个发现索引及三类跨库关联。选择新的目标目录，生成后由消费者配置数据根。
