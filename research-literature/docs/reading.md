# 知识库读取与来源身份

`library/current.json` 通过 checksum 选择 `releases/` 下的不可变 descriptor，绑定 catalogue、parse、chunk、embedding 和 vector/BM25 index。读取不会自动选最新目录。组件 manifest 的 `complete_not_selected` 是组件完成时的状态，最终选择以知识库 descriptor 为准。

[LiteratureKnowledgeBase](../research_literature/search/knowledge_base.py) 打开时核对选中descriptor与目录，不打开检索索引或载入向量。目录、全文和搜索按实际使用分别读取所选组件，缺少解析生产目录、embedding生产目录或向量文件不阻断已安装全文。完整parse/chunk/embedding/index链的校验保留在显式维护入口 `selected_release()`／`verify_index()`。默认安装root是`library`，安装与资源参数见[项目入口](../README.md)。

目录按当前资产返回 `file_available`、`readable`、`keyword_searchable`、`semantic_searchable`，分别表示所选原文件、可读全文、含可检索文本的词汇索引及向量文件是否安装。它们不是GPU就绪或检索质量的保证，也不采用旧`pending_parse`／`hybrid_indexed`字段。执行读取时仍核对相应内容。`status`继续表示作品的active／suppressed／bibliographic_only选择状态。收藏的`readable`复用同一全文判断，并保存当次采用值。

命中段落与全文读取携带所选文档的书目信息，包括目录中已记录的期刊或出版物名称（`venue`）。`document_id` 属于文献库的选中文档，找不到时返回 `LiteratureDocumentNotFound`。

原PDF／HTML通过 `document_source()` 从选中文件读取，不要求已有分块或检索索引。关键词查询只打开SQLite索引，首次向量查询才载入向量矩阵。缺少某项资产返回明确的不可用反馈，其他能力仍可继续使用；损坏或身份不符不会被当作“无搜索结果”。

```python
from pathlib import Path
from research_literature.search.knowledge_base import LiteratureKnowledgeBase

with LiteratureKnowledgeBase(Path("library")) as library:
    hits = library.lexical(
        "social network size", limit=5,
        categories=["social-environmental-context", "cross-domain-relationships"],
    )
    if hits:
        print(hits[0]["source"]["title"], hits[0]["hit"]["pages"])
        print(hits[0]["context"]["hit"]["source_text"])
```

## 检索与阅读

