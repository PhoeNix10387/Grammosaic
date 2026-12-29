# 数据维护命令

先从仓库根目录按[隔离开发命令](../../docs/operations/commands.md#隔离开发环境)设置资料路径和任务目录，再在应用目录运行下列命令。来源整理、关联生成与原数据库说明见 [research-data](../../../research-data/README.md)。工作台只读访问准备库。

核查六个原生库的完整性、实际表行数、AUTOTYP 登记对象与语言表的对应，以及 Glottolog 的标识和祖先关系时，传入含 `databases/` 的公开资料安装目录。结果保存在本次任务中。[区域方法比较](../experiments/geographic_areas/README.md)独立于工作台样本。

```bash
python -m scripts.data.audit "$GRAMMOSAIC_RESEARCH_DATA_ROOT" "$task_dir/audit.json"
```

需要安装关键词索引时，先选择独立的[检索目录](../../docs/operations/commands.md#隔离开发环境)。运行 `python -m scripts.ops.install_data_assets` 检查六源及三类关联，并准备应用关键词索引。命令返回的 `keyword_index` 是该份资料对应的 SQLite 路径。完整来源另有全文索引供 `variables.source.search` 补查。

需要语义检索时，按[检索环境](../../docs/operations/commands.md#启动与安装)准备编码依赖和本地模型权重。把下例的 `--source` 参数换成上一步的 `keyword_index`，为新版本选择未使用的目录。

```bash
python -m scripts.data.build_variable_index "$GRAMMOSAIC_VARIABLE_SEARCH_ROOT/releases/new-release" \
    --source /absolute/path/to/lexical.sqlite
```

用 `$GRAMMOSAIC_VARIABLE_SEARCH_ROOT/current.json` 选择向量版本。`release` 填相对路径（如 `releases/new-release`），`manifest_sha256` 填该目录下 `manifest.json` 的 SHA-256。可用 `python -m scripts.data.search_variables "kinship" --pointer "$GRAMMOSAIC_VARIABLE_SEARCH_ROOT/current.json" --rerank` 核对检索和重排。重建测量定义或章节关联后，使用当前关键词库生成版本，核对清单与目录指纹，再切换选择文件并重新加载服务。完整策略见[变量检索](../../docs/implementation/variable-retrieval.md)。
