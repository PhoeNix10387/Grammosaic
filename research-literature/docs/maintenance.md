# 文献维护与显式导出

普通阅读使用[知识库](reading.md)。本页用于已请求的目录、分类、资产或恢复维护；所有新输出放入独立工作目录。原 PDF、来源身份和已保存科学事实继续保留，文档清理不启动来源重处理。

正式资料和生产工作记录的位置见[资产说明](assets.md)。生产记录放在本项目`runtime/production/`，独立评价放在`runtime/evaluations/`。已完成的历史计划只用于核查，不因路径整理重新运行。

| 任务 | 当前入口 |
|---|---|
| 目录完整性、项目引用投影、待分类事实包 | `research_literature.commands.manage audit/export/classification` |
| 分类与文件资格导出／采纳 | `research_literature.commands.curation export/apply` |
| 独立分类输入、比较与裁决校验 | `research_literature.commands.classification_batch` |
| 书目事务与在线补证 | [元数据](metadata.md) |
| 解析与派生资产 | [资产生产](production.md) |
| 知识库全链审计与新选择 | `verify_knowledge_base.py`、`lock_knowledge_base.py` |
| 一致资源快照、验证与隔离恢复 | `recovery.py snapshot/verify/restore` |

## 审计范围

`manage audit` 流式核对每份原件的摘要。已有 `current.json` 时，`coverage` 按选中版本的清单、阅读分片及 `search.sqlite`、`vectors.npy` 是否安装统计。`selected_readings` 是清单的读件数，`readable_documents` 是本地可读件数，`lexical_documents`、`lexical_rows`、`hybrid_documents` 只计已安装的相应检索资产可覆盖的正文。`index_verified` 和 `hybrid_runtime_checked` 均为假。全链核验用 `verify_knowledge_base`，模型可用性另测。尚未选版的生产目录保留旧词法构建与检查入口，已选版统一用 [LiteratureKnowledgeBase](reading.md) 检索。

## 导出和分类

新馆藏由 `empty_library` 在新目录直接建立第 7 版目录库。书目与分类维护只接受第 7 版，不会升级旧库或自动补表。`metadata_batch audit` 只读检查书目，`metadata_batch validate` 在临时 SQLite 副本上试用提案并检查完整性。分类校订按 `work_selections` 中已选定的活动文件生成解析队列，未选文件仍随 `curation export` 导出。

目录数据库是作品、文件、分类及处理资格的权威来源。`manage export` 导出项目引用及原 edition mapping；它不是全库分类清单。`curation export` 导出当前 classifications 与 parsing plans。对已发布版本使用只读命令。写入分类和元数据时，使用独立的生产工作目录及待发布的书目快照。先按[安装与读取](../README.md#安装与读取)选择馆藏，再从文献项目根目录执行。

```bash
python -m research_literature.commands.manage export "$RESEARCH_LITERATURE_LIBRARY" runtime/previews/literature-next/references.json
python -m research_literature.commands.curation export "$RESEARCH_LITERATURE_LIBRARY" runtime/previews/literature-next/classifications.json
```

分类采用[当前标准](classification-standard.md)与[共同背景](classification-context.md)。类别、priority、reason 和 basis 保存在专用表，导出文件不手工充当第二权威。旧 topic 标签与当前分类分开；未解决内容判断不自动阻止解析。

`classification_batch.py prepare` 冻结只读目录事实、standard/context、`evidence.sqlite`、缺项和 work-ID 批次；目的目录须不存在。工具可比较两份编码输出并校验显式裁决，不自行分类、联网、调用 Agent 或采纳结果。

```bash
CATALOG=$(python -c 'from research_literature.commands.paths import default_library
from research_literature.releases import catalog_path
print(catalog_path(default_library()))')
python -m research_literature.commands.classification_batch prepare \
  "$CATALOG" runtime/evaluations/classification-next \
  docs/classification-standard.md \
  docs/classification-context.md
python -m research_literature.commands.classification_batch verify runtime/evaluations/classification-next
```

compare/adjudicate 的批次、原编码及 verdict 参数见脚本 `--help`。校验核对 work ID、standard version、类别、priority、reason、basis 和 unresolved；PDF 依据须识别文件及物理页范围。裁决绑定原编码 hash 并说明分歧理由。新分类通过 `curation.py apply` 连同文件身份、policy 和 expected current batch 显式采纳，输出包校验不代替该事务。

## 资源选择和恢复

文件资格、排队和实际可读性分别记录。`verify_knowledge_base` 显式核查目录、原件、解析、分块、文献向量、索引行及出版关系。`lock_knowledge_base` 从制作 PDF 的工作目录封装一套新馆藏，在发布新目录前完成完整审计。已有版本增补整书时按[原生书籍导入](production.md#原生html书籍与增量入库)操作。两种命令均在指定的新目录生成 `current.json`，不会切换工作台所用目录。

正文表有记录时，全文检索仍可能漏掉这些记录。构建时对单词、三字符片段和结构字段逐一比较倒排索引与来源表，并用原文中的词组查询指定行。显式验收在临时副本上执行 SQLite FTS5 的完整比对，原库只读。无标题字段或正文不足三个字符时，相应通道允许没有可查的词。向量按块检查维度、数值和长度，逐篇来源与合并顺序由馆藏核验另行确认。

日常读取以所选版本清单为准。首次打开检索库时核对文件摘要，首次使用向量时再核对向量文件。同一进程可按文件版本和预期摘要复用检查结果。文件变更会使原有读者失效。缺少向量时仍能查词、按定位读原文，索引损坏也不能作为检索无命中的依据。

`recovery snapshot ROOT PACKAGE` 创建新包，`verify PACKAGE` 原地只读核验，`restore PACKAGE NEW_ROOT` 在临时目录核验恢复出的副本。快照和恢复的目标必须在来源目录之外且尚不存在。核验失败时不发布目标。恢复后用 `NEW_ROOT/literature` 作为阅读根目录，`NEW_ROOT/docs/catalog.json` 为独立引用导出。详细命令见[维护命令](commands.md#常用只读与恢复命令)。

- 已发布馆藏以 `current.json` 选定的版本为准。按书目复制全部登记原件（包括未解析的文献），按逐篇清单复制正文分片、解析文件、插图和向量，再保存本版检索库与整库向量。未登记的原件、清单外的附件、其他版本、账户和模型权重均不入包。
- 对已发布馆藏，三个命令都按发布时的摘要和书目核验内容，核对正文单元、向量和索引行的对应关系，并用原文查询全文索引。仅重算 `recovery-manifest.json` 内的摘要不能修复损坏的分片。空馆藏无需检索库。核验不运行模型，需为全文库的临时副本预留空间。
- 没有发布指针的独立生产工作目录保留目录库、登记原件及 `parsed/` 和 `chunks/` 的全部工作文件，不带检索索引和向量。应先结束写入并检查这两个目录的范围。快照在副本中合并已提交的 SQLite WAL 记录。此类工作目录恢复后仍需单独封装、验收和发布。

版本安装前核对应用和资料格式。单独改变工作台程序不会恢复文献库。程序和馆藏需要共同切换时，先在隔离目录验证候选版本，停止现网读写后再切换。旧服务只能在恢复其可读取的资料版本后启动。
