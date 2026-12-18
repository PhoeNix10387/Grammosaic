# research-literature：文献知识基础

为研究脚本、Agent和应用提供可发现、可阅读、可引用的文献资料。当前从Grammosaic独立，复用已整理的原件、分类、解析、分块及检索资产。读取不依赖Grammosaic账户、工作流、模型客户端或服务。

## 目录与职责

```text
research-literature/
  research_literature/
    catalog/        作品、文件、元数据与分类
    reading/        原单元、章节入口、邻近阅读与引文
    search/         目录入口、BM25、向量融合及可选重排
    preparation/    解析整理、分块与检索生产
    commands/       显式维护命令
  library/          现有原文件、目录和选中资产（不进入Git）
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

服务器馆藏的选择为`2026-11-13-wals-book-v1`：1,458项书目、1,496份文件记录、1,450项active文件选择、1,437份可读资料。包括1,436份PDF和整部WALS Online的152个章节／贡献单元。13份未处理文件保持原状。

库有725,124个源单元、98,948个可检索prose块与152,182个上下文块。WALS按一本参考书收录，HTML直接提取结构，和其他文献共用分块及检索。分类中的P1为当前馆藏的质量／阅读优先级，具体论断仍须核对原文。

当前正式文献与生产记录均由本项目维护，位置见[资产说明](docs/assets.md)。整理没有重新解析、编码、分类或改变所选资料。Grammosaic 通过 literature_root 直接读取本项目的 library。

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
    works = library.catalogue('D-PLACE')
    hits = library.lexical('kinship', limit=5)
    directory = library.contents('wals-online-2013-native', view='overview', limit=10)
    entry = directory['entries'][0]
    text = library.contents('wals-online-2013-native', offset=entry['offset'], limit=10)
```

语义检索接收匹配profile的query vector；本项目的`QwenEncoder`可显式编码或评分，`LiteratureKnowledgeBase.rerank`将评分与原命中绑定。模型加载是可选能力。默认检索只按相关性，分类、作品和等级均为显式范围。Grammosaic负责P1优先、查询组织、补充检索及研究采用，共享已加载的模型实例，变量发现保留自己的指令与向量资产。

默认目录选择`current.json`，按需打开全文或索引。章节入口、精准引文、缺组件反馈和校验复用见[读取](docs/reading.md)。

## 显式维护

```bash
python -m research_literature.commands.manage --help
python -m research_literature.commands.verify_knowledge_base --help
python -m research_literature.commands.import_wals --help
```

命令可使用`--root`／`--library`，默认本项目`library`，也可设置`RESEARCH_LITERATURE_LIBRARY`。模型缓存默认使用相邻`model-assets/`的`huggingface/hub`，可用`--cache`或`RESEARCH_LITERATURE_MODEL_CACHE`覆盖，不依赖Grammosaic目录。MinerU权重在该资源目录的`mineru/`，软件环境继续由本项目维护。新解析、分块和索引写新输出，生产与选择分开。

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
