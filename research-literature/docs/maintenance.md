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

## 导出和分类

目录数据库是作品、文件、分类及处理资格的权威来源。`manage export` 导出项目引用及原 edition mapping；它不是全库分类清单。`curation export` 导出当前 classifications 与 parsing plans。对已发布版本使用只读命令。写入分类和元数据时，使用独立的生产工作目录及待发布的书目快照。以下命令从项目根目录执行。

```bash
python -m research_literature.commands.manage export library runtime/previews/literature-next/references.json
python -m research_literature.commands.curation export library runtime/previews/literature-next/classifications.json
```

分类采用[当前标准](classification-standard.md)与[共同背景](classification-context.md)。类别、priority、reason 和 basis 保存在专用表，导出文件不手工充当第二权威。旧 topic 标签与当前分类分开；未解决内容判断不自动阻止解析。

`classification_batch.py prepare` 冻结只读目录事实、standard/context、`evidence.sqlite`、缺项和 work-ID 批次；目的目录须不存在。工具可比较两份编码输出并校验显式裁决，不自行分类、联网、调用 Agent 或采纳结果。

```bash
CATALOG=$(python -c 'from pathlib import Path
from research_literature.releases import catalog_path
print(catalog_path(Path("library")))')
python -m research_literature.commands.classification_batch prepare \
  "$CATALOG" runtime/evaluations/classification-next \
  docs/classification-standard.md \
  docs/classification-context.md
python -m research_literature.commands.classification_batch verify runtime/evaluations/classification-next
```

compare/adjudicate 的批次、原编码及 verdict 参数见脚本 `--help`。校验核对 work ID、standard version、类别、priority、reason、basis 和 unresolved；PDF 依据须识别文件及物理页范围。裁决绑定原编码 hash 并说明分歧理由。新分类通过 `curation.py apply` 连同文件身份、policy 和 expected current batch 显式采纳，输出包校验不代替该事务。

## 资源选择和恢复

文件资格、排队和实际可读性分别记录。`verify_knowledge_base` 显式核查目录、原件、解析、分块、文献向量、索引行及出版关系。`lock_knowledge_base` 从制作 PDF 的工作目录封装一套新馆藏，在发布新目录前完成完整审计。已有版本增补整书时按[原生书籍导入](production.md#原生html书籍与增量入库)操作。两种命令均在指定的新目录生成 `current.json`，不会切换工作台所用目录。

`recovery snapshot ROOT PACKAGE` 将选中的版本及其实际依赖写入一个新包。`verify PACKAGE` 校验包，`restore PACKAGE NEW_ROOT` 在新目录恢复。恢复后用 `NEW_ROOT/literature` 作为阅读根目录，`NEW_ROOT/docs/catalog.json` 为独立引用导出。包不含研究账户、模型权重或解析任务日志。没有发布指针的生产工作目录使用独立的目录快照。详细命令见[维护命令](commands.md)。

版本安装前核对应用和资料格式。单独改变工作台程序不会恢复文献库。程序和馆藏需要共同切换时，先在隔离目录验证候选版本，停止现网读写后再切换。旧服务只能在恢复其可读取的资料版本后启动。
