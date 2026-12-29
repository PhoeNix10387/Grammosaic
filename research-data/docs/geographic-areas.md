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

v2 先用双精度距离找出距最小值相差 1 米以内的供点，再对有竞争的供点用原始十进制经纬度重算半正矢。在 60 位有效数字下比较半正矢最小值，只保留相等者。1 米是数值复核范围，不是并列阈值。经线或纬线对称的供点不再因先转弧度再相减而丢失。返回的公里数为近似值，不能用显示精度判断等距。

预处理显式指定随机种子。种子与规范化坐标共同确定等距抽选，使需要补充的相同坐标在不同对象、不同目标子集和读取顺序下使用同一选择。对于有效坐标，计算距离和抽选时将反子午线的 ±180° 统一为 −180°，南北极的经度统一为 0°。来源对象和参照点仍保留各自的原经度，重合的参照点按 LID 分别参加抽选。

AUTOTYP 已有的原标签仍保持原值，原资料中的同坐标不同标签继续存在。选中的参照点、距离及等距数量保存下来；日常读取不会重新抽取。等距明细按需读取。

没有坐标的对象保留未赋值状态，已有来源 Area 除外。不增加最大距离阈值；保存距离供消费者理解近邻补充的含义。由点位补充的 Area 代表本方法下的地区标签，不能据此推导行政或自然地理边界。

## 保存与读取

地理关联存于 `associations/geographic-areas/prepared/data.sqlite`。生成元数据记录来源版本、规则、随机种子和距离单位。读取器要求 v2 格式和相应等距规则。源准备库只读，已有输出拒绝覆盖。重新准备见[独立重建地理关联](#独立重建地理关联)。

核心行包含：

| 内容 | 字段 |
|---|---|
| 原对象 | `object_id`、`source`、`source_id`、`collection_id`、`name`、`glottocode` |
| 地点 | `latitude`、`longitude`、`coordinate_status` |
| Area | `source_area`、`area`、`assignment_method` |
| 补充依据 | `reference_id`、`distance_km`、`tie_count` |

`object_id` 与语言参照资源一致，例如 `grambank:aghu1254`、`wals:abe`、`dplace:dplace-dataset-sccs:SCCS1`。相同 Glottocode 不意味着相同地点或社会。

按[安装与读取](../README.md#安装与读取)指定数据根后，可直接读取关联库。

```python
from research_data.linking.geographic_areas import open_geographic_areas

with open_geographic_areas() as data:
    overview = data.summary()
    societies = list(data.objects(source='dplace', collection_ids=['dplace-dataset-sccs']))
    detail = data.assignment('dplace:dplace-dataset-sccs:SCCS1')
    definitions = data.areas()
```

`objects()` 可按来源、原对象 ID 和社会集选择。`reference_points()` 返回原参照点，可按 `reference_ids` 读取。`assignment()` 展开单个对象的选中参照点和全部等距候选。`reference_point` 和 `tied_reference_points` 中的每条记录都含相对当前对象的 `distance_km`。供点本身没有固定距离。概览仅返回计数，完整数据由程序取用。

## 独立重建地理关联

六个固定来源、三个测量发现索引、谱系及语言社会关联均已备好且保持不变时，可单独重建地理层。复制来源库能保留与发现索引一一对应的文件摘要。地理关联的规则或选点变化仍会改变整体资料身份，已有研究保留原绑定。

在仓库根执行。将 `data_source` 设为完整、只读的公开资料安装，将 `data_target` 设为尚不存在的独立绝对路径，放在源目录和工作台运行目录之外。下列命令连同来源原件一并复制，不沿用原地理库。

```bash
source grammosaic/scripts/dev/env.sh
data_source="$PWD/research-data"
data_target="$HOME/grammosaic-assets/public-area-rebuild"
python - "$data_source" "$data_target" <<'PY'
import shutil
import sys
from pathlib import Path
from research_data.linking.geographic_areas import prepare

source, target = (Path(arg).resolve() for arg in sys.argv[1:])
if target.is_relative_to(source):
    raise ValueError("Choose a destination outside the source installation")
target.mkdir(parents=True, exist_ok=False)
for part in ("databases", "associations/language-references", "associations/language-society"):
    shutil.copytree(source / part, target / part)
prepare(target, seed=0)
PY
```

准备成功后核对新目录内的来源、关联和等距候选。完整安装应实际执行快照测试，核查跳过项的原因。

```bash
(cd research-data && RESEARCH_DATA_ROOT="$data_target" python -m pytest -ra tests/test_snapshot.py tests/test_geographic_areas.py)
```

核对通过后，在使用这套资料的开发或构建环境中显式选择同一安装。下列设置仅作用于当前 shell 及后续子进程。正式服务仍按该版本发布时固定的目录读取。

```bash
export RESEARCH_DATA_ROOT="$data_target"
export GRAMMOSAIC_RESEARCH_DATA_ROOT="$data_target"
```

如需从锁定的原始归档重建全部资料，另选空路径运行 `python -m research_data.preprocessing.prepare_public_data /path/to/new-data --archive-cache "$data_source/databases"`。即使科学内容一致，重建后来源库的文件摘要也可能变化。应在[独立检索目录](../../grammosaic/docs/operations/commands.md#隔离开发环境)核对并按需重建工作台索引。

## 当前接合范围

独立预处理、Python 读取、Agent 三工具及 CLI 已接通。关联资源为 `geographic-areas`，具体签名和示例见[工具接口](agent-interface.md#地理坐标与-area-关联)。Grammosaic 已接入当前关联资产，保存研究及结果保持原绑定。这里生成的是基础地理补充资料，不涉及重新配对、模型计算或拟合。

## 当前真实资料与核对

已生成 `geographic-areas-v2`，本次种子为 `0`。共有 10,782 个来源对象，10,775 个有 Area；其中 3,044 个沿用 AUTOTYP 原标签，7,731 个按最近点补充。来源中的无坐标记录保留，没有用其他地点替代。

| 来源 | 原对象数 | 有 Area | 处理 |
|---|---:|---:|---|
| D-PLACE | 2,599 | 2,599 | 按各社会发布地点补充 |
| Grambank | 2,467 | 2,463 | 4 个缺坐标对象未赋值 |
| WALS | 2,662 | 2,662 | 语言对象全部有坐标 |
| AUTOTYP | 3,054 | 3,051 | 3,044 个原标签、7 个补充、3 个未赋值 |

这是基础属性覆盖数，研究实际纳入仍由所选观察与其他必要条件决定。AUTOTYP 有 6 条缺坐标，其中 3 条有原 Area，继续保留其标签。

隔离重建后，125 个目标遇到等距供点，其中 D-PLACE 56、Grambank 36、WALS 33。与旧版逐对象对照，补齐了 12 个目标的第二候选，种子 0 下有 5 个供点身份改变，地区标签均未改变。EA 的 Ie26 与 LID 848、2391 同经度，纬度各相差 0.17 度，两者距目标约 18.925 km，地区分别为 Interior New Guinea 和 N Coast New Guinea。此次选中 848。

[回归测试](../tests/test_geographic_areas.py)核对这 12 组原始坐标的对称性及供点身份，另以双精度下无法区分、原坐标确有差异的两个供点核对唯一最近点。
