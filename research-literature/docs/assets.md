# 资产位置与维护边界

文献基础保存可复用的资料及其处理产物。某次研究中的阅读、专家意见、判断、报告和应用接合测试由Grammosaic保存。

## 当前可消费资料

`library/current.json`选择正式发布。该目录中的原件、目录数据库、解析、分块、文献向量和索引共同构成读取来源。生产工作目录中的候选库不会自动成为当前资料。

| 位置 | 用途 |
|---|---|
| `library/documents/`、`sources/` | 原文及来源文件 |
| `library/catalog.sqlite`及存在的WAL | 书目、分类、文件选择；备份时通过一致性快照处理，不能只复制主文件 |
| `library/parsed/`、`chunks/` | 解析表示、原文单元与检索分块 |
| `library/embeddings/`、`search/` | 文献向量与关键词／向量索引 |
| `library/releases/`、`current.json` | 资产组合、内容身份和当前选择 |
| `../model-assets/` | 共用权重；不复制进文献库 |
| `.venvs/mineru/` | MinerU独立软件环境 |

## 生产与验证记录

2026-11-17将Grammosaic中17个文献专属工作目录原位归入本项目。保持内容与文件身份，不重建资产。

| 位置 | 内容 |
|---|---|
| `runtime/production/literature-embedding-20260928/` | 已完成编码的运行日志 |
| `runtime/production/literature-embedding-plan-v4-20260928/` | 当时的冻结编码计划、行映射及摘要 |
| `runtime/production/literature-catalog-cleanup-20261113/` | 书目维护前状态及核查记录 |
| `runtime/production/literature-wals-20261113/` | WALS原生导入、增量向量和候选发布的工作记录 |
| `runtime/evaluations/` | 分块、解析质量、后处理、文献检索对照、资料盘点与定向阅读检查 |
| `runtime/maintenance/asset-organization-20261117/` | 本轮移动清单与读取核验 |

WALS工作目录含旧候选库，与正式库有硬链接共享，不代表额外复制了一份全部资料。这里只保留已有记录，不继续向已封存候选写入。

历史计划保存当时的绝对路径、模型与代码信息，不当作当前待运行队列。需要新的处理时，从当前明确输入生成新计划并使用当前资源位置，不修改旧计划或伪装成原任务接续。

## 保留在Grammosaic的内容

- `runtime/development/literature-boundaries-20261113/`和`literature-independent-20261113/`是HTTP、Agent及应用接合验收，继续由应用保存。
- 真实研究的文献收藏、读取记录、知识判断、专家意见、报告及科学产物不迁移。
- `data/research-inputs/`中的研究提供资料和未登记候选仍按原研究资料边界保留，不因本次整理自动进入共享馆藏。
- 变量检索的结构化资料由research-data提供，变量向量与索引仍归Grammosaic。

当前生产与验证使用[维护命令](commands.md)。13份已登记但未处理的资料保持未处理；普通读取不启动解析、编码或资产选择。
