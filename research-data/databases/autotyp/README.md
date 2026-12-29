# AUTOTYP

本目录现提供 Register 与 Area 定义，不提供各主题测量。

已从本地真实来源快照 `a8f294f4810ed882ae6dbffa4e5490e3bafa041e` 生成 `prepared/data.sqlite` 与 `prepared/manifest.json`。原文件已归入[数据根](../../README.md#安装与读取)下的 `databases/autotyp/original/snapshot-a8f294f4810e/`，内容未改变。来源为 [AUTOTYP 官方仓库](https://github.com/autotyp/autotyp-data)，许可 CC-BY-4.0。

准备表包含 3,054 条完整 Register 原记录、24 条 Area 定义及按来源 LID 读取属性的语言视图。提供 3,041 个具有 Area 和完整来源坐标的参照对象；相同 Glottocode 或相同坐标均不合并。这里没有计算跨来源语言关联或地理归属。

Python 使用 `research_data.autotyp.AutotypReader`；完整结构、原值读取、来源标识和重新生成步骤见[说明文档](../../docs/autotyp.md)。
