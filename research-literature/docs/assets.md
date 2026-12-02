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

`runtime/production/` 保存各次处理的输入计划与输出日志，`runtime/evaluations/` 保存解析、分块和检索评测。封存候选可能与正式馆藏通过硬链接共享文件。新的生产任务从明确的输入与独立输出目录开始，按[维护命令](commands.md)验收后选择发布。

维护核对记录归入 `runtime/maintenance/<工作名>/`。需要复核的评测随输入说明、命令和结果保存在同一评测目录。一次性测试输出写入 `runtime/cache/`，例如 `pytest --junitxml=runtime/cache/tests.xml`。本机构建的安装包写入 `runtime/wheels/`，可以从对应版本的源码重建；生产选择由馆藏的发布清单确定。

## 研究内资料

用户上传的参考文献及其阅读位置、实际采用的论据、专家意见和报告由相应研究保存。共享馆藏通过目录与发布流程登记作品。两种来源都可以引用，引用身份及读取权限随各自的来源确定。[文献读取](reading.md)
