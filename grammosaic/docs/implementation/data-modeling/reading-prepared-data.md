# 读取来源资料与封存资料

当前来源读取使用[research-data](../../../../research-data/README.md)的规范库。`FoundationData` 打开六源，`FoundationCatalog` 提供 Grambank／WALS／D-PLACE 测量定义、代码本、原章节和检索投影。具体 Python 与 Agent 参数由[取用说明](../../../../research-data/docs/consumption.md)维护。

## 当前来源

默认根目录是相邻 `research-data`，可用 `research_data_root`配置。来源原值、缺失声明、重复观察和对象身份分别保留。普通类型读取与 raw 原文字均可取用，来源整理不替研究决定重编码、共同样本或模型支持。

`FoundationConnections`只读保存的语言—社会配对、Area、Glottolog 分类和 EDGE 参照。开放代码可独立导出原表、观察、匹配、属性和数值树，不要求先建模型。应用研究材料保存实际解释与范围，派生测量沿明确原对象锚点登记。

## 冻结研究

新正式准备保存完整测量采用与 `context/context.json`，模型输入固定最终成员及矩阵。冻结读取使用原文件及内容身份，不回读当前公共源来补齐解释。接口见[准备与读取](../app/preparations.md)。

`SourceDatabase`、`ReadAssets`和旧 catalog reader仅用于已保存的原格式。其 records／tables／cards／metadata 是旧存储布局，cards不再作为当前来源实体。旧源库位于 `runtime/data/retained-foundation/`，没有对应生产命令。

10 份现存旧准备可经显式 retained reader读取原 schema、分页、定位与 CSV；缺少采用信息不补造默认解释。6 组旧输入／结果保留原 JSON 与 manifest 下载。此途径不把旧数值变成新模型结果，也不支持自动继续拟合。
