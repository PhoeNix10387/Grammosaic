# 从来源观察到分析资料

2026-11-13 · 已用两条真实资料链完成端到端读取与组装。

## 取用顺序

1. 用 `data_catalog` 找到变量，用 `data_describe` 读取定义、编码、dataset 和实际覆盖的社会集。
2. 分别读取语言和社会观察。`long` 保留观察身份、来源缺失标记；`wide` 提供按原对象展开的便利表。重复观察需要消费者明确处理。
3. 从 `language-society` 选择语言来源与社会集对应的 profile，读取逐社会决定及原对象目录。
4. 用带来源前缀的对象 ID 连接观察、配对、`geographic-areas` 和 `language-references`。保留未配、无观察和来源缺失的区别。
5. 按本次变量的实际取值确定消费者需要的记录范围。模型的重编码、权重及缺失处理在消费者侧决定。
6. 读取所需 reference_id 的补充谱系资料，导出分析表及相关定义。工具支持 JSONL／CSV，开放代码可直接组装。

这条路线是独立功能的组合示例，消费者可以只使用其中一部分。

## 连接身份

| 资料 | 来源读取中的身份 | 关联资源中的对象 ID |
|---|---|---|
| Grambank | language_id，例如 nama1264 | grambank:nama1264 |
| WALS | language_id，例如 eng | wals:eng |
| D-PLACE | society_collection_id 与 society_id | dplace:dplace-dataset-ea:Aa3 |

`dataset_id` 表示测量来源，`society_collection_id` 表示被编码的社会目录。BirdRichness 来自 Jenkins dataset，但其 EA 观察沿 EA 社会记录连接；不能构造 `dplace:dplace-dataset-jenkins:<社会ID>` 代替原对象身份。

使用来源 ID 连接实际观察，Glottocode 用于分类和对应。同码来源对象仍是不同记录，不能用 Glottocode 替代原观察对象的连接键。已有配对目录同时提供 `object_id` 与 `source_id`，消费者也可直接使用该映射。

```python
# y_rows、x_rows 来自各来源的 long 读取。
# 组装前检查同一对象／变量是否存在多条观察；若存在，先明确取用方式。
y_by_object = {f"grambank:{row['language_id']}": row for row in y_rows}
x_by_object_variable = {
    (f"dplace:{row['society_collection_id']}:{row['society_id']}", row['variable_id']): row
    for row in x_rows
}

for pair in pairs:
    society_id = pair['society_object_id']
    language_id = pair['language_object_id']
    y = y_by_object.get(language_id)
    x = x_by_object_variable.get((society_id, 'EA066'))
    # 保留 pair 的状态；x/y 为 None 表示没有这项观察。
    # 有观察但 source_missing=1 则是来源声明的缺失。
```

## 缺失、地理和谱系的读法

**原文字与解码值。** 普通长表的 `value_raw` 仍遵循来源 schema 的 null 声明。例如 GB059 原表的 `?` 在普通读取中为 null，同时保留 `source_missing=1`；观察 ID 仍然存在。精确原文字用 `form="table", table="observations", raw=true` 读取。该入口的 filters 使用规范字段名 `observation_id` 等，字段与原 CSV 列名的映射可通过表定义查看。GB059 的 raw 宽表也能区分 `?` 与没有观察行的 null。

**可配不等于有值。** matched 只表示社会找到了语言，eligible 只表示对象符合关联规则。变量可能尚未编码或被来源标为缺失。研究所需的共同有值范围应从实际观察得出；配对也不应因某项变量缺值而重选。

**语言与社会各有地点。** 分别保留 `language_area`、`society_area` 和两端坐标。真实核查中 GB059 × EA066 的 611 条共同记录有 38 条两端 Area 不同，WALS 81A × SCCS72 的 100 条中有 4 条不同。这符合两侧原发布地点不同的情况，使用哪一侧地点由分析对象决定。

**参照不全是树叶。** reference_id 可以表示原 EDGE 叶、补枝、方言继承或无树效应组。读取 `phylogeny` 时同时保留 node 与 reference 记录。`group`／`independent` 没有数值枝长，模型消费者按相应方法使用，不能把它们误当成枝长零的叶或变量缺失。

## 真实核查结果

以下仅检查数据流及来源一致性，没有拟合或形成研究结论。

| 资料组合 | 原社会数 | 有固定语言对应 | 所选变量共同有值的社会记录 | 对应不同语言对象 |
|---|---:|---:|---:|---:|
| GB059 × EA066，EA | 1,291 | 802 | 611 | 507 |
| 再加入 BirdRichness，EA | 1,291 | 802 | 564 | 464 |
| WALS 81A × SCCS72，SCCS | 186 | 154 | 100 | 100 |

第一条链保留全部 1,291 条社会决定，附加两端身份、观察 ID、变量值、Area、分类根和谱系参照，再提供共同有值标记。另保存 1,460 个 GB059 有值但没有 EA 社会对应的合格语言对象，供语言侧描述使用。它们不应从仅含获配记录的表中被误判为“没有语言观察”。

507 个共同语言对象的谱系参照中，473 个使用原叶，23 个补枝，5 个使用无树语系组，6 个使用独立效应；补充树读取的 2,375 个节点保留完整父路径。WALS 的 100 个共同语言对象为 95 个原叶、3 个补枝和 2 个独立效应。

逐条与原发布 CSV 核对 2,387 条 GB059、1,376 条 WALS 81A、2,768 条 D-PLACE 观察，原对象、变量、编码及值均一致。来源 null 按原声明解码，raw 读取逐字保留。长表与宽表、配对与属性的连接一致，JSONL／CSV 已导出。九份源准备／关联库的大小与修改时间保持不变。

核查脚本、调用记录和产物位于 [消费核查目录](../../grammosaic/runtime/development/research-data-consumption-20261113/)。[Grambank 脚本](../../grammosaic/runtime/development/research-data-consumption-20261113/grambank/check.py)可传入新的消费者输出目录重跑；已有导出不会被覆盖。

本轮没有发现需要修改生产实现的阻断。补充了身份连接、原缺失文字和两端地理的取用说明。该次核查使用工具函数与代码消费者，验证范围不包含研究 Agent 的自主行为；Grammosaic 的后续应用接合已完成。
