# 常用命令

本页适用于已有的开发环境。首次在新机器上使用独立虚拟环境，见[从干净副本部署](install.md)。

## 隔离开发环境

从仓库根目录打开新 Bash 终端。下例在载入环境前禁用默认凭据文件，为每项检查建立独立目录。把 `my-task` 换成任务名，并按本机安装调整公开数据、文献和检索目录。

```bash
export GRAMMOSAIC_SECRETS_FILE=/dev/null
source grammosaic/scripts/dev/env.sh || exit 1
cd grammosaic
task_dir=$(bash scripts/dev/new_experiment.sh my-task) || exit 1
export GRAMMOSAIC_RUNTIME_ROOT="$task_dir"
unset GRAMMOSAIC_DATABASE_URL_OVERRIDE
export GRAMMOSAIC_RESEARCH_DATA_ROOT="${GRAMMOSAIC_RESEARCH_DATA_ROOT:-$HOME/grammosaic-assets/public}"
export RESEARCH_DATA_ROOT="$GRAMMOSAIC_RESEARCH_DATA_ROOT"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="${GRAMMOSAIC_VARIABLE_SEARCH_ROOT:-$PWD/runtime/data/foundation-search}"
export GRAMMOSAIC_LITERATURE_ROOT="${GRAMMOSAIC_LITERATURE_ROOT:-$PWD/../research-literature/library}"
export RESEARCH_LITERATURE_LIBRARY="$GRAMMOSAIC_LITERATURE_ROOT"
export CUDA_VISIBLE_DEVICES=-1
```

`env.sh` 载入本机 `scripts/dev/env.local.sh`，优先采用调用者显式指定的 `GRAMMOSAIC_SECRETS_FILE`。它检查 Conda 环境 `grammosaic` 的 Python 3.12 和 Node 24。R 和扩展包另行准备。上述设置不清除终端已导出的凭据，也不禁用应用目录的 `.env`。开发 API 需要注册时，改用独立的私有配置文件。

下文命令均在应用目录执行。需要空研究库时运行 `python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"`。运行 pytest 时保持 `GRAMMOSAIC_DATABASE_URL_OVERRIDE` 未设置，让每个临时运行目录使用自己的研究库。显式指定同一个数据库会让不同用例重复注册同名测试账户。未安装文献时可改用 `export GRAMMOSAIC_LITERATURE_ROOT="$task_dir/library"`，再运行 `python -m research_literature.commands.empty_library "$GRAMMOSAIC_LITERATURE_ROOT"`。

