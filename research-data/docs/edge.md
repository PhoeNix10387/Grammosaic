# EDGE 全球语言树

本轮整理本地 `v2.0.0` 发布资产 `global-language-summary-tree-relabelled_cartoonised.tree.gz` 解压后的 `summary.tree`。读取范围是来源已发布的汇总树文件，不是完整后验树样本，也不加入环境资料、研究归一化、枝长重标或 BM 处理。原始资产及其来源记录保存在 `databases/edge/original/`。

## 真实来源检查

原文件包含两条 TREE 命令。

| 来源树名 | 节点 | 枝 | 叶 | 带注释节点 |
|---|---:|---:|---:|---:|
| `STATE_1` | 13,271 | 13,270 | 6,636 | 13,271 |
| `STATE_0` | 13,271 | 13,270 | 6,636 | 0 |

用 `EdgeReader.tree(tree_id, language_ids=...)` 选择原始叶标签，或者用 `node_ids=...` 读取指定原始节点到全局根的路径。后者也可选内部节点，用于保留新增语言所连接的祖先。祖先的旁支不会随之纳入。只有群组或未定位的独立语言时，空节点集合得到空拓扑，不会误读完整树。两种选择均保留来源顺序、原始枝长和中间祖先。

两条树均完整保留，调用者必须明确选择树名。这两个发布记录不能当作独立后验抽样集合。根保留原始全局根；原文件根标签为空，不凭空加入科学名称。准备库只给节点分配稳定位置标识，如 `STATE_1:1`。

Translate 的数字 token 是来源叶身份，文本保存；叶标签包括 Glottocode、语言名及来源分类后缀。完整标签原样返回，`glottocode` 便利属性只取首个下划线之前的来源标识，不据此合并对象。Translate 中部分标签含未加引号的圆括号，违反标准 NEXUS 标签语法。预处理使用严格限定于该来源结构的适配：要求每行一条数字 token／标签，对标签加标准引号后交由 `commonnexus` 和 `newick` 解析。引号内转义单引号；原文本完全另存，不修改拓扑或注释。

## 准备结构

| 表 | 内容 |
|---|---|
| `trees` | 来源树名、根节点、节点／叶／注释计数 |
| `nodes` | 每棵树的原序节点、父节点、来源名称、完整叶标签、枝长和注释 |
| `edges` | 原父子边及对应枝长 |
| `languages` | 6,636 个 Translate token、完整标签、来源 Glottocode |
| `leaves` | 每棵树叶节点与 Translate token 的对应 |

所有表附 `_source_row`，表示该准备表中的生成顺序。节点标识由树名和先序遍历位置生成，位置不是来源生物学标识。`comments` 是保留每个节点注释文本的 JSON 列，普通读取为字符串列表；不对高度、HPD、位置等注释作研究解释。`branch_length_raw` 保留词法文本，`branch_length` 普通读取为 `Decimal`，缺失枝长返回 `None`，不会以零代替。原根的枝长字段即使为 `0.0` 也保留，但不伪造根的父边。

`original_source` 在 SQLite 中以 BLOB 保存完整 NEXUS 原字节，`rawtree()` 返回其 UTF-8 文本。准备库同时保留原来源路径、SHA-256、发布 provenance 及 Translate 适配说明。来源许可记录保留原措辞：不能据源代码许可推定发布数据许可。

## Python 读取

按[安装与读取](../README.md#安装与读取)指定数据根后，可从任意目录读取。

```python
from research_data.access import open_database

with open_database('edge') as db:
    catalog = db.trees()
    original_text = db.rawtree()
    full = db.tree('STATE_1')
    subset = db.tree('STATE_1', language_ids=['1', '87'])
    tips = list(db.languages(['1', '87']))
```

`tree()` 返回 `tree` 来源目录记录、`nodes`、`edges`、`leaves` 和 `source`。传入叶 token 后，保留每个所选叶至原全局根的完整路径，包括只剩一个后代的内部节点。枝长与节点属性原样返回，不剪去根路径、不合并边、不生成枝长。`tree` 中计数始终是来源完整树的计数，子集规模由返回列表长度取得。未知树名、节点或叶 token 抛出 `KeyError`。`language_ids=[]` 和同时指定两种选择均抛出 `ValueError`。`node_ids=[]` 返回空拓扑。

## 生成与验证

载入 Grammosaic 的 `scripts/dev/env.sh` 后调用 `research_data.preprocessing.edge.prepare('/path/to/summary.tree', '/path/to/new/prepared')`，也可传入包含该文件的目录。目标已有准备产物时拒绝覆盖。依赖 `commonnexus>=2,<3` 与 `newick>=1.11,<2`；解析器保留的原枝长词法字段经完整真实来源回归检查。

`python -m pytest tests/test_edge.py -q` 验证两棵完整树的叶标签集合、每条枝长词法值及 Decimal 值、所有注释、父子连接、原文件逐字节还原，以及子集完整根路径。另用独立小来源验证引号标签、超出浮点精度的枝长及缺失枝长。真实快照不存在时，仅真实来源测试明确跳过。
