# 常用命令

在应用目录（仓库下的 `grammosaic/`）先执行 `source scripts/dev/env.sh`，复用维护中的 Python 3.12、Node 24 和 R。日常开发不重复安装依赖，不自动下载模型或重建科学资产。

开发与验收以当前数据结构和接口为准。只有项目负责人明确提出时，才为旧版研究产物实现兼容读取或迁移。线上服务的运行状态不改变这一约定。历史请求可用作离线回放样本。

## 隔离开发环境

每项检查选择自己的目录。以下设置将研究数据库与输出隔离，同时只读复用现有科学资产：

```bash
source scripts/dev/env.sh
task_dir=$(bash scripts/dev/new_experiment.sh my-task) || exit 1
export GRAMMOSAIC_RUNTIME_ROOT="$task_dir"
export GRAMMOSAIC_DATABASE_URL_OVERRIDE="sqlite+pysqlite:///$GRAMMOSAIC_RUNTIME_ROOT/state/accounts.sqlite3"
export GRAMMOSAIC_RESEARCH_DATA_ROOT="$PWD/../research-data"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$PWD/runtime/data/foundation-search"
```

将 `my-task` 换成任务名。每次执行都会创建独立目录。需要应用数据库时，执行 `python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"` 初始化当前结构与索引。使用 pytest 临时库的测试直接运行，不设置上述环境变量。

## 按改动选择检查

| 用途 | 命令 |
|---|---|
| 四项目当前文档链接与锚点 | `python -m scripts.check.docs` |
| 本机历史验收记录的链接 | `python -m scripts.check.docs --records` |
| 代码依赖与文档检查 | `python -m scripts.check.structure` |
| 定向后端测试 | `python -m pytest tests/app/test_wide_bridge.py`，替换为受影响文件 |
| 定向 Python lint | `ruff check path/to/changed.py` |
| Python 锁声明一致性 | `uv lock --check --offline` |
| 前端类型检查 | `npm run typecheck --prefix frontend` |
| 根据源码选择相关测试 | `npm run test:focused --prefix frontend -- src/shared/researchVariables.ts` |
| 指定前端测试文件 | `npm test --prefix frontend -- src/path/to/file.test.tsx` |
| 构建当前前端 | `npm run build --prefix frontend` |
| 导出 HTTP 契约 | `python -m scripts.dev.export_openapi` |
| 生成前端类型（HTTP 契约导出后） | `npm run generate:api --prefix frontend` |
| 按需导出工具契约 | `python -m scripts.dev.export_tools "$GRAMMOSAIC_RUNTIME_ROOT/tool-contracts.json"` |

四项目同级放置时，文档检查同时核对仓库首页、三个科研基础项目的维护文档、应用手册和接口说明。分发前在只含入库文件的干净副本中再运行同一命令，可发现依赖本机研究记录或资产的失效链接。

相关测试命令接收源码路径；指定测试文件使用下一行命令。不默认全量检查、数据重建或拟合。契约导出应在上述隔离环境执行，生成的科学资源清单放在任务 runtime，不提交到 docs。

## 助手行为验收

使用替身验证联网行为时，记录实际使用的搜索服务、查询和读回内容。宿主搜索与产品接口的耗时、用量和缓存分别统计。

涉及上下文、证据读取或接续的改动，选一段能触发该行为的真实研究流程，优先在隔离环境复用保存材料和结果。验证跨阶段记忆时换入全新的替身，只给它系统实际装配的上下文和原生工具反馈。由替身自行选工具，测试者不额外补材料或提示读取路径。

- 检查任务是否交付，以及接手续段能否凭当前信息推进。
- 从实际请求、工具参数和反馈核对每次回读的用途，区分必要的明细核查、依据变化后的复核、概览或目录缺口造成的回读，以及重复获取同一信息。用途无法确定时标明。

只记录所测阶段、实际读取和剩余缺口。固定轨迹回放用于核对装配与原证据，模型选路由上述替身验证。

## 启动与安装

仅在明确要求启动时，在隔离环境下完成初始化和前端构建，再执行 `bash scripts/dev/run_api.sh`。入口使用当前源码与 `frontend/dist`，在 **9019** 同时提供前端和 API，不读取旧 release 配置，不在启动时预热检索。它拒绝主研究库及任务目录外的数据库。改变前端源码后重新构建即可；Vite 的 `dev`／`preview` 保留为可选前端调试工具，其 API 默认代理至9019，日常使用无需额外端口。

正式内部发布使用 `python -m scripts.ops.publish_internal`，需要单独的发布请求；从开发 shell 发布前应移除本次隔离配置，检查实际目标，不能把测试库发布为正式研究库。发布与恢复说明见[运行说明](operations.md)。

`bash scripts/dev/setup.sh` 只在需要安装 Python 开发依赖时运行。它对现有环境可编辑安装相邻`../research-data`、`../research-literature`、`../research-methods`及本项目，不安装 Node 依赖、R 包、数据或模型；前端安装在明确安装任务中使用 `npm ci --prefix frontend`。`uv.lock` 记录 Python 解析版本，`setup.sh` 按声明安装，不保证已安装环境逐包等同锁文件。依赖调整应同时更新声明与锁文件。

语义检索额外需要与本机CUDA匹配的Torch／Transformers，依赖声明在`research-literature[encoding]`。需要安装时可显式执行`uv pip install --python "$(command -v python)" -e '../research-literature[encoding]'`；该命令安装软件，不生成向量或下载模型权重。现有GPU环境不随普通开发安装重新配置。MinerU解析环境与文献核心读取依赖分开，安装说明见子项目。

`python -m scripts.ops.install_data_assets` 核查 research-data 的六源及三类关联，并准备应用关键词索引，仅在明确安装任务中执行；它不生产公共数据库、配对、Area 或树。变量语义向量单独构建并通过检索目录的 `current.json` 选择。数据工具见 [scripts/data](../../scripts/data/README.md)，文献维护及独立 MinerU 环境见 [独立文献维护](../../../research-literature/docs/commands.md)。

关系模型预测评分需要 R 包 `loo`（当前维护版本2.10.1）。按需检查：`Rscript -e 'stopifnot(requireNamespace("loo", quietly=TRUE)); print(packageVersion("loo"))'`。应用运行时不安装包或替换方法。
