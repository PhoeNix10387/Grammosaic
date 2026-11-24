# 地理坐标与 Area 补充

## 用途与边界

为来源对象提供可直接读取的坐标、Area 及赋值依据。对象仍以原数据库身份区分，D-PLACE 社会保留社会集身份。该资料独立于语言—社会配对、谱系参照和变量观察，也不决定某项研究的共同样本。

本批范围为 D-PLACE、Grambank、WALS 语言对象及 AUTOTYP Register。WALS 分类背景节点不作为语言对象。各源完整原值继续由来源读取器提供。Area 资源不因缺少 Glottocode 删除对象；消费者若需要谱系资格，可按共同的 `object_id` 读取语言参照资源。

## 坐标与来源 Area

- 使用各来源发布的 `latitude/longitude`。D-PLACE 的 `original_latitude/original_longitude` 仍可从原表读取，不混入本次坐标。
- 不以同码语言、父语言或谱系中点替换社会地点，也不将语言坐标与社会坐标混为一个位置。
- 经度、纬度为零是有效坐标。缺值、非有限值或超出经纬度范围的值有明确状态，原对象继续保留。
- AUTOTYP 自身已有的 Area 保留为 `source_area` 并直接采用，即使该记录缺坐标。其余需要补充的对象才进行最近点匹配。
- Grambank／WALS 的 `macroarea`、D-PLACE 的 `region` 与 AUTOTYP 的 Area 是不同字段，继续保留在来源中，不互相覆盖。

## 最近参照点方法

参照点来自 AUTOTYP Register 中同时具有有效经纬度与非空 Area 的原记录，逐 LID 保留。同码或同坐标不会合并。当前固定资料有 3,041 个参照点、2,996 个不同坐标；35 组重合点涉及 80 条记录。其中 `(33, 67)` 的 LID 2340、3243 分别标为 Greater Mesopotamia、Inner Asia，保留两条原记录。

距离采用球面大圆距离，沿用原 Area 方法的半径 6,378.388 km。找到距离最小的原参照点后，直接使用该点自己的 Area。完全等距时在等距记录间等概率选取一次，不再从供点 Glottocode 的其他 Area 中二次抽选。参照点和标签的关系在保存结果中可直接核对。

预处理显式指定随机种子。种子与规范化坐标共同确定等距抽选，使需要补充的相同坐标在不同对象、不同目标子集和读取顺序下使用同一选择。AUTOTYP 已有的原标签仍保持原值，原资料中的同坐标不同标签继续存在。选中的参照点、距离及等距数量保存下来；日常读取不会重新抽取。等距明细按需读取。

没有坐标的对象保留未赋值状态，已有来源 Area 除外。不增加最大距离阈值；保存距离供消费者理解近邻补充的含义。由点位补充的 Area 代表本方法下的地区标签，不能据此推导行政或自然地理边界。

## 保存与读取

生成位置：`associations/geographic-areas/prepared/data.sqlite`。源准备库只读，已有输出拒绝覆盖。生成元数据记录来源版本、规则、随机种子和距离单位。

核心行包含：

| 内容 | 字段 |
|---|---|
| 原对象 | `object_id`、`source`、`source_id`、`collection_id`、`name`、`glottocode` |
| 地点 | `latitude`、`longitude`、`coordinate_status` |
| Area | `source_area`、`area`、`assignment_method` |
| 补充依据 | `reference_id`、`distance_km`、`tie_count` |

`object_id` 与语言参照资源一致，例如 `grambank:aghu1254`、`wals:abe`、`dplace:dplace-dataset-sccs:SCCS1`。相同 Glottocode 不意味着相同地点或社会。

Python 接口：

```python
from research_data.linking.geographic_areas import prepare, open_geographic_areas

# 维护端一次生成；消费者直接读取已准备资料。
prepare('/path/to/research-data', seed=0)

with open_geographic_areas(root='/path/to/research-data') as data:
    overview = data.summary()
    societies = list(data.objects(source='dplace', collection_ids=['dplace-dataset-sccs']))
    detail = data.assignment('dplace:dplace-dataset-sccs:SCCS1')
    definitions = data.areas()
```

`objects()` 可按来源、原对象 ID 和社会集选择。`reference_points()` 返回原参照点，可按 `reference_ids` 读取。`assignment()` 展开单个对象的选中参照点和全部等距候选。概览仅返回计数，完整数据由程序取用。

## 当前接合范围

独立预处理、Python 读取、Agent 三工具及 CLI 已接通。关联资源为 `geographic-areas`，具体签名和示例见[工具接口](agent-interface.md#地理坐标与-area-关联)。Grammosaic 已接入当前关联资产，保存研究及结果保持原绑定。这里生成的是基础地理补充资料，不涉及重新配对、模型计算或拟合。

## 当前真实资料与核对

已生成 `geographic-areas-v1`，本次种子为 `0`。共有 10,782 个来源对象，10,775 个有 Area；其中 3,044 个沿用 AUTOTYP 原标签，7,731 个按最近点补充。来源中的无坐标记录保留，没有用其他地点替代。

| 来源 | 原对象数 | 有 Area | 处理 |
|---|---:|---:|---|
| D-PLACE | 2,599 | 2,599 | 按各社会发布地点补充 |
| Grambank | 2,467 | 2,463 | 4 个缺坐标对象未赋值 |
| WALS | 2,662 | 2,662 | 语言对象全部有坐标 |
| AUTOTYP | 3,054 | 3,051 | 3,044 个原标签、7 个补充、3 个未赋值 |

这是基础属性覆盖数，研究实际纳入仍由所选观察与其他必要条件决定。AUTOTYP 有 6 条缺坐标，其中 3 条有原 Area，继续保留其标签。

10 项定向测试通过，覆盖最近点自身标签、等距选择及输入顺序／目标子集稳定性、零坐标、缺失／非法坐标、无供点、来源原标签、对象身份、读取和输出不覆盖。真实核对逐一确认 10,782 个对象坐标与原读取一致，全部对象 ID 与谱系关联原对象集合一致；7,731 条补充值均等于所选参照点自身的 Area，同坐标补充结果一致。另对 16 个分散对象独立计算到全部原参照点的距离，核对最近值及等距明细。113 个目标遇到完全等距：D-PLACE 46、Grambank 36、WALS 31。四源准备库大小和修改时间保持不变。

本批没有调用研究模型、重新拟合、生成配对或启动服务。Python、Agent 工具与 CLI 均已可用。

工具接合验证：现有六源／谱系与地理工具及地理核心合计 86 项通过、2 项跳过。跳过项需要显式指定原始 D-PLACE／Grambank 快照，未重复生成源资料。本批新增 16 项工具检查覆盖分页接续、状态区分、按需明细、空结果结构、字段选择、错误参数、完整导出、源目录只读保护和 CLI 契约。真实工具全读与 Python 的 10,782 行一致，JSONL 全对象及 CSV 全部 3,041 参照点导出读回成功；概览约 4 KB，不含全量行。关联资产大小与修改时间保持不变，临时消费者导出已清除。
