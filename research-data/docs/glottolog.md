# Glottolog 分类资料

## 原始资料与边界

采用 `databases/glottolog/original/snapshot-8fdbc6f13473/upstream` 的固定快照（提交 `8fdbc6f1347328f0bdb3333f7cf8a6fffe586ced`，快照标记最近发行版 v5.3）。原件已归入本项目，内容未改写。读取所有 `languoids/tree/**/md.ini`，完整保留 family、language、dialect 及来源的特殊分组，不按研究需要筛选。目录表示分类关系；不能将此分类直接解释为具有数值枝长的进化树。此处不建立跨库对应、不更正来源。

## 产物

`databases/glottolog/prepared/data.sqlite` 提供 `nodes` 与 `edges`，`manifest.json` 提供数量、层级及来源提交。`nodes` 的 Glottocode 是主键；名称、层级、经纬度直接取自 core 节，缺失坐标保持缺失；`parent_id`、`root_id`、`depth` 和根到父节点的 `ancestors` 由原始目录推得。`edges` 每行是一个父子关系。完整 INI 节保存在 `sections`，`source_text` 保留原始文本（包括换行），`source_path` 与 `sha256` 可逐条核验。坐标不作插值或地理补充。发布资料中其他文件继续通过记录的原始资料位置访问。

当前快照包含 27,254 个节点（8,625 language、13,758 dialect、4,871 family）、26,827 条边和 427 个根节点。完整来源核验可设置 `RESEARCH_DATA_GLOTTOLOG_SOURCE` 为 upstream 路径，再运行 `python -m unittest discover -s tests -p test_glottolog.py`；默认仅运行小型隔离样本。

## Python 读取

```python
from research_data.glottolog import GlottologReader

with GlottologReader('databases/glottolog/prepared/data.sqlite') as data:
    overview = data.catalog()
    english = data.node('stan1293')
    languages = list(data.nodes(level='language'))
    ancestors = data.ancestors('stan1293')
    berber = data.subtree('berb1260')
```

`nodes()` 默认包含全部层级，可指定 `glottocodes`、`level`、`parent_id` 或列选择；`roots()` 和 `children(code)` 方便浏览。`ancestors(code)` 返回根到父节点的有序记录。`subtree(code)` 返回节点、边与祖先标识，默认保留祖先使结果具有分类上下文；`include_ancestors=False` 仅返回所选节点及后代，记录自身的原始父节点和祖先字段仍保持原值。未知节点报错。通用 `table()` 可读取原始存储字段，`raw=True` 返回 JSON／数值转换前文本。

预处理使用 `research_data.preprocessing.glottolog.prepare(upstream, output)`，拒绝覆盖已有产物，通过临时目录生成并验证父子引用后发布。测试在隔离目录逐条核验全部原始文本、标识、祖先与引用，也验证真实子树、根节点和非法父节点。

子树结果的 `root_id` 表示实际返回图的根，`selected_root_id` 表示查询指定的节点，`source_root_id` 表示原分类的全树根。包含祖先时三者可能不同，父子关系仍沿来源目录。

`GlottologReader.iso_identifiers()` 提供当前快照中直接登记的 Glottocode 与 ISO 639-3 对应，来源为节点的 core.iso639-3。未登记的节点没有返回项。
