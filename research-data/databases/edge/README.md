# EDGE 全球语言树

已从本地 `v2.0.0` [发布资产](https://github.com/rbouckaert/global-language-tree-pipeline/releases/tag/v2.0.0)生成 `prepared/data.sqlite` 和 `prepared/manifest.json`。原文件已归入[数据根](../../README.md#安装与读取)下的 `databases/edge/original/v2.0.0/`，内容未改变。

原 NEXUS 文件包含 `STATE_1` 与 `STATE_0` 两条来源树，均有 6,636 叶、13,271 节点。前者保留完整来源注释，后者无注释。两条记录不是后验树集合。完整来源文件原字节保存在准备库，根、枝长原文本、拓扑及 Translate 标签均保留。

Python 使用 `research_data.edge.EdgeReader`。显式选择树名取得完整拓扑，或选择叶 token 取得保留原全局根和完整祖先路径的子集；没有研究归一化或枝长合并。详见[读取与验证说明](../../docs/edge.md)。

许可与引用沿用原发布 provenance；源代码许可不能作为数据资产许可的依据。
