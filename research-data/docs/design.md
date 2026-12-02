# 科研数据基础设计

来源、关联与研究采用使用不同的记录单位。来源记录保留数据库发布时的对象、原值、编码和观察关系。关联资源把两个已知对象连接起来，给出可复用的对应及其依据。使用者在自己的研究中决定采用哪些测量、怎样编码和比较。[消费指南](consumption.md)

## 来源与预处理

六个来源各自维护 `databases/<source>/original/` 下的固定快照和 `prepared/` 下的读库。来源的观察单位决定长表中的一行代表什么。便利宽表保留重复观察的情况，只有在值的归属清楚时才能直接组成分析行。[D-PLACE](dplace.md)按 dataset 保留观察及社会集，[Grambank](grambank.md)按来源对象保存测量，[WALS](wals.md)区分被观察语言和分类背景节点。同章变量可关联同一份 WALS 章节。[AUTOTYP](autotyp.md)提供 Register、地理参照点及 Area 定义。

## 对象与谱系引用

[Glottolog](glottolog.md)提供语言和方言的分类关系。[EDGE](edge.md)提供有根树及数值枝长。分类参照和计算参照分别读取。来源对象以主要 Glottocode 匹配，D-PLACE 的多个附加语言码保留在原社会记录上。分析资格、更换参照和无叶对象的处理见[对象与谱系规则](language-references.md)。

## 地理坐标与 Area

来源坐标和原有 Area 均可回读。需要补充 Area 时，使用最近 AUTOTYP 参照点自身的 Area。距离完全相同时按固定种子与坐标选点，同一坐标的对象得到一致结果。缺少坐标时保留未赋值状态。单个对象可回读所用参照点。[地理补充](geographic-areas.md)

## 语言—社会配对

配对以社会记录为起点，首先核对语言码，再按分类关系、位置及确定的并列规则选择语言。一种语言可对应多个社会。社会集保持来源记录的身份，dataset 内的观察复用这些配对。一次研究要比较的变量及其共同有值的样本由消费者确定。[配对规则](language-society.md)

## 面向消费者的读取

Python 入口为 `open_database()`。工具 `data_catalog`、`data_describe`、`data_read` 和命令行共用来源及关联读者。概览说明覆盖范围，明细可取得原对象、观察、编码、候选参照与完整子树。[参数、返回与导出](agent-interface.md)

[变量发现资料](measurement-discovery.md)保存定义、编码、原文分节及测量与文档的关联，支持取得一项测量的完整来源包。编码模型、向量索引、排序以及某次研究的采用由消费者维护。[Grammosaic 的使用方式](../../grammosaic/docs/technical-manual/research-framework.md#研究应用与三个科研基础项目)
