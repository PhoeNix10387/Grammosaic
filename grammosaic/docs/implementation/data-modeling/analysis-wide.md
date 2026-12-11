# 有效 Y 单宽表

当前唯一研究准备格式为 `analysis-wide-preparation-v1`：所选 Y 的源实质且非空语言记录，
向完整目录中已经冻结配对的社会作左连接。Y 保留原 Code_ID，模型阶段另定0／1。
原社会未配到语言，或配到没有有效 Y 的语言时，不进入宽表；它们仍在离线目录。
没有配对社会的有效 Y 语言保留一行，不能用内连接删除这部分纳入总体。

## 保存内容与行单位

准备保存 `wide.csv`、少量 `preparation.json` 元数据和 manifest；没有重复行数据 JSON、多表包或逐观察 context。
源库、[变量卡片](../../system-design/materials-and-measurement.md#来源测量及其观察单位)与[完整目录](../../system-design/sample-and-analysis.md#准备宽表与冻结输入)仍是共享固定资源。

| 物理列 | 含义 |
|---|---|
| `row_id`、`language_id`、`language_name` | 展开行与原语言身份，同码不合并 |
| Y变量ID | 源有效的原 Code_ID |
| `society_id`、`society_name` | 原固定配对，没有社会时为空 |
| 各X变量ID及 `__status` | 类别原 Code_ID／连续原值，和权威值状态 |
| `family_root`、`phylogeny_reference` | 原目录分类根与采用的数值谱系参照 |
| `language_latitude/longitude` | 语言采用位置 |
| `society_latitude/longitude`、`society_area` | 社会采用位置与地区 |

页面和 CSV 导出还从冻结上下文读取 `phylogeny_reference_kind` 和 `phylogeny_match_kind`，分别表示数值参照类型和语言采用参照的方式。

同语言多社会产生多行。同单位多原观察保留组合展开，并在 header 的 `multiple_observations` 记录冲突对象，
模型支持检查拒绝未解决多观察，不能挑首条或合并相同值。
元数据保存变量引用／声明类型／单位、固定源身份与字节、集合、目录／配对身份、列类型和有效 Y 语言数。
单元格位置不是原数据库完整观察记录；原 payload 与完整码本仍按源资源读取。

物理 CSV 使用有类型的标量编码：null 为 `\N`，原空字符串仍为空，反斜杠开头的字符串增加一个反斜杠转义；
boolean、integer、number 与 string 按 schema 解码，0、false、0.0 不混同。导出或界面不把转义符当科学含义。

## 准备与读取入口

```python
from grammosaic.data.samples.analysis_wide import prepare_analysis_wide, write_analysis_wide
from grammosaic.data.samples.analysis_wide_reader import AnalysisWideReader, WideQuery
from grammosaic.data.samples.frozen_review_types import GroupScope

header, table = prepare_analysis_wide(
    data_root, variable_ids, response_variable_id=y_id,
    society_collection_id=collection_id, catalog=catalog_reader,
    read_assets=public_reader, stop_requested=callback,
)
write_analysis_wide(header, table, new_directory, stop_requested=callback)

reader = AnalysisWideReader.open(
    directory, catalog_path, expected_preparation_id=preparation_id, data_root=data_root,
)
query = WideQuery(variable_ids=None, scope=GroupScope())
reader.schema()
reader.options(variable_ids)
reader.summary(query)
reader.availability(query)
reader.page(query, offset=0, limit=50)
reader.export_csv(query)
```

准备要求已有完整目录与当前冻结 matching profile；可由 `read_assets` 提供，或显式传
`frozen_matching=(population, matching)`。不按当前观察重新建目录或选择配对。
源版本／字节、集合、规则或采用位置不符，以及缺 profile 均明确失败。数据集暂停过滤已删除，实际缺少安装配对仍按缺项处理。
`FrozenPreparationReader.open` 也只打开这一格式，不分派旧准备。

`WideQuery.variable_ids=None` 选择全部准备变量，`[]` 只看 Y；未列 Y 时自动加入原 Y。
`scope` 使用原家族根与社会 Area；null 为全范围，[] 为空，未知／重复变量与未知组拒绝。
临时变量子集和范围只影响查看与共同可用性，不改变配对、分析规格或已保存结果。
分页 offset 非负、limit 为1–500；行数、按 language_id 去重的语言数与按 society_id 去重的社会数分别表达。

`summary` 的 Y 覆盖按语言，X 边际覆盖按已配对社会，joint_patterns 按不同语言—社会配对。
family_languages 按语言，area_societies 按社会；跨地区语言可能重复出现。
`reference_languages` 是临时组过滤之前的有效 Y 分母。当前 `summary(query)` 不接受模型规格；
其 `sample_languages`、`sample_pairs`、`mixed_languages` 保持 null，实际估计样本须经模型支持检查。

## 值状态与可用性

原 X 状态为 `usable`、`no_pair`、`no_observation`、`null_value`、`empty_value` 及源语义
`source_missing`／`unknown`／`not_applicable`／`uncertain`／`mixed`／`undetermined`。
没有配对不能标成源缺失；源有效0仍是可用值，Grambank没有独立 NA 码，不能从 ? 或0推断 NA。
当前紧凑宽表对不可用单元格保存空值和状态，不保存该不可用观察的原始码全文。

如需判断另一项测量能否为缺值单位提供信息，可在开放计算中读取含候选及排除记录的冻结样本或原材料。先按研究的观测单位和已确认配对对齐，明确目标测量已观测和适用但缺值的两组单位。统计包的 `auxiliary_coverage` 分别计算每个辅助变量在两组中的可用数，同时保留两个分母。完整共同样本仅含入选成员，单独使用会漏掉第二组。遮盖已知值的预测检验和多重插补可由开放计算单独执行，所得情景保存在计算产物中。[统计包的样本与缺失接口](../../../../research-methods/docs/measurements.md#sample-selection-and-missing-data)

`review_value_availability(reader, query=None)` 返回 `variable-value-availability-v1`，
也可用 `reader.availability(query)`，直接入口位于 `grammosaic.data.samples.value_availability`。它在分页前计算整个当前范围：

| 字段／虚拟列 | 用途 |
|---|---|
| `pairs[].cells[vid].status/usable`／`vid__usable` | 逐单元格权威状态及可用标记；多原观察为 `multiple_original_observations`、usable=null |
| `Y__status`、原 `X__status` | Y状态为usable，X原状态保留，不用“非空”代替源语义 |
| `pairs[].common_usable`／`__common_usable` | 同一配对上本次Y与所选X是否共同可用 |
| `pairs[].contribution_eligible`／`__contribution_eligible` | 共同值与必要社会位置／语言谱系条件；结构未知时null |
| `languages[].eligible/inclusion`／`__language_eligible`、`__language_inclusion` | 语言是否有可用社会，以及 retained／mixed／lost／unknown／not_applicable |
| `pairs[].reasons`、`variables[].code_availability` | 不可用／未配对／目录未知原因和原码语义图例 |

语言层X按对应原语言读取；所有社会层X必须在同一个固定社会共同可用，不能把不同社会提供的不同X拼成一条完整贡献。没有社会项时不要求社会记录。
语言 retained 是全部配对社会可用，mixed 是仅部分可用，lost 是无可用社会，unknown 保留未确定社会。
没有X时只作Y查看，共同贡献／模型纳入为null、inclusion为not_applicable。
页面虚拟列与 `schema.stored_columns` 区分，读取不会改写物理 CSV、manifest 或准备 ID。

`estimation_checked=false`：这些是资料候选完整性，不替代二值 Y 映射、X分析表示与代码纳入、连续尺度、
先验、设计秩和实际估计检查，也不证明没有选择偏倚。界面与助手消费返回值，不从代码名或页内行重算。

<a id="classification"></a>

## Glottolog 分类拓扑

`read_classification_topology(reader, query=None, *, language_ids=None)` 位于
`grammosaic.data.samples.classification_topology`，由调用方直接导入；
`reader.classification_topology(...)` 返回相同的 `glottolog-classification-topology-v1`。
正式准备将所用 Glottolog 节点及祖先路径写入 context.json。分类视图读取这份冻结上下文，按所选语言返回祖先闭包。返回值中的 glottolog_table_content_id 标识冻结的节点集合。模型 BM 则从同一准备的 EDGE 谱系引用读取枝长。

`workspace.plan.read` 的 `preparation.reads` 给出已保存单项宽表的列说明、覆盖计数和行读取入口。未编译方案也可读取宽表。共同观察冻结工作则用 `workspace.plan.freeze_observations` 返回的组作业 `preparation.id` 查询 `workspace.plan.frozen_observations`。已编译的数值规格另有 `analysis.plan` 和原版本的 `analysis.support`。

`data.connections` 的 `kind=edge_matches` 按确切 Glottocode 查看当前已安装来源中直接对应的原始 EDGE 叶。`data.wide_summary` 的 `phylogeny_coverage` 读取原准备在查询范围内的谱系覆盖。`by_reference_kind`、`by_match_kind` 和 `tree_languages` 按具有有效 Y 的不同语言计数，`distinct_reference_ids_by_kind` 按实际采用的不同参照 ID 计数。树上覆盖 `tree_languages` 是采用 `exact_leaf` 原始叶或 `grafted_leaf` 嫁接叶的语言总数。采用 `parent_language_reference` 的方言与父语言共享参照及其模型效应，仍以实际采用的原始叶、嫁接叶、组或独立参照计入类型统计。`data.wide_page` 和原宽表 CSV 提供逐行 `phylogeny_reference` 值。用这些值查已安装的参照路径时，应先核对来源身份。组内同一参照共享一个单位方差的效应。独立参照各自使用一个单位方差的效应。组和独立参照与不同参照的协方差为零，无 EDGE 枝长。

树上参照使用冻结的 EDGE 全局根和枝长，嫁接叶使用保存的挂接路径和合成末端枝。BM 为每条正长度枝分配独立增量，载荷为枝长除以该参照根路径总长后的平方根。树上两参照的协方差是共同根路径长度除以两根路径长度的几何平均值，对角方差为一。预测检查用同一基底计算树上语言的平方距离，继承数和嫁接数可重叠。共同路径协方差的依据见 [Felsenstein 1985](https://www.vanderbilt.edu/evolution/wp-content/uploads/sites/295/2022/10/Felsenstein-1985.pdf) 和 [Freckleton 2012](https://besjournals.onlinelibrary.wiley.com/doi/10.1111/j.2041-210X.2012.00220.x)。

`nodes` 提供稳定 `glottolog:<原码>` ID、parent_id、name、level与ancestor_only，`edges` 只给真实直接父子边。
`languages` 按原 language_id／object_key 连接节点，同码不同原记录分别保留。
状态为 mapped、missing_glottocode、node_not_found、incomplete_path；未知成员不删，缺失祖先不跨越重连。
`display_root_ids` 是当前森林显示起点，缺失祖先形成的片段起点不等于真实家族根。

沿同一 WideQuery 的语系／社会 Area 范围取语言；X缺值不改变分类位置。
`language_ids=None` 为当前全部、[] 为空，其余是与当前范围取交集；重复或原宽表外 ID 拒绝。
只返回所选节点与必要祖先，不带未选后代、无关家族或合成总根。
语言记录可能对应 language、dialect 或内部节点，不能强制画成叶。
目录祖先路径与原节点不一致时失败；真实缺失保留未知。
此树没有历史枝长，区别于模型 BM 数值树和完整现实语言总体。
