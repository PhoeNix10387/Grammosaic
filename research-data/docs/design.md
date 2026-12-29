# 科研数据基础设计

来源、关联与研究采用使用不同的记录单位。来源记录保留数据库发布时的对象、原值、编码和观察关系。关联资源把两个已知对象连接起来，给出可复用的对应及其依据。使用者在自己的研究中决定采用哪些测量、怎样编码和比较。[消费指南](consumption.md)

## 来源与预处理

六个来源各自维护 `databases/<source>/original/` 下的固定快照和 `prepared/` 下的读库。来源的观察单位决定长表中的一行代表什么。长表保留重复观察。宽表遇到同一单元格的多条观察时报告冲突，允许从原观察 ID 逐条回查。[D-PLACE](dplace.md)按 dataset 保留观察及社会集，[Grambank](grambank.md)按来源对象保存测量，[WALS](wals.md)区分被观察语言和分类背景节点。同章变量可关联同一份 WALS 章节。[AUTOTYP](autotyp.md)提供 Register、地理参照点及 Area 定义。

## 预处理清单与核对

以下为 2026-12-26 按[固定归档与版本](../research_data/preprocessing/public_sources.json)核对的读库。表中列出版本前缀、主要记录及两张公开 SQL 视图。计数只描述这批快照，研究中的可用样本还要经过对象选择与判读。

| 读库 | 格式 | 来源版本或关联输入 | 主要记录 |
|---|---|---|---|
| Grambank | `grambank-prepared-v2` | `37f73da55cf8` | 2,467 个对象，195 个变量，441,663 条观察 |
| WALS | `wals-prepared-v2` | `81298aa26d01` | 3,573 条名录记录，含 2,662 个语言对象。192 个变量，76,475 条观察 |
| D-PLACE | `dplace-prepared-v2` | `6c2008c187a2` | 2,599 个社会，3,341 个变量，677,862 条观察。`datasets` 视图从 128 条贡献记录中选出 14 个数据集 |
| AUTOTYP | `autotyp-register-prepared-v1` | `a8f294f4810e` | Register 的 3,054 个 LID 分别投影到 `languages` 视图，另存 24 个 Area 定义 |
| Glottolog | `glottolog-prepared-v1` | `03d53ffb4fb1` | 27,275 个节点，26,847 条分类边 |
| EDGE | `edge-summary-prepared-v1` | `v2.0.0` | 两棵汇总树，每棵 6,636 叶，保存完整原树文件 |
| 语言—社会 | `language-society-v1` | Grambank、WALS、D-PLACE、Glottolog，种子 0 | 14 组对应，5,198 条逐社会决定，含未配记录 |
| 地理 Area | `geographic-areas-v2` | Grambank、WALS、D-PLACE、AUTOTYP，种子 0 | 10,782 个对象，3,041 个原参照点 |
| 谱系参照 | `language-references-v1` | 全部六库，EDGE 树 `STATE_0` | 10,782 个对象，3,936 个参照，6,636 个原叶匹配记录 |

**打开读库。** 各来源预处理程序把[来源专属格式](../research_data/source_catalog.py)同时写入 SQLite 的 `metadata.format` 与 `prepared/manifest.json`。读取器核对文件内部的格式、归档摘要和提交或版本。所有来源在打开和计算快照摘要时都必须有明确的库内格式。缺少格式时请用当前预处理程序重建。归档 SHA-256 与提交或版本用于核对来源，不能代替格式声明。身份不明、格式不支持、锁定归档与版本相互矛盾或请求来源不符时停止读取。三类关联各自在 SQLite 的 `metadata` 中记录格式、输入来源及规则。普通读取无需扫描全库。

**核对科学身份。** [`prepared_digest`](../research_data/snapshot.py) 的第二版摘要覆盖预处理元数据、所有实体数据表及来源目录声明的 SQL 视图。实体表按 `rowid` 读取，视图按与读取器相同的 `_source_row` 顺序核对字段和值。视图若改写了语言编号或筛掉了数据集，摘要随之改变。进程按文件路径和文件状态缓存结果，计算期间文件改变会报错。工作台据九份摘要生成底本标识，摘要算法换版后需重新核对依赖原标识的冻结结果。

**重新安装。** 可在新目录用 `python -m research_data.preprocessing.prepare_public_data <新目录> --archive-cache <原安装目录>/databases` 校验并重建。用 `RESEARCH_DATA_ROOT=<安装目录> python -m pytest -ra tests/test_snapshot.py` 在数据包目录核对来源清单、关联输入和错装保护。缺少整套准备库时该项实装核对会跳过。三个测量来源的 `discovery.sqlite` 单独核对所依赖的数据库文件字节。科学内容相同的重建库仍可能有不同的文件指纹，需配套生成发现资料和消费者检索索引。

## 对象与谱系引用

[Glottolog](glottolog.md)提供语言和方言的分类关系。[EDGE](edge.md)提供有根树及数值枝长。分类参照和计算参照分别读取。来源对象以主要 Glottocode 匹配，D-PLACE 的多个附加语言码保留在原社会记录上。分析资格、更换参照和无叶对象的处理见[对象与谱系规则](language-references.md)。

## 地理坐标与 Area

来源坐标和原有 Area 均可回读。需要补充 Area 时，使用最近 AUTOTYP 参照点自身的 Area。距离完全相同时按固定种子与坐标选点，同一坐标的对象得到一致结果。缺少坐标时保留未赋值状态。单个对象可回读所用参照点。[地理补充](geographic-areas.md)

## 语言—社会配对

配对以社会记录为起点，首先核对语言码，再按分类关系、位置及确定的并列规则选择语言。一种语言可对应多个社会。社会集保持来源记录的身份，dataset 内的观察复用这些配对。一次研究要比较的变量及其共同有值的样本由消费者确定。[配对规则](language-society.md)

## 面向消费者的读取

Python 入口为 `open_database()`。工具 `data_catalog`、`data_describe`、`data_read` 和命令行共用来源及关联读者。概览说明覆盖范围，明细可取得原对象、观察、编码、候选参照与完整子树。[参数、返回与导出](agent-interface.md)

[变量发现资料](measurement-discovery.md)保存定义、编码、原文分节及测量与文档的关联，支持取得一项测量的完整来源包。编码模型、向量索引、排序以及某次研究的采用由消费者维护。[Grammosaic 的使用方式](../../grammosaic/docs/system-design/research-framework.md#研究应用与三个科研基础项目)
