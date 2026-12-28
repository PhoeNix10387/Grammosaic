# Glottolog 分类资料

## 原始资料与边界

本库采用 [Glottolog v5.4](https://doi.org/10.5281/zenodo.24100665) 的[正式发布提交](https://github.com/glottolog/glottolog/tree/03d53ffb4fb14b135bc2f4001b001232a1a417ed)。原件位于数据根下的 `databases/glottolog/original/snapshot-03d53ffb4fb1/upstream`。来源版本、提交与归档校验值见[公开来源清单](../research_data/preprocessing/public_sources.json)。

读取所有 `languoids/tree/**/md.ini`，完整保留 family、language、dialect 及来源的特殊分组。父子关系取自目录层级。分类边没有数值枝长，不能把两节点间的边数直接当作分化时间。其他数据库的语言标识如何对应到这些节点，见[谱系参照](language-references.md)。

## 产物

`databases/glottolog/prepared/data.sqlite` 提供 `nodes` 与 `edges`，`manifest.json` 提供数量、层级及来源提交。`nodes` 的 Glottocode 是主键；名称、层级、经纬度直接取自 core 节，缺失坐标保持缺失；`parent_id`、`root_id`、`depth` 和根到父节点的 `ancestors` 由原始目录推得。`edges` 每行是一个父子关系。完整 INI 节保存在 `sections`，`source_text` 保留原始文本（包括换行），`source_path` 与 `sha256` 可逐条核验。坐标不作插值或地理补充。发布资料中其他文件继续通过记录的原始资料位置访问。

v5.4 包含 27,275 个节点（8,623 language、13,773 dialect、4,879 family）、26,847 条边和 428 个根节点。family 包括各层级分类节点。根节点中 245 个标为 family，183 个标为 language，因此两项计数都不能直接作为一项研究的语系数。

## Python 读取

```python
from research_data.access import open_database

with open_database("glottolog") as data:
    overview = data.catalog()
    english = data.node('stan1293')
    languages = list(data.nodes(level='language'))
    ancestors = data.ancestors('stan1293')
    berber = data.subtree('berb1260')
```

`nodes()` 默认包含全部层级，可指定 `glottocodes`、`level`、`parent_id` 或列选择；`roots()` 和 `children(code)` 方便浏览。`ancestors(code)` 返回根到父节点的有序记录。`subtree(code)` 返回节点、边与祖先标识，默认保留祖先使结果具有分类上下文；`include_ancestors=False` 仅返回所选节点及后代，记录自身的原始父节点和祖先字段仍保持原值。未知节点报错。通用 `table()` 可读取原始存储字段，`raw=True` 返回 JSON／数值转换前文本。

子树结果的 `root_id` 表示实际返回图的根，`selected_root_id` 表示查询指定的节点，`source_root_id` 表示原分类的全树根。以 `berb1260` 为例，保留祖先时返回图从 `afro1255` 开始，去掉祖先时从 `berb1260` 开始。两种读法下来源根都是 `afro1255`。

`GlottologReader.iso_identifiers()` 提供当前快照中直接登记的 Glottocode 与 ISO 639-3 对应，来源为节点的 core.iso639-3。未登记的节点没有返回项。

## 构建与核验

`research_data.preprocessing.glottolog.prepare(upstream, output)` 在临时目录生成读取库并核对父子引用，拒绝覆盖已有产物。设置 `RESEARCH_DATA_ROOT` 指向包含 `databases/` 的安装根，或将 `RESEARCH_DATA_GLOTTOLOG_SOURCE` 指向原件的 `upstream/`，在数据项目目录运行 `python -m pytest -q -ra tests/test_glottolog.py`。真实快照测试在隔离目录重建读取库，逐条核对原始文本、标识、祖先及父子关系。未提供来源时仅运行小型隔离样本。