本项目负责资料检索与原文读取。研究收藏、阅读记忆、专家指导和报告采用由消费者保存，Grammosaic接合见[应用说明](../../grammosaic/docs/implementation/assistant-runtime.md#变量与文献发现)。

当前 prose-only-v4 只将判为 prose 的块用于关键词与 embedding。示例、表格、代码、独立公式、图注和注释为 `role=context`、`searchable=false`，检索字段为空；它们仍可按原身份读取和引用。标题与 section path 用于显示，不作为正文命中依据。实际 prose 中仍可能混入作者名单和出版信息。引用前应读回该块及相邻原文。

### 显式范围与通用检索

目录和全文检索读取[九分类与分级](classification-standard.md)，不默认采用某项研究的优先策略。

- `catalogue(query="", priority=None, *, categories=None, work_ids=None)`按作品身份稳定排列。
- `lexical(query, limit=20, *, categories=None, work_ids=None, priority=None)`按关键词相关性返回。
  限定作品范围时仍按全库相同的 BM25 统计量与段落序号排序。索引按排名逐批核对作品身份，直至集齐所需条数或读完所有命中。读取批量不限制可发现的段落。空的作品清单返回空集。
- `hybrid(query, vector, limit=20, *, categories=None, work_ids=None, priority=None)`以RRF融合词汇与向量候选。
- `categories`取并集，再与`work_ids`及显式`priority`取交集。`None`不限，空列表匹配空范围。范围在各通道取候选之前生效。`priority="P1"`表示只搜P1；未设置则包含全部等级及未分类作品。
- 搜索与原文的`source.classification`返回类别、优先级和理由。分类是馆藏信息，具体研究如何利用它由消费者决定。

Grammosaic保留P1优先、余位补充、按知识缺口扩大范围等策略，子项目不接收`prefer_p1`。同一接口也可以供不需要优先策略的研究脚本使用。

### 可选重排与模型复用

`rerank(query, hits, scorer, *, instruction=None)`接收本库检索命中及调用方的评分函数（如`QwenEncoder.score`），对命中的完整检索文本打分，稳定降序排列。原始命中、来源、定位和召回排名保留，新增`ranking.relevance_score`。它是模型相关性分数，不是证据质量或科学正确性的概率。传入空命中不调用模型；评分数量不符或非有限数值明确报错。

`search.qwen.QwenEncoder`提供`encode`、`documents`和`score`，权重只在显式创建实例时载入。查询和重排均可按次指定`instruction`，不修改实例默认指令。实例的 profile 决定加载的权重版本、查询模板与批处理参数。使用相同编码配置的消费者可共用已加载实例；单GPU约束、本地权重、完整文本及长度批处理保持原行为。

```python
from research_literature.search.qwen import QwenEncoder
from research_literature.search.profile import PROFILE

# Called explicitly when installed GPU resources are needed.
encoder = QwenEncoder(model_cache)
reranker = QwenEncoder(model_cache, reranker=True)
hits = library.hybrid(query, encoder.encode(query), limit=20)
hits = library.rerank(query, hits, reranker.score, instruction=PROFILE["instruction"])
```

是否重排、查询措辞、检索范围、候选数量及后续阅读由消费者选择。普通阅读和词汇检索不导入Torch或Transformers。

`search_text`、`semantic_text`、`rerank_text` 是同一段 prose。搜索返回冻结 ordinal、chunk/work/document ID、原文件与文本 hash、页码或章节位置、section path 和另行标识的邻近上下文。`lexical`、`hybrid` 使用同一冻结块身份，`hit` 解析原块与来源；空间上的邻近不表示内容支持。

向量索引是 L2 归一化 Qwen3-Embedding-4B 的连续 float32 矩阵，以内积精确扫描。BM25 使用 SQLite FTS5 的 `unicode61` 和 `trigram`，后者支持三个及以上字符的汉字短语；短汉字查询和分词困难语言的词法召回有限。hybrid 将两路各至少100项候选以RRF合并，自身不隐式调用重排器；需要重排时显式调用`rerank`。保存的 `rerank_text` 不代表执行了重排。`LiteratureSearchIndex` 的 lexical/dense/hybrid/get 不自行加载编码模型。

词法查询会在各自的索引中匹配全部关键词，命中任意一个关键词即可进入候选。三字及以上的连续汉字用 trigram 做短语匹配，其余词用 unicode61。一两个汉字作为独立词时可以命中 unicode61 的完整词元。混合查询以 RRF 合并两路排名并去重。`lexical` 在单索引查询时返回 BM25 分数，在混合查询时返回取负的 RRF 分数，两者都以较小值为优。

需要真实语义查询时，`query_search_index.py QUERY --root ROOT` 显式加载本项目的Qwen编码器，增加`--rerank`才加载重排器；普通lexical/block读取无需GPU。助手文献查询复用已加载的Qwen权重，每次明确传入文献`PROFILE.instruction`，不修改共用编码器的默认变量指令。变量索引预热失败不再阻止访问共用编码模型，模型本身的加载错误仍会返回。查询向量必须与所选embedding profile相容。

## 分块与上下文

源单元保留完整 native 内容、嵌套路径、PDF／representation hash、页码和 block boxes。分块不改变引用身份。P1 refined parse 的已保存 heading 判断决定章节边界；拒绝或不确定的 native title 仍可读，但不据此分节。

相邻正文在局部章节内打包，目标至多 700 个长度估算单位；小于 150 的尾段可并入前段，合计不超过 900。普通段落或跨章节不引入 overlap。只有单段超过 700 时才平衡切分：优先句界，再词界，必要时字符界；续段重复的前缀最多估算 80 单位，且总长包含 overlap。

`overlap_end` 区分重复前缀和新增正文。校验要求 primary spans 恰好覆盖一次，重复前缀必须匹配前段源后缀；聚合命中应按原源区间去重。长度估算不等于模型 tokenizer。

默认附带的 context 预算为 700 估算单位，较大对象留 deferred ID。`context(id, adjacent=True)` 还可读同节邻近正文，附加预算 1400。完整对象通过源单元 ID 读取，不自动变成整章。解析标签可能误把未编号例子等归为 prose；没有相关正文的 context-only 对象可能需要直接浏览。

## 引文与助手视图

[ChunkReader](../research_literature/reading/chunks.py) 按原源单元、start/end offset 与 text hash 验证 quote。合成连接与原叶片段分开，跨过未读对象的 prose 不能伪装连续引文。box 是 block 定位，不保证逐字高亮；定位与解析限制随来源保留。

消费者可基于原文身份保存阅读记录，并用`contents`的`next_offset`继续分页。来源位置、转录准确性、检索相关性和科学支持分别表达。当前知识库不会因读取自动重解析或重建资产。应用紧凑视图、研究内证据回读及保存引用由[Grammosaic](../../grammosaic/docs/implementation/assistant-runtime.md#变量与文献发现)负责。

## 原生HTML书籍

WALS以整部参考书复用本页所有目录／检索／阅读接口。`source_format`区分`html`与`pdf`，`source_path`仅供宿主访问；公开回执移除本地路径。`/sources/{document_id}/file`提供所选原文件，原PDF入口继续可用。HTML原文窗口带章节目录，沙箱限制脚本执行。

HTML单元和检索块的`chapter`保留作者、标题、章节引用、原网址和锚点。HTML 源单元的内部顺序用于定位。搜索、分片和上下文读取均以 `location_kind=chapter` 标明章节位置，提供章节原网址。物理页码适用于 PDF。检索每次仅附当前章节信息，不重复发送全书章节清单。原文件与解析位置均按内容身份核对。

## 按需目录、分页与读取复用

`contents(document_id, view="overview", offset=0, limit=40)`返回原生章节或提取标题，含`structure`、`total_units`、`entries`和`next_offset`。每个entry的`offset`是源单元起点，传给`view="units"`即可阅读该处正文、表格及例子。概览分页的`next_offset`仅用于继续概览。Python默认units，Agent工具默认overview，HTTP默认units并允许显式overview。

原生书籍以原章节为入口。PDF只展示已有标题及其level／section_evidence，不由扁平level重建层级或生成摘要；没有标题时返回unavailable，原文单元仍可读。前端目录按需读取，选择后关闭目录并跳到原文，保留返回原定位入口。HTML跨章翻页后，原文按钮继续定位当前章。

源单元按生产时的页／块顺序写入。正文SQL分页只解码当前页，相邻原单元通过rowid分别读取前后各一项。首次概览扫描已有分片中的结构字段，后续按文件版本复用紧凑目录；不会每翻一页重新解码整本书。

成功的目录／分片校验在进程内按文件身份与预期摘要复用，文件变化重新验证。目录包含WAL及data_version检查，内容变化拒绝，纯checkpoint可继续。单个知识库保留最多8个已验证分片连接并在关闭时释放；跨读者复用校验事实，不共享SQLite连接。显式维护检查仍全量计算。进程重启或缓存淘汰后首次访问会重新验证；分页优化不免除首次所用文件的完整性读取。

按校验和与字符区间调用 `quote` 时，返回引文、原文单元、偏移与来源书目信息。读件保留原单元的类型（`kind`）、文档角色（`role`）、小节锚点（`section`）及标题路径（`section_path`），供消费者区分正文、标题和页边文字。PDF 使用物理页，原生书籍使用章节和锚点。连续性依据所选文字与原文片段的对应关系判断。

语义检索的执行进程需具备可读取的编码模型和明确分配的计算设备。缺少这些资源时，编码器报告 `SemanticRetrievalUnavailable`；已安装的关键词检索和按位置读原文仍可用。该状态只说明一次能力不可用，不能据此认定资料未收录。