工作台与数据包应读取同一份公开资料。地理关联需要 v2，升级见[独立重建地理关联](../../../research-data/docs/geographic-areas.md#独立重建地理关联)。核对资料身份、等距候选及配套检索索引后，发布时显式选择新安装。已有研究保留原绑定。

变量检索目录须有与当前资料相符的关键词索引。预热和发布检查不创建或替换它。需要独立建库时，先执行 `export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$task_dir/data/foundation-search"`，再运行 `python -m scripts.ops.install_data_assets`。加 `--help` 可只查看用途。

### 从干净源码复核

在独立的干净副本中完成上面的隔离设置，准备好[公开资料](../../../research-data/README.md)和共享或空文献库。用应用的锁文件安装四个项目，另行准备 R、Node 和系统库。

```bash
unset PYTHONPATH
uv lock --check
uv sync --frozen --extra dev --python 3.12
export PATH="$PWD/.venv/bin:$PATH"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$task_dir/data/foundation-search"
uv pip check --python "$PWD/.venv/bin/python"
python -m scripts.ops.install_data_assets
npm ci --prefix frontend
python -m scripts.dev.export_openapi
npm --prefix frontend run generate:api
git diff --exit-code HEAD -- frontend/openapi.json frontend/src/shared/api/generated.ts
npm --prefix frontend run build
npm --prefix frontend test
python -m pytest -ra
for project in research-data research-literature research-methods; do
    (cd "../$project" && python -m pytest -ra) || exit 1
done
```

留存源码版本、数据清单、索引指纹、环境版本与各组测试结果。核对跳过原因。空馆藏、缺少本机实验原件和未准备完整快照会影响覆盖范围，需另列实测范围。复核研究用量和耗时时使用只读的[用量检查](../../scripts/check/README.md)。重建已有调用的输入与结果不需要重新请求模型。

## 按改动选择检查

| 用途 | 命令 |
|---|---|
| 四项目当前文档链接与锚点 | `python -m scripts.check.docs` |
| 本机历史验收记录的链接 | `python -m scripts.check.docs --records` |
| 代码依赖与文档检查 | `python -m scripts.check.structure` |
| 定向后端测试 | `python -m pytest tests/development/test_dev_entries.py`，替换为受影响文件 |
| 定向 Python lint | `ruff check path/to/changed.py` |
| Python 锁声明一致性 | `uv lock --check --offline` |
| 前端类型检查 | `npm run typecheck --prefix frontend` |
| 根据源码选择相关测试 | `npm run test:focused --prefix frontend -- src/shared/study.ts` |
| 指定前端测试文件 | `npm test --prefix frontend -- src/shared/study.test.ts` |
| 构建当前前端 | `npm run build --prefix frontend` |
| 导出 HTTP 契约 | `python -m scripts.dev.export_openapi` |
| 生成前端类型（HTTP 契约导出后） | `npm run generate:api --prefix frontend` |
| 按需导出工具契约 | `python -m scripts.dev.export_tools "$GRAMMOSAIC_RUNTIME_ROOT/tool-contracts.json"` |

四项目同级放置时，文档检查同时核对仓库首页、三个科研基础项目的维护文档、系统设计说明和接口说明。分发前在只含入库文件的干净副本中再运行同一命令，可发现依赖本机研究记录或资产的失效链接。

相关测试命令接收源码路径，指定测试文件使用下一行命令。契约导出应在上述隔离环境执行，生成的科学资源清单放在任务 runtime，不提交到 docs。

## 助手行为验收

网页验收使用工作台的 CLI 登录与独立研究库。分别核对首问、普通追问、中途追问、重启恢复和禁用搜索时的行为。用 CLI 完成事件检查真实检索次数，按线程用量差计入所在模型请求。手工查证、独立对照接口与工作台各自记录，不能把测试者的查证当作工作台读到的证据。[服务配置及研究许可](operations.md#模型连接)

涉及上下文、证据读取或接续的改动，选一段能触发该行为的真实研究流程，优先在隔离环境复用保存材料和结果。验证跨阶段记忆时换入全新的替身，只给它系统实际装配的上下文和原生工具反馈。由替身自行选工具，测试者不额外补材料或提示读取路径。

- 检查任务是否交付，以及接手续段能否凭当前信息推进。
- 从实际请求、工具参数和反馈核对每次回读的用途，区分必要的明细核查、依据变化后的复核、概览或目录缺口造成的回读，以及重复获取同一信息。用途无法确定时标明。

只记录所测阶段、实际读取和剩余缺口。固定轨迹回放用于核对装配与原证据，模型选路由上述替身验证。

## 启动与安装

初始化隔离研究库并在[开发目录登录 CLI](operations.md#模型连接)后，在原终端运行 `bash scripts/dev/run_api.sh`。第二个终端从仓库根目录载入同一开发环境，进入应用目录运行 `npm --prefix frontend run dev`。开发 API 默认监听 **127.0.0.1:9022**，Vite 在 **127.0.0.1:5187** 提供热更新并转发同源 API 请求。修改 API 端口时，在两个终端设置相同的 `GRAMMOSAIC_API_PORT`。只调试前端时可用 `GRAMMOSAIC_API_TARGET` 显式指定现有 API。开发脚本只接受任务目录内的 SQLite 研究库。

开发 API 使用当前运行根目录的 `cli-state/development`。集成测试通常注入受控模型响应；通过开发工作台提交真实助手任务会使用服务账户的模型额度。盲读试验可在隔离研究库显式运行 `GRAMMOSAIC_CODEX_MODE=blind bash scripts/dev/run_api.sh`，每个模型步骤使用独立会话。[模型连接](operations.md#模型连接)

正式发布需明确授权，另开终端核对目标安装和数据库。见[内部发布](operations.md#内部发布)。

`bash scripts/dev/setup.sh` 只在需要安装 Python 开发依赖时运行。它对现有环境可编辑安装相邻的三个科研项目和本项目，不安装 Node 依赖、R 包、数据或模型；前端安装在明确安装任务中使用 `npm ci --prefix frontend`。`uv.lock` 记录 Python 解析版本，`setup.sh` 按声明安装，不保证已安装环境逐包等同锁文件。依赖调整应同时更新声明与锁文件。

语义检索额外需要与本机 CUDA 匹配的 Torch 和 Transformers，依赖声明在 `research-literature[encoding]`。需要安装时可显式执行 `uv pip install --python "$(command -v python)" -e '../research-literature[encoding]'`；该命令安装软件，不生成向量或下载模型权重。现有 GPU 环境不随普通开发安装重新配置。MinerU 解析环境与文献核心读取依赖分开，安装说明见子项目。

`python -m scripts.ops.install_data_assets` 核查 research-data 的六源及三类关联，并准备应用关键词索引，仅在明确安装任务中执行；它不生产公共数据库、配对、Area 或树。变量语义向量单独构建并通过检索目录的 `current.json` 选择。数据工具见 [scripts/data](../../scripts/data/README.md)，文献维护及独立 MinerU 环境见 [独立文献维护](../../../research-literature/docs/commands.md)。

关系模型预测评分需要 R 包 `loo`（当前维护版本 2.10.1）。按需检查：`Rscript -e 'stopifnot(requireNamespace("loo", quietly=TRUE)); print(packageVersion("loo"))'`。应用运行时不安装包或替换方法。
