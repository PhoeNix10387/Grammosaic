# WALS：原始结构、预处理产物与读取接口

状态：前两步已实现，十二张原表、完整可读章节、覆盖统计和宽表已用真实资料核对。Agent／CLI 已接通同一读取。Grammosaic 已接入当前准备库。

## 1. 目标与依据

复用来源发布资料，提供变量、编码、语言对象、原观察和完整章节的方便读取。保留来源结构及补充字段，研究中的类别解释、重编码、样本选择与跨库对应由消费者决定。

本次核查固定快照 `f97440d6edbaed0097d1bd307a5a20ea3f09e271` 的原 CSV、schema、章节文件及构建程序。来源 CHANGES 将其标记为 v2020.5，发布日期 2026-07-16。以下数量均来自本地快照，不代表线上最新版。

依据：

- [项目说明](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/README.md)与[版本说明](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/CHANGES.md)。
- [CLDF 元数据](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf/StructureDataset-metadata.json)与[表说明](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf/README.md)。
- [来源构建程序](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldfbench_wals.py)。
- [5 章正文](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf/docs/chapter_5.html)、[31 章正文](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf/docs/chapter_31.html)、[分类说明](https://github.com/cldf-datasets/wals/blob/f97440d6edbaed0097d1bd307a5a20ea3f09e271/cldf/docs/chapter_s4.md)。

以 CLDF 为观察和目录入口，整个 upstream 原资料保留。此次不重新运行上游数据库发布流程、不补抓网络内容、不修订原作者的科学判断。

## 2. 已核实的结构

### 2.1 十二张原表

| 文件 | 行数 | 内容 |
|---|---:|---|
| parameters.csv | 192 | 变量问题及 Chapter_ID |
| codes.csv | 1,143 | 变量内类别、简短名称、解释、Number 和来源图标 |
| values.csv | 76,475 | 对象×变量的观察、原值、Code_ID、注释、来源、例句引用 |
| languages.csv | 3,573 | WALS 语言对象及分类节点，含 Parent_ID |
| chapters.csv | 152 | 章节、作者、引用、主题及相关资料 |
| media.csv | 153 | 152 份章节正文和 genealogy.nex 的引用 |
| genealogy.csv | 254 | 来源分类树目录，共同引用一个 Nexus 文件 |
| examples.csv | 3,907 | 原句、分析、gloss、翻译和相关属性 |
| language_names.csv | 7,377 | 名称、关联的语言 ID 列表及提供方 |
| countries.csv | 192 | 国家名称与标识 |
| areas.csv | 11 | Phonology、Morphology 等学科主题 |
| contributors.csv | 55 | 作者与编辑信息 |

十二表共 93,484 行。来源 BibTeX、章节正文、原图和其他附件可按需取用，不另建逐观察的文献溯源系统。

### 2.2 语言对象与分类节点

原 languages 表的 3,573 行由两类记录组成：

- **2,662 条 WALS 语言对象**：2,660 条至少有一项观察；Fiote（fio）和 Jiarong（jia）在目录中但没有观察。
- **911 条分类节点**：254 个 family、32 个 subfamily、625 个 genus。来源明确用相应 ID 前缀识别，Parent_ID 连接父子关系。

分类节点用于表达 WALS 分类，不应进入宽表样本总体。这是来源表结构的区分，不是研究纳入限制。原表仍完整保存，语言目录默认返回 2,662 条语言对象，完整原表和分类节点继续可读。

按原表读取 `languages` 时，`summary.record_kind` 给出分类字段和派生依据。只需要语言目录时，按 `record_kind=language` 筛选。即使只选名称或 Glottocode，筛选仍在选列之前完成。要核对缺码，分母用此目录中的语言条目。本次快照中 17 条语言记录缺码，另有 911 个分类节点也未填该字段。两者混算会把缺码数从 17 误报为 928。缺少标识、没有变量记录和变量记录明确标为未知需分别统计。

语言条目用 WALS 自身的 ID（如 `eng`）标识，Glottocode 是对应属性。93 个非空 Glottocode 各关联多个 WALS 记录，例如 Arabic (Beirut)、Arabic (Lebanese) 等共享 `nort3139`。读取时保留每个 ID，是否合并另由研究问题决定。全部 2,662 条语言对象都有来源坐标。

Family、Subfamily、Genus 和 genealogy.nex 表达本来源分类。它们与独立 Glottolog、EDGE 各有来源身份，后续跨库对应另行处理。Samples_100、Samples_200 保留为来源属性，不用作默认筛选。

### 2.3 章节、变量与类别

变量通过 Chapter_ID 归属章节。一章可有多个变量：39 章包含 39A 和 39B，144 章包含 25 个变量。不能将章节数等同于变量数，也不能为每个变量复制一整章正文。

192 个变量的 Description 和 ColumnSpec 全为空，152 个章节的 Description 也全为空，但完整正文已通过 media 关联到本地文件。因此，“Description 为空”不表示没有定义材料。

Value 是变量内类别编码文字，Code_ID 是变量与编码的完整身份。codes.Number 对应原编号，不代表数值测量或统一序数。codes.Name 与 Description 有 579 行文字不同，两者均保留：例如简名为 `In plosives alone`，完整说明为 `Voicing contrast in plosives alone`。

全部 76,475 条观察均有非空 Value 和 Code_ID，当前没有重复对象×变量组合。来源 schema 允许 `?` 和空字符串作为 Value 缺失标记，但该快照实际没有此类行。未编码主要表现为没有观察行：以 2,662 条语言、192 个变量形成的矩形中，有 434,629 个组合未记录。

不通过类别名称猜测缺失。例如 5A 的 Other、31A 的 No gender 都是来源类别，提供定义后交由具体研究解释。

### 2.4 完整正文的实际形态

`cldf/docs` 有 151 份 HTML 和 1 份 Markdown，全部 152 章可定位。media 对 HTML 也声明 text/markdown，这是构建程序比较文件扩展名时漏写句点造成的格式标记错误。预处理保留原声明，并另给正确的读取格式。

`file:/docs/chapter_31.html` 在这个来源中指向数据集内部的 `cldf/docs/chapter_31.html`，不应解释为服务器根目录 /docs。URI 保持字符串，并提供明确的本地解析路径。

144 份章节含类别表占位符，共 210 处 `__values_<feature>__`，涉及全部 192 个变量。原始正文文件保留未展开的占位形式。预处理已将占位处转成来源编码表与本快照观察计数，同时标明表格由对应发布数据展开；原正文文件保持不变。

HTML 还包含图片、例句、表格和链接。可读文本应保留标题、列表、表格结构、IPA／特殊字符和引用链接，图片保留位置及原 HTML 入口。不能用简单去标签或模型摘要代替原定义。原 raw/descriptions 还有 153 份正文及 40 个图片／PDF 附件，保留原目录可按需使用，不将多出的原件自动加入 CLDF 章节目录。

### 2.5 例句与别名

1,612 条观察带 Example_ID，共引用 3,819 条不同例句；例句表另有 88 条未被观察引用的记录，全部保留。部分原例句被上游放入观察 Comment 的 HTML 中，因此注释也必须完整保存。

Analyzed_Word 与 Gloss 的分隔符是来源声明的字面量反斜杠+t。沿来源 schema 解析，不自行替换为实际制表符。来源 LGR_Conformance 没有填值，不据列表形态声称例句已通过严格对齐。

language_names 中有 401 行关联多个 Language_ID。一条别名不是一条新的观察对象，名称检索可以找到其关联对象，但身份仍用原语言 ID。

## 3. 预处理产物

```text
databases/wals/
├── README.md
├── original/
└── prepared/
    ├── data.sqlite
    └── manifest.json
```

沿用现有 SQLite、schema 映射和只读访问。原表全部字段保存原文字，普通读取按来源 schema 解码，raw=True 保留原单元格及行序。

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
| wide(variable_ids, language_ids=None, representation="code") | code_id／label／raw 宽表，保留所选语言全集 |
| table(name, columns=None, filters=None, raw=False) | 全部原表、分类节点、例句及其他补充字段 |

变量 describe 不默认重复附上完整章节；正文入口明确到 chapter_id。完整文本可按需一次读回，缺少 Description 不报成“定义缺失”。章节正文里对多个变量的说明保留原上下文，不自动切割成模型推测的变量专属定义。

code_label 使用来源 Name，code_description 保留更完整说明，code_number 仅表示来源编号。宽表 label 使用 Name，raw 保留原 Value 文字。源值为 null 与无行在默认宽表中均为空，差别由长表／覆盖读回。重复观察沿用已有明确冲突和长表读取方式。

没有 Glottocode 不影响源内读取。对分类节点的取用通过原表和 Parent_ID，后续跨库方法另作选择。

## 5. Agent 与 CLI

已有三类工具现支持 database=wals。

- data_catalog：变量、语言、章节、主题、表与附件目录。
- data_describe：变量、语言、章节、表结构与来源。chapter 明确返回完整可读正文，其他对象按对应职责读取。
- data_read：长表、覆盖、宽表、原表、完整导出。language_ids 取 WALS ID，不能混用 Glottocode。

概览优先，按需读取全文／明细，完整数据继续通过 CSV／JSONL 导出给开放代码。分页不截断科学定义，导出不回写数据基础。该独立读取层不引入检索模型、MCP 或新的 Agent 工作流；Grammosaic 已接入当前资料并自行维护检索。

## 6. 真实例子与后续输出约定

31A 有 257 条观察，类别为 No gender 145 条、Sex-based 84 条、Non-sex-based 28 条。默认宽表仍保留 2,662 条 WALS 语言对象，2,405 条未记录为空。研究若需只在存在 gender system 的语言中比较，应由消费者明确选类别，读取层不提前删除 No gender。

5A 有 567 条观察，Other 242 条、None missing in /p t k b d g/ 255 条、Missing /p/ 33 条、Missing /g/ 34 条、Both missing 3 条。原分类完整提供；Other 的解释从第 5 章读取，不在数据基础中固定成缺失或某个二值事件。

39A 与 39B 共用第 39 章，但分别有 200 条和 71 条观察。接口分别给出变量及覆盖，只保存一份章节文本，消费者可以理解其关联而不混淆样本。

## 7. 实施顺序

1. **原表与结构读取。** 保存全部十二表、语言／分类节点区别、主题／章节关系、URI 和附件定位。用真实表逐字段核对，确认别名列表、例句分隔符与原观察身份。
2. **章节可读化与分析数据。** 准备完整可读章节，展开类别表；接通标签、覆盖和宽表。用 5A、31A、39A／39B 和多变量章节核对定义入口、对象总体及编码表示。
3. **Agent、CLI 与代码取用。** 接通目录到正文、覆盖与导出，验证不重复装配同章正文、完整资料可按需读取，D-PLACE 与 Grambank 回归保持一致。

### 第一步完成情况

十二张表共 93,484 行已写入 `databases/wals/prepared/data.sqlite`，逐行逐字段与原 CSV 核对一致。原字段、列表分隔符、空值声明、行序和附加表均保留，可用 `table(..., raw=True)` 回读原文字。

`languages()` 返回 2,662 条语言对象，`table("languages")` 仍保留全部 3,573 行，包括 254 个 family、32 个 subfamily 和 625 个 genus 节点。没有观察的 fio、jia 仍在对象目录，不因缺少 Glottocode 或跨源重复编码删除对象。

第一步的 `describe()` 返回变量、代码本、所属章节、学科主题和媒体位置；第二步扩展了 `chapter()` 的可读正文，原文附件继续保留。153 个媒体路径全部可打开：151 HTML、1 Markdown、1 Nexus。原 `Media_Type` 原样保存，`read_format` 表达实际文件格式，`local_path` 相对于准备库目录。来源文件已归入 `databases/wals/original/`；准备库中的媒体路径、章节路径和本地图片链接已同步指向新位置。

验证：76 项测试通过，包含三源真实快照核对、列表字段、原值往返、未知对象、目录检索和媒体路径检查。

第一步只处理来源结构，第二步增加的派生字段与文本见下节。


### 第二步完成情况

准备格式升级为 `wals-prepared-v2`。152 章各保存一份完整 Markdown 正文，原 HTML／Markdown 保留。210 处类别占位符展开为原代码、编号、名称、说明及本快照观察数，表旁标明展开依据。标题、列表、表格、IPA、文献链接和插图位置保留；内嵌图片使用原图／原 HTML 入口，正文不携带 base64 图片。未调用模型摘要或改写来源科学内容。

长表提供 `source_missing`、`code_label`（Name）、`code_description` 和 `code_number`。来源 null 按 schema 解释，原始标记仍可从 raw 读取。覆盖按指定 WALS 语言 ID 或全体 2,662 个对象计算，区分未记录、只有缺失、非缺失与重复观察。分类节点不进入分析分母，仍可通过原表读取。

`wide()` 支持 code／label／raw 或逐变量指定表示，保留全部选中语言。raw 保留 `?` 等原始文字，未记录为 `None`；code／label 的空值原因从覆盖或长表读取。重复单元格返回明确冲突，由消费者选择或汇总。31A、5A、39A／39B 和 144 章多变量正文已用真实资料核对，全矩形未记录组合数为 434,629。


### 第三步完成情况

Agent 与 CLI 已接通变量／章节／主题目录、完整定义、来源对象、覆盖、宽表及 CSV／JSONL 导出。变量描述只包含章节 ID 和原文入口，章节全文用独立 `chapter` 读取，既不因原 Description 为空而报缺定义，也不为同章多个变量重复发送全文。工具返回明确 `database=wals`，语言范围采用 WALS ID；目录不混入分类节点。来源补充字段继续经 `table` 和 `columns` 完整读取。
