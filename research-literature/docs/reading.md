# 知识库读取与来源身份

所选馆藏根目录中的 `current.json` 绑定整库版本清单的相对路径和摘要。清单固定目录快照、各篇阅读与向量资产和检索索引。应用按安装目录读取，工作目录和文件修改时间不参与版本选择。

[LiteratureKnowledgeBase](../research_literature/search/knowledge_base.py) 打开时核对选中清单与目录，不打开检索索引或载入向量。目录、全文和搜索按实际使用分别读取所选组件，缺少生产目录或向量文件时仍能读取已安装的原文。`selected_release()` 核对组件清单，`verify_index()` 核对索引，`commands.verify_knowledge_base` 从原件到索引作完整核验。以下示例先按[安装与读取](../README.md#安装与读取)选择馆藏。

目录和收藏入口 `material_metadata()` 按当前资产返回 `file_available`、`readable`、`keyword_searchable`、`semantic_searchable`，分别表示所选原文件、可读转录、含可检索文本的词汇索引及向量文件是否安装。即使缺少转录或索引，已安装的原件仍可打开。读取时还会核对相应内容。GPU 就绪状态和检索质量需单独验证。目录 `status` 保留作品的 active／suppressed／bibliographic_only 选择状态，`canonical_work_id` 保留已确认的版本归属。

命中段落与全文读取携带所选文档的书目信息，包括目录中已记录的期刊或出版物名称（`venue`）。`document_id` 属于文献库的选中文档，找不到时返回 `LiteratureDocumentNotFound`。

原PDF／HTML通过 `document_source()` 从选中文件读取，不要求已有分块或检索索引。关键词查询只打开SQLite索引，首次向量查询才载入向量矩阵。缺少某项资产返回明确的不可用反馈，其他能力仍可继续使用；损坏或身份不符不会被当作“无搜索结果”。

```python
from research_literature.commands.paths import default_library
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

with LiteratureKnowledgeBase(default_library()) as library:
    hits = library.lexical(
        "social network size", limit=5,
        categories=["social-environmental-context", "cross-domain-relationships"],
    )
    if hits:
        item = hits[0]
        print(item["source"]["title"], item["hit"].get("navigation"))
        print(item["hit"]["text"])
```

## 版本与位置核对

馆藏读件的 `source` 和观测转引的 `cited_works` 按各自题录提供可用的 `edition`、`isbn`、`publisher`、`volume`、`issue` 和 `pages`。转引另保留书名 `booktitle` 或期刊名 `journal`。题录中的页段指出版范围，观察所引页、PDF 物理页与版面印刷页需分别核对。馆藏作品题录适于查找候选，原件的版本声明仍须回到所选文件核实。题名相近、年份相同或共享 ISBN 均不足以认定两次记录来自同一段。

比较两份读件时先核对 `file_sha256`。原件相同也可能有不同转录。核对 `reading_id`、`representation_sha256` 后，再查原单元、文字摘要和字符区间。不同表示需回到原件对照物理页、坐标框或章节锚点，不能按块号、文字相同或页码相同直接合并。离线 `unit_source` 遇到双方已提供但互相矛盾的作品、文档、文件或表示身份会拒绝组装。任一字段缺失时不补造一致性。

原单元与短引可附 `numbered_prefix`，逐字保留原单元开头形如 `(7a)` 或 `Example 3` 的编号。短引从中间开始时仍取原单元开头，编号不计入所引文字。此字段只作定位线索。列表项也可能有编号，同一单元还可能包含多例，须对照原文和所选区间辨认。编号缺席时仍可用原单元位置回读。上述身份与位置均不判定观察是否独立。

## 检索与阅读

本项目负责资料检索与原文读取。研究收藏、阅读记忆、专家指导和报告采用由消费者保存，Grammosaic接合见[应用说明](../../grammosaic/docs/implementation/assistant-runtime.md#变量与文献发现)。

### 从测量定位到出版来源

`measurement_source(source, variable_id, version=..., section_id=...)` 使用数据库、变量和已知版本定位。默认优先选择明确对应的编码表，再选择该变量的专属小节、共享小节或章节入口。给定 `section_id` 时只接受与该测量有依据的分节。没有对应版本、可读资料或明确归属时返回 `None`。

`chapter` 提供章号、标题、贡献者、原网址、书目和锚点。`unit_id` 指向当前选择，`chapter_unit_id` 是整章入口。`locations` 中每个位置均有独立的 `scope` 和 `variable_ids`。`measurement` 只适用于该测量，`group` 只适用于所列测量，`chapter` 表示章级说明。章级说明的变量列表可为空，绝不能据此推断本章所有变量采用同一规则。

```python
from research_literature.commands.paths import default_library
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

with LiteratureKnowledgeBase(default_library()) as library:
    link = library.measurement_source("wals", "81A")
    if link:
        doc = link["document_id"]
        passage = library.reading_context(doc, link["unit_id"])
        scope = passage["source"]["publication"]
        print(scope["variable_ids"])  # 该位置适用的测量
        print([m["variable_id"] for m in scope["measurements"]])  # 该章的测量
        print(passage["content"]["hit"]["text"])
        page = library.contents(doc, offset=link["offset"], limit=1)
```

81A 的编码表适用于 81A，第 81 章还定义 81B。由原文反查时，`source.publication.measurements` 描述该章的全部测量，`variable_ids` 描述当前读件的适用范围。编码依据引用章节作者，实际观测引用数据库版本。研究中的解释另行保存。

同一位置的直接阅读、短引、检索和分页使用相同的归属。优先查原单元的 `id`、短引的 `unit_id` 或单一来源块的原单元，再查所在小节。例如第 90 章的共享小节同时涉及 90B 至 90G，其中 90B 的编码表及表内短引都只适用于 90B。章首和章级说明保留章级范围。

分页的 `source` 指整书或指定章。每个原单元及邻文的 `publication` 单独保留数据库、版本、范围和适用变量。整章测量列表在章内只传一次，整书分页时按章存入 `chapter_measurements`。保存后可以离线还原所选单元的来源。

```python
from research_literature.reading.chunks import unit_source

if link:
    unit = page["units"][0]
    source = unit_source(page["source"], unit, chapter_measurements=page.get("chapter_measurements"))
    assert source == passage["source"]
```

### 显式范围与通用检索

目录和全文检索读取[分类与分级](classification-standard.md)。`catalogue` 以作品为单位返回书目信息，`matched_chapters` 列出与查询匹配的具体章节。`lexical` 和 `hybrid` 共用精确定位、结构匹配、检索范围及聚合逻辑。

需要浏览结果时，调用 `catalogue_page(query, offset=0, limit=20, prefer_p1=True)`，用返回的 `total` 与 `offset` 继续翻页。指定该偏好时，先列章节命中，再优先列出 P1，组内依作品标识排序。相同版本和筛选条件在进程中复用有序作品标识，逐页检查原件和读件是否安装。题名、作者、摘要、关键词、DOI、出版信息和书目网址按字段值匹配，JSON 键名和内部审核说明不参加。只需馆藏分布时用 `holdings()`，完整批量数据仍可用 `catalogue()`。

`catalogue` 和 `catalogue_page` 每项在顶层给出所选文档已登记的 `file_sha256` 和 `source_format`（小写扩展名，不含点）。缺项省略，纯书目记录不带这两项。分页不返回本地路径，也不打开原件计算摘要。原件未安装时仍可对照登记信息，实际安装情况看 `file_available`，核读原文还需校验文件或读件。

有查询词时，`matched_by` 列出实际命中的字段。题名相同的各项作品仍然分列，查到作者姓名可能只是命中了另一篇作品的摘要。完整 DOI、带 `doi:` 前缀的编号和 doi.org 地址只按规范化后的完整标识核对，优先取作品的 DOI。缺少该字段时可用题录中的 DOI 解析网址。更长编号中的相同前缀或摘要内的引用不会命中。多项独立作品使用同一标识时仍须核对作者、年份和版次。[检索实现](../research_literature/search/catalogue.py)

独立输入 `WALS第81章`、`https://wals.info/chapter/81#2` 都定位到第 81 章。输入 `https://wals.info/feature/81B#2/18.0/149.0` 会定位到 81B，地图视野和链接片段不提供额外的原文分节依据。未知的 WALS 编号返回空结果。标题和 DOI 命中便于导航，引用原话应另选正文单元。

| 查询或参数 | 行为 |
|---|---|
| 独立的数据库编号、章节地址、出版网址 | 先从已登记关系定位，返回同一原文的表格、小节或章首。包含测量编号的完整研究问题仍可做开放检索 |
| 书名、章名、作者、年份、出版信息、小节标题、表题和例句 | 结构字段独立匹配并回指原单元。精确书名、章名和可定位的作者命中可省去查询编码。标题命中只说明位置 |
| 开放问题 | 词法检索使用正文与结构字段，混合检索按需加入语义相近的正文。`hybrid` 接受查询向量或无参编码函数 |
| `categories`、`work_ids`、`priority`、`chapter_id` | 类别内部取并集，再与作品、显式等级和章节范围取交集。`None` 不限，空列表不匹配。章号在书内有意义，宜同时限定作品 |
| `group_by="passage"` | 默认逐条返回原单元或正文块。按 `unit_id` 读单元，按 `chunk_id` 读正文块 |
| `group_by="work"` 或 `"chapter"` | 保留每部作品或每章排名最高的入口。没有章号的资料按作品归组。展开时限定其范围并改用逐条检索 |

在已打开的馆藏上，可用同一字典接收 `lexical` 或 `hybrid` 的执行记录。每次调用会重置该字典。助手在检索工具的 `retrieval` 中返回同样的记录。

```python
trace = {}
with LiteratureKnowledgeBase(default_library()) as library:
    hits = library.lexical("WALS第81章", limit=1, trace=trace)
print(trace["status"], trace["channels"])
```

`channels` 只列实际查过的通道，包括地址定位（`address`）、字面匹配（`literal`）、结构字段（`fields`）、词法（`lexical`）和语义（`semantic`）。判断空列表的含义时请看 `trace["status"]`。缺少所需资产、内容损坏或编码器不可用时会另行报错。

| 状态 | 含义 |
|---|---|
| `matches` | 返回至少一个候选，可能只是目录或标题定位 |
| `no_matches` | 已查过相应通道，本次条件下没有结果 |
| `not_run` | 没有运行检索。例如作品筛选后范围为空，或请求条数为零 |
| `empty_library` | 所选版本明确标为新建空馆藏 |
| `no_selected_text` | 筛选命中作品，但这些作品均未选入读件。可回目录查看原件是否可用 |

作者姓名片段和表题可能与语言学概念重名，混合检索会继续查语义。精确题名、完整作者或明确书目命中可免去编码，回执标明 `semantic_skipped`。若同名词是研究概念，可对 `hybrid` 传入 `force_semantic=True`，同时保留题名和正文候选。独立地址仍限于对应章或测量。中文长句作为连续短语可能没有词法结果，可用空格分隔概念词，或在语义检索可用时尝试混合查询。字面模式始终按原样查找。

正文索引只包含 `prose-only-v4` 认定的叙述性文字。表格、例句、公式等上下文单元保留原件，可经标题或邻近位置回读，无需把表格内容塞进每个相邻正文块。结构命中返回 `ranking.match`、原单元及其出处，不伪造正文排名、向量得分或页码。

题名、作者、DOI 等书目命中的 `hit.text` 显示所匹配的字段，`hit.unit_id` 指向可打开的位置。`context.hit` 保留该处实际单元。整书命中的 `source` 保留书名和编者。即使打开位置为前言，前言作者也只属于该章。选中前言的正文时再按该单元归章。

`reading.chunks.navigation_kind(unit)` 识别导航用途，既可检查精简的 `hit`，也可检查 `context.hit`、原单元和引文。`navigation` 为 `work`、`chapter`、`heading`、`marginal` 时分别表示作品入口、章节入口、标题或目录、页边文字。这些位置可收藏并回到原件。引用正文或表格时应明确选择相应单元，不能把附带的邻文算作主命中的原话。候选标题以分节决定为准。缺少锚点时，只在候选标题与当前标题路径末项完全相同时按标题处理。

混合检索用倒数排名融合词法与语义结果。排序时每路正文的第 `r` 名贡献 `61/(60+r)`。独立的精确结构匹配权重为 4，作者匹配为 3。部分标题的贡献按排名衰减，完整短语命中与一般片段的系数分别为 1.04 和 0.88。排序权重只用于发现资料，不度量科学支持强度。

默认 `prefer_p1=False`，Grammosaic 的开放检索默认启用此偏好，在聚合前将 P1 候选的相关性权重乘以 1.005。`priority="P1"` 则明确限制检索范围。范围内其他等级和未分类资料均有机会凭相关性排在前面。研究者还可以查看 `source.classification` 中的分类依据。

普通检索先按作品和章节限制候选，再在限定集合中截取各通道的最高排名。词项统计仍来自整个索引。对候选归组时只读取作品、文献和章节标识，选定返回项后读取完整文字和来源位置。向量得分相同的段落按索引内序号排序，包含落在返回数量边界上的并列项。序号仅用于该版索引内的排序，持久引用须保留原件及位置。

### 可选重排与模型复用

`rerank(query, hits, scorer, *, instruction=None)`接收本库检索命中及调用方的评分函数（如`QwenEncoder.score`），对命中的完整检索文本打分，稳定降序排列。原始命中、来源、定位和召回排名保留，新增`ranking.relevance_score`。它是模型相关性分数，不是证据质量或科学正确性的概率。传入空命中不调用模型；评分数量不符或非有限数值明确报错。

`search.qwen.QwenEncoder`提供`encode`、`documents`和`score`，权重只在显式创建实例时载入。查询和重排均可按次指定`instruction`，不修改实例默认指令。实例的 profile 决定加载的权重版本、查询模板与批处理参数。使用相同编码配置的消费者可共用已加载实例；单GPU约束、本地权重、完整文本及长度批处理保持原行为。

```python
from research_literature.commands.paths import model_cache
from research_literature.search.qwen import QwenEncoder
from research_literature.search.profile import PROFILE

query = "social network size"
encoder = QwenEncoder(model_cache())
reranker = QwenEncoder(model_cache(), reranker=True)
with LiteratureKnowledgeBase(default_library()) as library:
    hits = library.hybrid(query, lambda: encoder.encode(query), limit=20)
    hits = library.rerank(query, hits, reranker.score, instruction=PROFILE["instruction"])
```

是否重排、查询措辞、检索范围、候选数量及后续阅读由消费者选择。普通阅读和词汇检索不导入Torch或Transformers。

`search_text`、`semantic_text`、`rerank_text` 是同一段 prose。正文命中返回冻结 ordinal、chunk/work/document ID、原文件与文本 hash、页码或章节位置、section path 和另行标识的邻近上下文。`lexical`、`hybrid` 使用同一冻结块身份，`hit` 解析原块与来源；空间上的邻近不表示内容支持。

向量索引是 L2 归一化 Qwen3-Embedding-4B 的连续 float32 矩阵，以内积精确扫描。BM25 使用 SQLite FTS5 的 `unicode61` 和 `trigram`，后者支持三个及以上字符的汉字短语。底层正文 hybrid 将两路候选以 RRF 合并，自身不隐式调用重排器；需要重排时显式调用`rerank`。保存的 `rerank_text` 不代表执行了重排。`LiteratureSearchIndex` 的 lexical/dense/hybrid/get 不自行加载编码模型。

普通词法查询中，任一关键词命中即可进入正文候选。三字及以上的连续汉字用 trigram 做短语匹配。一两个汉字会在该版 unicode61 词表中找到含此片段的词元，再通过倒排索引定位。其他词沿用 unicode61，可能合并大小写及变音符号。标题等结构字段按字段内交集匹配，汉字允许在字段中连续出现。词表按索引文件及其 WAL 的版本在进程内复用。混合查询用 RRF 合并两路排名并去重。底层 `lexical` 在单索引查询时返回 BM25 分数，在混合查询时返回取负的 RRF 分数，两者都以较小值为优。

需要核对词形时，使用 `LiteratureKnowledgeBase.lexical(query, literal=True)`。查询串必须在同一条已索引正文或编号例句首行中连续出现，大小写、变音符、连字符、空格和 Unicode 码位均须一致。正文可由三元组缩小候选，再逐项核实原字符。编号例句从结构索引返回原单元。返回的 `ranking.field` 区分 `passage` 和 `example`，同样支持按章节、作品和分类限定，按作品或章节分组时只留首条。此模式不扩展书名、作者和测量地址，亦不调用向量模型。结果表示当前可检索材料中的位置。重叠段落可指向同一出现，未命中也不能排除图像、表内其他单元或未编入检索的材料中有该词形。

`query_search_index.py QUERY --root ROOT` 按需加载本项目的 Qwen 编码器，增加 `--lexical` 可禁止查询编码，增加`--rerank`才加载重排器；普通lexical/block读取无需GPU。助手文献查询复用已加载的Qwen权重，每次明确传入文献`PROFILE.instruction`，不修改共用编码器的默认变量指令。变量索引预热失败不再阻止访问共用编码模型，模型本身的加载错误仍会返回。查询向量必须与所选embedding profile相容。

每个 Qwen 检索模型加载前，将 16 MiB 固定样本传入显卡并读回，逐字节比较。检查不访问研究材料，不在每次查询中执行。传输不一致时抛出 `RetrievalDeviceError`。查询向量含非有限值、未归一化，或候选重排分数含非有限值时，抛出 `SemanticRetrievalUnavailable`，整个查询不返回部分排名。此检查只覆盖本次传输和计算，不能证明显存所有地址一直可靠。

## 分块与上下文

源单元保留完整 native 内容、嵌套路径、PDF／representation hash、页码和 block boxes。分块不改变引用身份。P1 refined parse 的已保存 heading 判断决定章节边界；拒绝或不确定的 native title 仍可读，但不据此分节。

相邻正文在局部章节内打包，目标至多 700 个长度估算单位；小于 150 的尾段可并入前段，合计不超过 900。普通段落或跨章节不引入 overlap。只有单段超过 700 时才平衡切分：优先句界，再词界，必要时字符界；续段重复的前缀最多估算 80 单位，且总长包含 overlap。

`overlap_end` 区分重复前缀和新增正文。校验要求 primary spans 恰好覆盖一次，重复前缀必须匹配前段源后缀；聚合命中应按原源区间去重。长度估算不等于模型 tokenizer。

默认附带的 context 预算为 700 估算单位，较大对象留 deferred ID。`context(id, adjacent=True)` 还可读同节邻近正文，附加预算 1400。完整对象通过源单元 ID 读取，不自动变成整章。解析标签可能误把未编号例子等归为 prose；没有相关正文的 context-only 对象可能需要直接浏览。

`adjacent_blocks` 中每项按 `direction` 标出 `previous` 或 `next`。原单元邻接按存储顺序取同章前后各一项。正文块邻接可以越过图表和注释，止于本节和本章边界。显示时以返回的方向排列，`previous_id` 和 `next_id` 仍指紧邻的原始块。选择邻文或 `related_units` 中的对象时，使用该项自己的位置和适用范围。

## 引文与助手视图

[原文读取器](../research_literature/reading/chunks.py)按原单元、文字校验值和字符区间核对引文。区间从零开始，含起点、不含终点。引文须覆盖原件中的文字，仅选中拼接时增加的换行无效。坐标框定位到文字块，不保证逐字高亮。

检索命中用于寻找原件。返回段落前核对命中的文档、页号和章节路径，组装上下文时核对作品、文档和所属章节。遇到矛盾应检查索引和原件，不能用相邻单元的位置补足。PDF 页号按文件页顺序计数，出版页段和印刷页另外记录。原生 HTML 使用章节和段落位置。

消费者可基于原文身份保存阅读记录，并用`contents`的`next_offset`继续分页。来源位置、转录准确性、检索相关性和科学支持分别表达。当前知识库不会因读取自动重解析或重建资产。应用紧凑视图、研究内证据回读及保存引用由[Grammosaic](../../grammosaic/docs/implementation/assistant-runtime.md#变量与文献发现)负责。

## 原生HTML书籍

WALS以整部参考书复用本页所有目录／检索／阅读接口。`source_format`区分`html`与`pdf`，`source_path`仅供宿主访问；公开回执移除本地路径。工作台通过 `/api/researches/{research_id}/sources/{document_id}/file` 提供选定原件，请求需带 `release` 参数。HTML原文窗口带章节目录，沙箱限制脚本执行。

HTML单元和检索块的`chapter`保留作者、标题、章节引用、原网址和锚点。HTML 源单元的内部顺序用于定位。搜索、分片和上下文读取均以 `location_kind=chapter` 标明章节位置，提供章节原网址。物理页码适用于 PDF。检索每次仅附当前章节信息，不重复发送全书章节清单。原文件与解析位置均按内容身份核对。

## 按需目录、分页与读取复用

`contents(document_id, view="overview", offset=0, limit=40, chapter_id=None)`返回原生章节或提取标题，含`structure`、`total_units`、`entries`和`next_offset`。每个entry的`offset`是源单元起点，传给`view="units"`即可阅读该处正文、表格及例子。限制章节时，概览中的入口和正文偏移都相对该章节，翻页与跳转须保持相同 `chapter_id`。概览分页的`next_offset`仅用于继续概览。Python默认units，Agent工具默认overview，HTTP默认units并允许显式overview。

原生书籍以原章节为入口。PDF只展示已有标题及其level／section_evidence，不由扁平level重建层级或生成摘要；没有标题时返回unavailable，原文单元仍可读。前端目录按需读取，选择后关闭目录并跳到原文，保留返回原定位入口。HTML跨章翻页后，原文按钮继续定位当前章。

源单元按生产时的页／块顺序写入。正文SQL分页只解码当前页，相邻原单元通过rowid分别读取前后各一项。首次概览扫描已有分片中的结构字段，后续按文件版本复用紧凑目录；不会每翻一页重新解码整本书。

版本指针和文件身份不变时，同一进程复用已核验的只读清单与文档地址。显式审计始终从磁盘读取。成功的目录／分片校验在进程内按文件身份与预期摘要复用，文件变化重新验证。目录包含WAL及data_version检查，内容变化拒绝，纯checkpoint可继续。单个知识库保留最多8个已验证分片连接并在关闭时释放；跨读者复用校验事实，不共享SQLite连接。显式维护检查仍全量计算。进程重启或缓存淘汰后首次访问会重新验证；分页优化不免除首次所用文件的完整性读取。

按校验和与字符区间调用 `quote` 时，返回引文、原文单元、偏移与来源书目信息。读件保留原单元的类型（`kind`）、文档角色（`role`）、小节锚点（`section`）及标题路径（`section_path`），供消费者区分正文、标题和页边文字。PDF 使用物理页，原生书籍使用章节和锚点。连续性依据所选文字与原文片段的对应关系判断。

语义检索的执行进程需具备可读取的编码模型和明确分配的计算设备。缺少这些资源时，编码器报告 `SemanticRetrievalUnavailable`；已安装的关键词检索和按位置读原文仍可用。该状态只说明一次能力不可用，不能据此认定资料未收录。


保存引文依赖出版物、原件摘要、文档和具体读件身份。已选读件的 `source.reading_id` 与测量入口的 `reading_id` 共同标识同一阅读表示。短引中的 `text_sha256` 是核对时使用的完整原单元摘要，`start` 和 `end` 限定所引区间。只有已登记且内容核对一致的阅读集合才允许跨版本回读。检索排序和候选列表绑定执行时的确切版本，不随原文地址复用。更换来源文件、阅读表示或文档身份需要重新核对。

### 观测所引书目

[本地引文核对](../research_literature/reading/citations.py)读取指定版本的 CLDF 书目文件，按原引文键返回题名、作者、出版年和书目文件校验值。同一书目键可带不同的引文页码。取得题录时也可能只有作者和年份，缺题名时保留缺项。书目缺席、未查到该键和已取得书目信息各自标记，不推断已获得正文或已核读有关主张。读原文时仍须定位到具体版本和段落。

若同时安装了 `research-data`、公开资料和文献包的 `documents` 依赖，可按原记录核对书目。以下示例使用 GB059 的一条观察。引文页码随 `source_citations` 保留，查题录只用去掉页码的 `source_works`。没有读取 `source` 字段时，不能把未取到的书目键解释为该行没有引文。

```python
from os import environ
from research_data.access import open_database
from research_data.observation_context import observation_context, snapshot_bibliography
from research_literature.reading.citations import cited_works

root = environ["RESEARCH_DATA_ROOT"]
with open_database("grambank", root=root) as data:
    version = data.metadata["source"]["snapshot_commit"]
    row = next(data.table("observations", filters={"observation_id": "GB059-abad1241"}, raw=True))
evidence = observation_context("grambank", row)
bib = snapshot_bibliography(root, "grambank", version)
print(evidence["source_citations"])
print(cited_works(bib, evidence["source_works"]))
```

`snapshot_bibliography` 只定位版本相符、原始目录内存在的本地书目。`cited_works` 对每个键返回 `bibliography_unavailable`、`key_not_found` 或 `bibliographic_record`。这些状态均不代表馆藏收录了可阅读的正文。
