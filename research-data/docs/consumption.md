# 从来源观察到分析资料

以下示例使用[固定快照](../README.md#安装与读取)。先将 `RESEARCH_DATA_ROOT` 指向完整的公开资料安装。

## 取用顺序

1. 用 `data_catalog` 找到变量，用 `data_describe` 读取定义、编码、dataset 和实际覆盖的社会集。
2. 分别读取语言和社会观察。`long` 保留观察身份、来源缺失标记；`wide` 提供按原对象展开的便利表。重复观察需要消费者明确处理。
3. 从 `language-society` 选择语言来源与社会集对应的 profile，读取逐社会决定及原对象目录。
4. 用带来源前缀的对象 ID 连接观察、配对、`geographic-areas` 和 `language-references`。保留未配、无观察和来源缺失的区别。
5. 按本次变量的实际取值确定消费者需要的记录范围。模型的重编码、权重及缺失处理在消费者侧决定。
6. 读取所需 reference_id 的补充谱系资料，导出分析表及相关定义。工具支持 JSONL／CSV，开放代码可直接组装。

这条路线是独立功能的组合示例，消费者可以只使用其中一部分。

## 回读一条观察

需要核查原码、条件或引文时，向 [snapshot_observation](../research_data/observation_context.py) 传入保存的来源版本（`snapshot_commit`）、观察 ID 和原表行号。版本、ID 或行号对不上时返回 `None`。没有保存行号时可省略 `ordinal`。批量统计仍使用长表。

```python
from research_data.observation_context import snapshot_observation

detail = snapshot_observation(root, "wals", version, "39A-abi", ordinal=104)
```

`observation`、`variable`、`code` 和 `language` 或 `society` 保留原字段及各表自己的 `_source_row`。缺少代码记录时仍可核对 `observation.value_raw`。Grambank 的 `coders` 给出编码人，`variable.description` 保留编码步骤。D-PLACE 的 `dataset` 给出测量出处，具体观察的子群和年份见 `observation.sub_case`、`observation.year`。

WALS 的 `chapter` 给出编者及章节引文。变量说明留空时，可用同版读取器的 `reader.chapter(detail["chapter"]["chapter_id"])` 查阅整章定义。`examples` 按观察引用顺序列出数据库例句。上例的两个例句是 `igt-3399` 和 `igt-3400`，该观察的 `source_citations` 记为 `Najlis-1966[53-56]`。仅凭这条引文无法把每个例句定位到原书某一页。书目键、页码与例号均按来源记录理解，是否查到原文及观察是否独立需另行核实。

同一套 CLDF 书目中，检查训练组与留出组是否共用著作时，可用 `research_data.citations.cited_works(cell)` 读取原始 `Source` 单元格或已拆开的引文列表。`work[12];work[45]` 只计一本 `work`，仍可用 `citation_strings(cell)` 保留两处页码。空表明出处未知。跨书目先核实两边的键是否指向同一著作，同一本书也可能记录多份独立调查。

## 连接身份

| 资料 | 来源读取中的身份 | 关联资源中的对象 ID |
|---|---|---|
| Grambank | language_id，例如 nama1264 | grambank:nama1264 |
| WALS | language_id，例如 eng | wals:eng |
| D-PLACE | society_collection_id 与 society_id | dplace:dplace-dataset-ea:Aa3 |

`dataset_id` 表示测量来源，`society_collection_id` 表示被编码的社会目录。BirdRichness 来自 Jenkins dataset，但其 EA 观察沿 EA 社会记录连接；不能构造 `dplace:dplace-dataset-jenkins:<社会ID>` 代替原对象身份。

使用来源 ID 连接实际观察，Glottocode 用于分类和对应。同码来源对象仍是不同记录，不能用 Glottocode 替代原观察对象的连接键。已有配对目录同时提供 `object_id` 与 `source_id`，消费者也可直接使用该映射。

在 [语言与社会配对读取器](../research_data/linking/language_society.py)中，用 `profiles()` 浏览可用组合。已知语言来源及社会集时，`profile_for(language_source, collection_id)` 返回唯一对应的配置，找不到或不唯一时抛出 `ValueError`。读取既有候选时直接取 `distance_km`。核对其它地点时，`pairing_point` 按纬度、经度顺序读取角度值，`pairing_distance_km` 使用配对库的地球半径计算球面距离，单位为千米。缺少有效坐标时返回 `None`。两个地点相距近并不自动产生新的配对。

下面按 GB059 和 EA066 各读一个变量。只在每个来源对象至多有一条观察时按对象建索引。遇到重复先回到长表查看时期、子群和观察 ID，避免后读的记录覆盖前一条。

```python
from research_data.access import open_database
from research_data.linking.language_society import open_language_society

def by_object(rows, key):
    result = {}
    for row in rows:
        identity = key(row)
        if identity in result:
            raise ValueError(f"请先核对 {identity} 的多条观察")
        result[identity] = row
    return result

ea = "dplace-dataset-ea"
with open_database("grambank") as gb, open_database("dplace") as dp:
    y = by_object(gb.observations(variable_ids=["GB059"]),
                  lambda r: "grambank:" + r["language_id"])
    x = by_object(dp.observations(variable_ids=["EA066"], collection_ids=[ea]),
                  lambda r: f"dplace:{ea}:" + r["society_id"])
with open_language_society() as links:
    pairs = links.matches(links.profile_for("grambank", ea)["profile_id"])

joined = [(p, y.get(p["language_object_id"]), x.get(p["society_object_id"])) for p in pairs]
complete = [(p, a, b) for p, a, b in joined
            if a is not None and b is not None and not a["source_missing"] and not b["source_missing"]]
print(len(joined), sum(p["state"] == "matched" for p in pairs))
print(len(complete), len({a["observation_id"] for _, a, _ in complete}))
```

这里保留 1,291 条社会决定，其中 802 条获配。两项都有来源非缺失值的 611 个配对只用到 507 条不同的 GB059 观察。按配对等权时，同一语言观察会随社会重复贡献。若目标是语言分布，应另行确定每个语言对象的贡献。缩小材料范围时保留原配对指向，范围外的对象不因此进入所选总体。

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

复核当前接口时，可分别运行[配对读取与导出测试](../tests/test_pairing_tools.py)和[真实来源定义核查](../tests/test_discovery_real.py)。表中的样本数对应本节所用的数据与筛选条件，接口测试不验证研究助手会自主采用哪些条件。
