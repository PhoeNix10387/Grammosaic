# 数据维护命令

先 source `scripts/dev/env.sh`。当前来源整理、关联生成与原数据库说明统一在 [research-data](../../../research-data/README.md)。应用只读消费新准备库。

`python -m scripts.ops.install_data_assets` 检查六源及三类关联，并准备应用关键词索引。它不生成语义向量，不重建来源、配对、Area或谱系。`build_variable_index.py`与`search_variables.py`维护应用检索；语义资源生成需单独执行。

旧源下载、prepare、refresh_cards、audit_cards、build_read_assets和build_catalog_context命令已退出。`audit.py`保留为原资料诊断工具。旧 Area 方法比较与冻结目录重建脚本见[历史 Area 实验](../experiments/geographic_areas/README.md)。

默认检索使用每变量一份基础说明，BM25与向量融合后以自身定义重排。完整来源保留独立FTS供`variables.source.search`补查。构建时使用当前表示的SQLite，旧分层索引不能直接加载。构建命令：

```bash
python -m scripts.data.build_variable_index /absolute/path/to/new-release --source /absolute/path/to/lexical.sqlite
```

当前`runtime/data/foundation-search/current.json`已选择`releases/basic-definition-20261113/`，3,858个基础定义向量均复用实际输入一致的编码。源码与资产选择的更新不会自动发布服务。完整策略见[变量检索](../../docs/implementation/variable-retrieval.md)。
