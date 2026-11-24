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

目录数据库是作品、文件、分类及处理资格的权威来源。`manage export` 导出项目引用及原 edition mapping；它不是全库分类清单。`curation export` 导出当前 classifications 与 parsing plans。示例路径只是本次新工作目录：

```bash
python -m research_literature.commands.manage export library runtime/previews/literature-next/references.json
python -m research_literature.commands.curation export library runtime/previews/literature-next/classifications.json
```

分类采用[当前标准](classification-standard.md)与[共同背景](classification-context.md)。类别、priority、reason 和 basis 保存在专用表，导出文件不手工充当第二权威。旧 topic 标签与当前分类分开；未解决内容判断不自动阻止解析。

`classification_batch.py prepare` 冻结只读目录事实、standard/context、`evidence.sqlite`、缺项和 work-ID 批次；目的目录须不存在。工具可比较两份编码输出并校验显式裁决，不自行分类、联网、调用 Agent 或采纳结果。

```bash
python -m research_literature.commands.classification_batch prepare \
  library/catalog.sqlite runtime/evaluations/classification-next \
  docs/classification-standard.md \
  docs/classification-context.md
python -m research_literature.commands.classification_batch verify runtime/evaluations/classification-next
```

compare/adjudicate 的批次、原编码及 verdict 参数见脚本 `--help`。校验核对 work ID、standard version、类别、priority、reason、basis 和 unresolved；PDF 依据须识别文件及物理页范围。裁决绑定原编码 hash 并说明分歧理由。新分类通过 `curation.py apply` 连同文件身份、policy 和 expected current batch 显式采纳，输出包校验不代替该事务。

## 资源选择和恢复

原解析资格、排队意图与实际完成状态分开。维护前从选中 descriptor／manifest 查真实资产；新目录、更正 metadata 或导出分类不改变知识库选择。改变 parse/chunk/profile/index 需形成相容的新 release，审核后写新 descriptor 与指针。

`verify_knowledge_base.py` 遍历来源、解析、块、向量和索引链；这是显式全资源审计，普通文档修改无需重复。`lock_knowledge_base.py --audit REPORT --id ID` 根据对应审计发布 descriptor 并明确选择。命令细节见[维护脚本](commands.md)。

`recovery.py snapshot ROOT NEW_PACKAGE` 创建一致 catalogue backup 和独立来源／资产包；`verify` 校验包，`restore PACKAGE NEW_ROOT` 恢复到新目录。包不含账户和模型权重。包内的 `docs/catalog.json` 是便携引用布局，不是仓库文档目录的依赖。使用可选外部引用目录时，`--docs-catalog` 显式给出该输入。恢复不覆盖主研究数据库。
