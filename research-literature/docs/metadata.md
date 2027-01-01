# 书目元数据维护

统一目录保存已确认的作品事实；document 是特定物理文件／版次，以原 ID 和 hash 识别。修正作品标题、作者或 DOI 不合并文件、不替换 PDF、不重新解析，也不改写已生成文本、分类原证据或引用位置。普通阅读不查询公共提供方或修改书目。

## 事务与证据

审计、导出及事务预演可以读取已发布的馆藏。写入或撤回书目字段必须使用独立的生产目录。已选择的版本只读，重新封装并审计后方可安装。

[bibliography.py](../research_literature/catalog/bibliography.py) 提供 `audit`、`apply_batch`、`rollback_batch`。proposal 包含 `work_id`、`fields`、`evidence`、`status`、`issues`，可用 `expected_fields` 核对准备时事实。`verified` 和 `partial` 可修改有依据字段；pending/not_found/conflict/failed 用空 fields 记录未解决状态。缺失 DOI、年份、摘要或关键词不补造。

审计结果的 `doi_conflicts` 列出同一 DOI 对应多部作品的情况。审计读取作品和原件条目中的 DOI，将标识和解析网址统一为小写标识，再按目录已明确登记的 `canonical_work_id` 区分作品。未登记的条目沿用各自的 `work_id`。每组给出全部原始条目 `work_ids` 和对应作品 `canonical_work_ids`，相关条目的 `issues` 增加 `doi_conflict`。审计保留上次审校状态，包括 `verified`，也不会按 DOI 合并条目。

核对时区分裸 DOI 和解析网址。裸编号按字面保留后缀中的 `?`、`#` 和百分号。对 doi.org 网址只取路径，按 UTF-8 解码一次，忽略查询参数与片段。无法按 UTF-8 解码的路径不参与匹配。生成引用链接时用 `doi_url` 对裸编号编码，避免把后缀当作网址参数。

目录与读件会在有冲突的 DOI 旁保留 `doi_conflict: true`，单独查询其中一部作品也可看到。遇到冲突，先核对各份原件的题名、署名、年份、出版物和页码，再查出版方对正刊、会议版或补充件的说明。对照摘要是否属于该作品，分别记录核对依据，无法确认的关系继续待核。事务预演结果中的 `doi_conflicts` 列出拟议变更生效后仍需核对的全部冲突，含本批新引入的冲突。

字段使用 `published_date`、`bibliographic_url` 等 source-facing 名称；authors/editors 的角色分开。`source_abstract` 保留提供方文字和来源／权利，`author_keywords` 与 `provider_subjects` 不混用，provider subjects 不自动成为项目分类。

作品题录可按证据登记版次 `edition`。导出的 `records[].bibliography.edition` 随作品保留，与整份参考书目自身的 `edition` 分列。不能用整份书目的版本填充缺少版次的作品。

公共证据保留 URL、fetched_at 和理由；可逐字段或共享。物理 PDF 证据使用 document_id、sha256、一基 physical pages、checked_at 和理由，核对真实文件及印刷事实。事务验证身份，不打开 PDF 证明其内容。分类时发现的标题只是核查线索，书评、补充材料、选集与不同版次不因标题相近而合并。

错误 DOI 或其他错误字段可通过 `remove_fields` 显式撤回，不能移除标题或与 fields 重叠；撤回也需依据。未知保留未知，不能用另一作品的完整元数据填空。

先按[安装与读取](../README.md#安装与读取)设置馆藏目录。

```bash
python -m research_literature.commands.metadata_batch audit "$RESEARCH_LITERATURE_LIBRARY" --output runtime/previews/metadata-next/audit.json
python -m research_literature.commands.metadata_batch validate "$RESEARCH_LITERATURE_LIBRARY" --batch-id example --proposals /path/to/proposals.json --output runtime/previews/metadata-next/validation.json
```

validate 只对 SQLite 一致备份校验事务，不复制 PDF、parse、search 或 weights；`applied_to_source=false` 区分验证与采纳。apply 在一个事务内记录 old/new 与依据；同 batch ID／同输入幂等，不同输入拒绝复用 ID。rollback 拒绝覆盖后续更改，相关后续批次需逆序撤回。实际命令见 [metadata_batch.py](../research_literature/commands/metadata_batch.py)。

## 定向在线补证

`enrich_metadata.py prepare/fetch/propose OUTPUT` 只有 fetch 联网。prepare 冻结本批目标、当前字段、未解决问题和曾被否决的 DOI/URL；fetch 缓存响应，传输错误与 provider 无记录分别表达，失败可定向重试。jobs 不在同次运行中改写，输入指纹变化拒绝旧网络结果。

自动 lane 只填空字段，匹配规范化标题、所有已知贡献者的角色与姓名、已知年份。书籍还需共同 ISBN 证明版次相容；预印本、手稿、补充材料、报告、书评等另行核对。多个候选不自动选一个，已否决标识不能从缓存重新注入。匹配过滤本身不是身份已证明。

正式 DOI 也可能印错，应按作品、贡献者和出版事实核对注册机构／出版方。人工改正作为单独有理由的 proposal，不悄悄替换。proposals 的前置条件覆盖原书目字段，准备后另一次事实修正会阻止过时采纳。

已有摘要继续保留；新增 canonical abstract 只在明确允许复用或与已有文本相同时写入，权利不明留 issue。URL 缓存是维护依据，不是公开分发包；便携引用导出不含摘要。关键词可从有身份及原引文的既有正文取得，不能借补书目启动新解析。分类、版次选择与书目事务分别执行。
