# 资产位置与维护边界

文献基础保存可复用的资料及其处理产物。某次研究中的阅读、专家意见、判断、报告和应用接合测试由Grammosaic保存。

## 当前可消费资料

下表中的 `library/` 代表[所选馆藏根目录](../README.md#安装与读取)，可以独立于项目源码安装。通过 `library/current.json` 指定的相对路径和 SHA-256 读取 `releases/<版本>/manifest.json`。选择不取决于目录时间或文件名排序。版本目录绑定书目、原始文件身份、逐篇阅读和向量，以及整库检索索引。

| 位置 | 保存内容和身份 |
|---|---|
| `library/documents/<前两位>/<摘要>.<扩展名>` | PDF 或 HTML 原件，文件字节决定地址。尚未解析的原件也在这里 |
| `library/readings/<前两位>/<阅读标识>/` | 单份文档的 `manifest.json`、`document.json`、`content.sqlite` 和随文资源 `assets/`。分块与原文单元共用一份可读表示 |
| `library/embeddings/<配置>/<前两位>/<向量标识>/` | 逐篇行序、编码配置、向量文件及清单。阅读和向量的标识各自取自清单摘要 |
| `library/releases/<版本>/catalog.sqlite` | 该版本的书目、文件选择、分类、章节及测量关系 |
| `library/releases/<版本>/search.sqlite` 和 `vectors.npy` | 正文和结构检索、段落章节归属及整库向量矩阵，空库无需建立 |
| `../model-assets/` 和 `.venvs/mineru/` | 模型权重及独立解析环境，不随文献资产分发 |

公开资料根目录下的 `databases/wals/original/` 保存 CLDF 快照和原始章节文件。构建时校对章节内容与测量关系，文献库保存生成的 HTML 和输入摘要，无需维护第二套快照。`research-data` 不依赖文献服务，`research-literature` 也能脱离数据库独立阅读与检索。

## 生产与验证记录

`runtime/production/` 保存各次处理的输入计划与输出日志，`runtime/evaluations/` 保存解析、分块和检索评测。封存候选可能与正式馆藏通过硬链接共享文件。新的生产任务从明确的输入与独立输出目录开始，按[维护命令](commands.md)验收后选择发布。

维护核对记录归入 `runtime/maintenance/<工作名>/`。需要复核的评测随输入说明、命令和结果保存在同一评测目录。一次性测试输出写入 `runtime/cache/`，例如 `pytest --junitxml=runtime/cache/tests.xml`。本机构建的安装包写入 `runtime/wheels/`，可以从对应版本的源码重建；生产选择由馆藏的发布清单确定。

## 研究内资料

用户上传的参考文献及其阅读位置、实际采用的论据、专家意见和报告由相应研究保存。共享馆藏通过目录与发布流程登记作品。两种来源都可以引用，引用身份及读取权限随各自的来源确定。[文献读取](reading.md)
