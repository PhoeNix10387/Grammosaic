# AUTOTYP Register 与 Area

本轮仅整理语言登记与来源地理信息，不纳入 AUTOTYP 各主题测量、聚合变量或构式资料。原始快照来自 `autotyp/autotyp-data`，提交 `a8f294f4810ed882ae6dbffa4e5490e3bafa041e`（2023-06-02），许可 CC-BY-4.0。完整快照保存在 `databases/autotyp/original/`，来源内容未改写。

## 原始结构与对象身份

已直接检查 `data/csv/Register.csv`、`data/json/Register.json`、`metadata/Register.yaml` 及对应 `Definitions/Areas` 三份资料。Register 有 3,054 条记录、24 个字段；Areas 有 24 条定义、2 个字段。CSV 是准备表的依据，原 JSON 的数字和空值表现不同，不能用其覆盖 CSV 原单元格。原 YAML 全文存入表结构元数据，不依赖 YAML 解析器，也保留注释、字段说明与受控值说明。CSV、YAML 和可用 JSON 均记录 SHA-256。

来源 `LID` 是语言对象标识，以文本返回；同一 Glottocode 可以对应多个 LID，不能合并。来源明确语言对象可为方言或变体。实际有 2,829 个非空不同 Glottocode，登记数量不能解释为 Glottolog 语言数量。

## 准备库

| 表 | 内容 | 行数 |
|---|---|---:|
| `register` | 完整来源列及 `_source_row` | 3,054 |
| `areas` | 来源 `Area`、`Definition` 及 `_source_row` | 24 |
| `languages` | Register 的便利视图，按 LID 保留每个对象 | 3,054 |

`register` 和 `areas` 保留来源列名；`raw=True` 返回精确 CSV 文本，包括空字符串。普通读取将空字符串解为 `None`，其他来源字段维持文本。`_source_row` 从 1 开始，表示表头后的逻辑记录序号，不是多行 CSV 的物理行号。

`languages` 提供 `language_id`、`name`、`glottocode`、`iso639p3code`、`latitude`、`longitude`、`area`、`stock`、`continent`、`macrocontinent`。坐标普通读取为 `Decimal`；完整谱系层级、替代名、生活方式等字段可从 `register` 读取。原来源字段与便利字段的对应关系见 `schema('languages')` 的 `source_column`。

`prepared/data.sqlite` 是只读访问入口；`manifest.json` 保存格式、来源路径、提交、哈希、表结构及范围。格式为 `autotyp-register-prepared-v1`。

## Python 使用

按[安装与读取](../README.md#安装与读取)指定数据根后，可从任意目录读取。

```python
from research_data.access import open_database

with open_database('autotyp') as db:
    nama = list(db.languages(['199']))
    register = list(db.table('register', filters={'LID': '199'}, raw=True))
    area_definitions = db.areas()
    points = list(db.area_reference_points())
    register_documentation = db.schema('register')['source_metadata']['yaml_text']
```

`languages(language_ids=None, columns=None)` 按来源对象读取属性；`areas()` 返回原 Area 标签与定义；`area_reference_points()` 仅返回具有来源 Area 和完整经纬度的 Register 对象。本快照共 3,041 个参照点，保留重合坐标与不同 LID，零经纬度仍有效。该方法不计算中心点、最近点、边界或跨来源归属。其他来源的 Area 赋值由[独立地理关联层](geographic-areas.md)完成，来源读取继续返回原值。

## 重新生成与验证

先载入 Grammosaic 的 `scripts/dev/env.sh`，再调用：

```python
from research_data.preprocessing.autotyp import prepare
prepare('/path/to/snapshot/upstream', '/path/to/isolated/prepared')
```

也可传入包含 `upstream/` 的快照目录。预处理只读取本地来源，校验 LID 唯一及非空、CSV 字段数量和非空坐标范围。SQLite 先写临时文件，成功后替换目标。不会请求服务、调用模型或执行研究计算。

`tests/test_autotyp.py` 对真实完整来源逐行逐字段比较两表、检查 YAML 完整保存、只读模式与准备元数据，并用独立小样本验证共享 Glottocode 的两个 LID 及零坐标均保留。真实原件不在运行环境时，该项明确跳过；人工样本仍执行。验证命令为 `python -m pytest tests/test_autotyp.py -q`。
