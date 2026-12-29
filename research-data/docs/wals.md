# WALS 原始结构、预处理产物与读取接口

## 1. 目标与依据

WALS 读取库提供变量、编码、语言对象、原观察和章节正文。研究中的类别解释、重编码、样本选择与跨库对应由消费者决定。Python、Agent 与 CLI 共用同一份只读资料。

采用 2026 年 9 月 28 日发布的 [WALS CLDF v2020.6](https://github.com/cldf-datasets/wals/releases/tag/v2020.6)，对应[提交 `81298aa26d01`](https://github.com/cldf-datasets/wals/tree/81298aa26d01fdc11b769bcc7fa87ad9e43d7ccd)。以下数量来自该版本。原件位于数据根下的 `databases/wals/original/snapshot-81298aa26d01/upstream/`。

- [项目说明](https://github.com/cldf-datasets/wals/blob/v2020.6/README.md)、[版本说明](https://github.com/cldf-datasets/wals/blob/v2020.6/CHANGES.md)和[勘误](https://github.com/cldf-datasets/wals/blob/v2020.6/ERRATA.md)。
- [CLDF 元数据](https://github.com/cldf-datasets/wals/blob/v2020.6/cldf/StructureDataset-metadata.json)、[表说明](https://github.com/cldf-datasets/wals/blob/v2020.6/cldf/README.md)和[来源构建程序](https://github.com/cldf-datasets/wals/blob/v2020.6/cldfbench_wals.py)。
- [第 5 章](https://github.com/cldf-datasets/wals/blob/v2020.6/cldf/docs/chapter_5.html)、[第 31 章](https://github.com/cldf-datasets/wals/blob/v2020.6/cldf/docs/chapter_31.html)和[谱系语言表说明](https://github.com/cldf-datasets/wals/blob/v2020.6/cldf/docs/genealogy.md)。

`prov:wasDerivedFrom` 中的 WALS v2020.5 和 Glottolog v5.3 说明上游构建时使用的资料。WALS 的 Glottocode 按发布原表保留。需要核对其他分类版本时，通过[谱系参照](language-references.md)查询，避免把跨库匹配结果写回 WALS 原观察。

## 2. 已核实的结构

### 2.1 十二张原表

| 文件 | 行数 | 内容 |
|---|---:|---|
| parameters.csv | 192 | 变量问题及 Chapter_ID |
| codes.csv | 1,143 | 变量内类别、简短名称、解释、Number 和来源图标 |
| values.csv | 76,475 | 对象×变量的观察、原值、Code_ID、注释、来源、例句引用 |
| languages.csv | 3,573 | WALS 语言对象及分类节点，含 Parent_ID |
| chapters.csv | 152 | 章节、作者、引用、主题及相关资料 |
| media.csv | 155 | 152 份章节正文、谱系树文件、谱系语言表说明与致谢 |
| genealogy.csv | 254 | 来源分类树目录，共同引用一个 Nexus 文件 |
| examples.csv | 3,907 | 原句、分析、gloss、翻译和相关属性 |
| language_names.csv | 7,377 | 名称、关联的语言 ID 列表及提供方 |
| countries.csv | 192 | 国家名称与标识 |
| areas.csv | 11 | Phonology、Morphology 等学科主题 |
| contributors.csv | 55 | 作者与编辑信息 |

十二表共 93,486 行。来源 BibTeX、章节正文、原图和其他附件可按需取用。

### 2.2 语言对象与分类节点

原 languages 表的 3,573 行由两类记录组成：

- **2,662 条 WALS 语言对象**：2,660 条至少有一项观察；Fiote（fio）和 Jiarong（jia）在目录中但没有观察。
- **911 条分类节点**：254 个 family、32 个 subfamily、625 个 genus。来源明确用相应 ID 前缀识别，Parent_ID 连接父子关系。

分类节点用于表达 WALS 分类，不应进入宽表样本总体。这是来源表结构的区分，不是研究纳入限制。原表仍完整保存，语言目录默认返回 2,662 条语言对象，完整原表和分类节点继续可读。

**怎样识别语言条目？** `record_kind` 根据来源 ID 前缀区分记录类型。`parent_id` 指向上一级分类，留空表示到达树根。本快照中全部 2,662 个语言条目都有上级分类，筛选空的 `parent_id` 会只留下 254 个顶层语系。按原表读取语言时，用 `filters={"record_kind": "language"}`。即使只选名称或 Glottocode，这个筛选仍然生效。表目录、表说明和原表读取摘要均通过 `record_kind` 给出筛选方法和字段含义。

核对 Glottocode 缺失时，分母用语言条目。本次快照中 17 条语言记录缺码，另有 911 个分类节点也未填该字段。两者混算会把缺码数从 17 误报为 928。缺少标识、没有变量记录和变量记录明确标为未知需分别统计。

语言条目用 WALS 自身的 ID（如 `eng`）标识，Glottocode 是对应属性。93 个非空 Glottocode 各关联多个 WALS 记录，例如 Arabic (Beirut)、Arabic (Lebanese) 等共享 `nort3139`。读取时保留每个 ID，是否合并另由研究问题决定。全部 2,662 条语言对象都有来源坐标。

Family、Subfamily、Genus 和 genealogy.nex 表达本来源分类。它们与独立 Glottolog、EDGE 各有来源身份，后续跨库对应另行处理。Samples_100、Samples_200 保留为来源属性，不用作默认筛选。

### 2.3 章节、变量与类别

变量通过 Chapter_ID 归属章节。一章可有多个变量：39 章包含 39A 和 39B，144 章包含 25 个变量。不能将章节数等同于变量数，也不能为每个变量复制一整章正文。

192 个变量的 Description 和 ColumnSpec 全为空，152 个章节的 Description 也全为空，但完整正文已通过 media 关联到本地文件。因此，“Description 为空”不表示没有定义材料。

Value 是变量内类别编码文字，Code_ID 是变量与编码的完整身份。codes.Number 对应原编号，不代表数值测量或统一序数。codes.Name 与 Description 有 579 行文字不同，两者均保留：例如简名为 `In plosives alone`，完整说明为 `Voicing contrast in plosives alone`。

全部 76,475 条观察均有非空 Value 和 Code_ID，当前没有重复对象×变量组合。来源 schema 允许 `?` 和空字符串作为 Value 缺失标记，但该快照实际没有此类行。未编码主要表现为没有观察行：以 2,662 条语言、192 个变量形成的矩形中，有 434,629 个组合未记录。

不通过类别名称猜测缺失。例如 5A 的 Other、31A 的 No gender 都是来源类别，提供定义后交由具体研究解释。

### 2.4 完整正文的实际形态

`cldf/docs` 的 152 份章节正文包括 151 份 HTML 和 1 份 Markdown。另有 `genealogy.md` 和 `credits.md` 两份独立的 Markdown 附件，分别说明谱系语言表的分类口径和列出致谢。它们在媒体表中没有章节编号，不计入正文篇数。`genealogy.nex` 为分类树文件，与说明文字分别保存。

原表将 HTML 文件的 `Media_Type` 也声明为 `text/markdown`。读取库保留原声明，另以 `read_format` 表示文件实际格式，`local_path` 给出相对于准备库目录的文件位置。

`file:/docs/chapter_31.html` 在这个来源中指向数据集内部的 `cldf/docs/chapter_31.html`，不应解释为服务器根目录 /docs。URI 保持字符串，并提供明确的本地解析路径。

144 份章节含类别表占位符，共 210 处 `__values_<feature>__`，涉及全部 192 个变量。原始正文文件保留未展开的占位形式。预处理已将占位处转成来源编码表与本快照观察计数，同时标明表格由对应发布数据展开；原正文文件保持不变。

可读文本保留标题、列表、表格结构、IPA 等特殊字符和引用链接。图片保留原位置及 HTML 入口，正文中不嵌入图片数据。`raw/descriptions` 包含 153 份 XHTML、1 份 Markdown 及 40 个图片或 PDF 附件，可按需读取。章节目录以 `chapters.csv` 为准。

### 2.5 例句与别名

1,612 条观察带 Example_ID，共引用 3,819 条不同例句；例句表另有 88 条未被观察引用的记录，全部保留。部分原例句被上游放入观察 Comment 的 HTML 中，因此注释也必须完整保存。

Analyzed_Word 与 Gloss 的分隔符是来源声明的字面量反斜杠+t。沿来源 schema 解析，不自行替换为实际制表符。来源 LGR_Conformance 没有填值，不据列表形态声称例句已通过严格对齐。

language_names 中有 401 行关联多个 Language_ID。一条别名不是一条新的观察对象，名称检索可以找到其关联对象，但身份仍用原语言 ID。

### 2.6 勘误与原观察

上游在 `ERRATA.md` 中记录了已确认的问题。通过 `data_catalog(database="wals", kind="attachments")` 可定位 `attachment_id="errata"`。该文件与 `media.csv` 分开保存。Python 读者可用 `data.path.parent / data.metadata["source"]["attachments"]["errata"]` 定位原件。

例如，Fulfulde 的勘误说明 Arnott（1970）描写的是尼日利亚变体。v2020.6 的 49A 观察仍以 `49A-fua` 记在 Adamawa 变体下，引用 Arnott（1970）第 139–148 页及附录 3。读取库保留该行，不自动把它转给 `fni`。若研究区分这两种变体，应连同勘误核读原始依据，在具体分析中记录采用的读法。

## 3. 预处理产物

以下路径相对于[公开资料根目录](../README.md#安装与读取)。

```text
databases/wals/
├── original/
└── prepared/
    ├── data.sqlite
    ├── manifest.json
    └── discovery.sqlite
```

读取库格式为 `wals-prepared-v2`。原表全部字段保存原文字，普通读取按来源 schema 解码，`raw=True` 保留原单元格及行序。[测量发现索引](measurement-discovery.md)单独提供正文分节与变量的关联，正文按原位置读取。

表命名：variables、codes、observations、languages、chapters、media、genealogy、examples、language_names、countries、topics、contributors。其中 topics 对应原 areas.csv，chapters.topic_id 对应原 Area_ID，明确其为学科主题。其余原字段的映射可从 schema 读回。

在 languages 上追加依据来源约定得到的 record_kind：language、family、subfamily、genus。只保存一份原表。languages() 默认取 language，table("languages") 可读取全部记录和分类关系。

必要派生产物：

- observations.source_missing：按来源 null 声明生成。
- variable_coverage：以 2,662 条原语言对象为总体，区分来源缺失、未记录、非缺失和重复观察。
- chapter_texts：每章保存一次可读正文文本及来源文件引用，类别表通过本次发布资料展开。原 HTML／Markdown 仍可直接读取，转换规则和实际格式写明。

不预生成所有变量组合宽表，不重新编码类别，不添加跨库配对、Area 或数值树。章节文本转换属于可重复的数据准备，不调用模型来生成定义。

## 4. 读取接口与实施边界

通过 `research_data.access.open_database("wals", root=...)` 使用。下表的 Python 接口已实现。变量定义只给章节入口，`chapter()` 按需提供该章全文，同章变量共享同一正文。

| 接口 | 用途 |
|---|---|
| variables(query=None, topic_id=None, chapter_id=None) | 根据变量、类别名称、章节与主题查找，返回简短目录 |
| describe(variable_id) | 原变量、完整代码本、章节信息、覆盖与正文读取入口 |
| chapters(query=None, topic_id=None) | 章节目录，包含同章变量 ID |
| chapter(chapter_id) | 完整可读正文、引用、同章变量及原文文件位置 |
| languages(language_ids=None, columns=None) | 原 WALS 语言对象及来源属性；默认不含分类节点 |
| observations(variable_ids=None, language_ids=None, columns=None) | 原观察与编码标签，保留注释、来源、例句引用 |
| coverage(variable_ids=None, language_ids=None) | 全体语言或明确子集的来源覆盖 |
| wide(variable_ids, language_ids=None, representation="code") | code／label／raw 宽表，保留所选语言全集 |
| table(name, columns=None, filters=None, raw=False) | 全部原表、分类节点、例句及其他补充字段 |

变量 describe 不默认重复附上完整章节；正文入口明确到 chapter_id。完整文本可按需一次读回，缺少 Description 不报成“定义缺失”。章节正文里对多个变量的说明保留原上下文，不自动切割成模型推测的变量专属定义。

`code_label` 使用来源 Name，`code_description` 保留更完整说明，`code_number` 仅表示来源编号。宽表的观察记录位于 `wide(...)["rows"]`，label 使用 Name，raw 保留原 Value 文字。源值为 null 与无行在默认宽表中均为空，差别由长表或覆盖读回。重复观察引发 `DuplicateObservationError`，可用长表逐条核对。

没有 Glottocode 不影响源内读取。对分类节点的取用通过原表和 Parent_ID，后续跨库方法另作选择。

## 5. Agent 与 CLI

已有三类工具现支持 database=wals。

- data_catalog：变量、语言、章节、主题、表与附件目录。
- data_describe：变量、语言、章节、表结构与来源。chapter 明确返回完整可读正文，其他对象按对应职责读取。
- data_read：长表、覆盖、宽表、原表、完整导出。language_ids 取 WALS ID，不能混用 Glottocode。

概览优先，按需读取全文／明细，完整数据继续通过 CSV／JSONL 导出给开放代码。分页不截断科学定义，导出不回写数据基础。该独立读取层不引入检索模型、MCP 或新的 Agent 工作流；Grammosaic 已接入当前资料并自行维护检索。

## 6. 样本与编码示例

31A 有 257 条观察，类别为 No gender 145 条、Sex-based 84 条、Non-sex-based 28 条。默认宽表仍保留 2,662 条 WALS 语言对象，2,405 条未记录为空。研究若需只在存在 gender system 的语言中比较，应由消费者明确选类别，读取层不提前删除 No gender。

5A 有 567 条观察，Other 242 条、None missing in /p t k b d g/ 255 条、Missing /p/ 33 条、Missing /g/ 34 条、Both missing 3 条。原分类完整提供；Other 的解释从第 5 章读取，不在数据基础中固定成缺失或某个二值事件。

39A 与 39B 共用第 39 章，但分别有 200 条和 71 条观察。接口分别给出变量及覆盖，只保存一份章节文本，消费者可以理解其关联而不混淆样本。

## 7. 快照核验

将 `RESEARCH_DATA_ROOT` 设为包含 `databases/` 的安装根，在数据项目目录运行 `python -m pytest -q -ra tests/test_wals*.py`。也可以将 `RESEARCH_DATA_WALS_SOURCE` 指向单独的原始 CLDF 目录。未提供来源时，检查结果会列出跳过的真实快照用例。

真实资料核验在临时目录重建读取库，逐行逐字段对照十二张原表，检查媒体路径、章节覆盖、例句引用、类别表展开和宽表缺测。完整安装还会核对来源提交、版本及勘误附件。
