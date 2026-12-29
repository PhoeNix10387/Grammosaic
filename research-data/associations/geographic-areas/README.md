# 地理 Area 补充

从 AUTOTYP 原参照点为来源对象补充 Area，最近点直接提供自己的 Area，完全等距时随机选点。源坐标、已有 Area 和对象身份保持原样。

实现位于 `research_data/linking/geographic_areas.py`，生成资料位于[数据根](../../README.md#安装与读取)下的 `associations/geographic-areas/prepared/data.sqlite`。提供 Python 只读查询及 Agent／CLI 关联资源 `geographic-areas`。Grammosaic 通过对象键读取坐标与 Area 赋值，在语言与社会配对中分别保留两端的地理信息。

规则、数据规模及使用方法见[地理坐标与 Area 补充](../../docs/geographic-areas.md)。
