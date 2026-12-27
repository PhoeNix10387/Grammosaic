# research-literature：文献知识基础

文献库为研究脚本、助手与工作台提供书目、可核对的原文和检索入口。PDF 与原生 HTML 共用同一份版本清单。一本书可以有多位章节作者，同一章可以定义多项测量。文献库记录出版来源与测量之间有依据的联系，研究如何解释和使用这些信息由消费者决定。

## 目录与职责

```text
research-literature/
  research_literature/
    catalog/        作品、文件、元数据与分类
    reading/        原单元、章节入口、邻近阅读与引文
    search/         目录入口、BM25、向量融合及可选重排
    preparation/    解析整理、分块与检索生产
    commands/       显式维护命令
  library/          原件、阅读资产、逐篇向量和整库版本（不进入 Git）
  .venvs/mineru/    本机独立解析环境（不进入Git）
  docs/             分类、读取及维护说明
  tests/            独立回归及隔离fixture
  runtime/
    production/     文献生产计划、日志及候选输出（不进入Git）
    evaluations/    解析、检索与读取验证（不进入Git）
    maintenance/    资源整理与核验记录（不进入Git）
```

库提供作品、文件、原文与位置。某项研究的文献收藏、阅读记录、解释和报告继续由消费者保存。库不加载研究状态，不接受Agent自动回写分类或来源文字。

## 已安装馆藏示例

已核验的完整馆藏含 1,458 项书目、1,496 份原件和 1,437 份可读资料。1,450 项有效文件选择中有 13 份尚无可读表示。1,436 份 PDF 和一部原生 HTML 参考书共提供 725,124 个原文单元、98,948 个检索正文块及 152,182 个上下文块。具体安装量以本机版本的审计结果为准。

WALS Online 的 152 个章节中，144 章与 192 个测量有明确关系，15 章对应多个测量。数据库快照提供原始材料和测量归属。文献库保存编排后的整书、各章作者及原文锚点，运行时无需连接数据库项目。参见[资料归属](docs/assets.md)和[导入步骤](docs/production.md#原生html书籍与增量入库)。

## 安装与读取

Python 3.12及以上。普通目录／全文／关键词读取只需安装核心依赖：

```bash
python -m pip install -e /path/to/research-literature
```

`.[documents]` 提供 PDF、网页和结构化资料的读取依赖。`.[preparation]` 在此基础上加入联网整理所需的客户端，`.[parsing]` 提供解析任务的资源监测。`.[test]` 包含文档读取、资源监测和测试工具，在空馆藏中也可运行。向量计算另需 `.[encoding]` 和本地模型权重。MinerU 解析环境独立安装。

可编辑安装时，命令默认定位项目内`library`及相邻`model-assets`。若安装wheel或将软件放在其他目录，应明确设置`RESEARCH_LITERATURE_LIBRARY`、`RESEARCH_LITERATURE_MODEL_CACHE`，或传入相应路径参数。读取库本身也接受显式根目录；Grammosaic发布配置已保存这些绝对路径。

构建wheel使用`uv build --wheel`，由构建隔离安装已声明的setuptools；有本机缓存时可加`--offline`。不要求主应用环境预装构建后端。wheel包含解析策略JSON，文献原件、软件环境和模型权重保持外置。

```python
from pathlib import Path
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

with LiteratureKnowledgeBase(Path('/path/to/research-literature/library')) as library:
    works = library.catalogue("D-PLACE")
    hits = library.lexical("kinship", limit=5, group_by="work")
    link = library.measurement_source("wals", "81A")
    if link:
        original = library.read(link["document_id"], link["unit_id"], kind="units")
        print(original["source"]["chapter"]["citation"])
        print(original["content"]["text"])
```

已知数据库版本时用 `version=` 限定版本。没有明确关系时返回 `None`。代码含义和观测数值由数据库提供，测量与章节的关联仅用于定位。`contents` 浏览章节，`read` 回读段落、表格及例句，`quote` 校核逐字引文。模型可用时可调用 `hybrid` 检索，按需注入查询向量或无参编码函数，`rerank` 另行执行。精确地址和词法查询无需启动向量模型。

`library/current.json` 是唯一的正式选择入口。阅读器按操作打开相应组件，校验范围、聚合方式及缺组件行为见[读取与引用](docs/reading.md)。

## 显式维护

```bash
python -m research_literature.commands.manage --help
python -m research_literature.commands.verify_knowledge_base --help
python -m research_literature.commands.import_wals --help
```

`manage` 依次接收操作名、馆藏目录和输出文件。`verify_knowledge_base` 和 `query_search_index` 用 `--root` 指定馆藏，省略时读取 `RESEARCH_LITERATURE_LIBRARY`，未配置时使用本项目的 `library`。导入 WALS 需要显式指定 CLDF、出版关系和新目录，见[维护命令](docs/commands.md)。模型缓存默认使用相邻的 `model-assets/huggingface/hub`，可用 `--cache` 或 `RESEARCH_LITERATURE_MODEL_CACHE` 覆盖。MinerU 权重在 `model-assets/mineru/`，软件环境由本项目维护。解析、分块和索引均写入新目录。

付费后处理需显式设置`RESEARCH_LITERATURE_MODEL`、`RESEARCH_LITERATURE_API_KEY`，可另设`RESEARCH_LITERATURE_BASE_URL`。其客户端使用Responses strict schema及关闭思考配置；不读取Grammosaic密钥或模型选择。只读命令、`--help`和回归测试不调用模型。

- [维护命令](docs/commands.md)
- [资产位置](docs/assets.md)
- [资产生产](docs/production.md)
- [书目元数据](docs/metadata.md)
- [分类标准](docs/classification-standard.md)与[分类背景](docs/classification-context.md)
- [维护与恢复](docs/maintenance.md)

## 读取与验证

从本目录运行 `python -m pytest` 使用隔离测试资料。PDF 标题目录取自已解析的文本，可能含误识别的标题；有无段落和可以引用的内容应以实际读件为准。查询返回的候选与研究中的文献采用分别保存。

## 空库部署

新安装可运行 `python -m research_literature.commands.empty_library /path/to/new-library`。只发布空目录所需的数据库结构与版本指针。目录、关键词与向量查询均返回零条结果；现有库不可覆盖。
