# 常用命令

本页适用于已有的开发环境。首次在新机器上使用独立虚拟环境，见[从干净副本部署](install.md)。

## 隔离开发环境

从仓库根目录打开新 Bash 终端。下例在载入环境前禁用默认凭据文件，为每项检查建立独立目录。把 `my-task` 换成任务名，并按本机安装调整公开数据、文献和检索目录。

```bash
export GRAMMOSAIC_SECRETS_FILE=/dev/null
source grammosaic/scripts/dev/env.sh || exit 1
cd grammosaic
task_dir=$(bash scripts/dev/new_experiment.sh my-task) || exit 1
scratch="$task_dir/scratch"
export TMPDIR="$scratch"
export GRAMMOSAIC_RUNTIME_ROOT="$scratch/runtime"
unset GRAMMOSAIC_DATABASE_URL_OVERRIDE
export GRAMMOSAIC_RESEARCH_DATA_ROOT="${GRAMMOSAIC_RESEARCH_DATA_ROOT:-$HOME/grammosaic-assets/public}"
export RESEARCH_DATA_ROOT="$GRAMMOSAIC_RESEARCH_DATA_ROOT"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="${GRAMMOSAIC_VARIABLE_SEARCH_ROOT:-$PWD/runtime/data/foundation-search}"
export GRAMMOSAIC_LITERATURE_ROOT="${GRAMMOSAIC_LITERATURE_ROOT:-$PWD/../research-literature/library}"
export RESEARCH_LITERATURE_LIBRARY="$GRAMMOSAIC_LITERATURE_ROOT"
export CUDA_VISIBLE_DEVICES=-1
```

`env.sh` 载入本机 `scripts/dev/env.local.sh`，优先采用调用者显式指定的 `GRAMMOSAIC_SECRETS_FILE`。它检查 Conda 环境 `grammosaic` 的 Python 3.12 和 Node 24。R 和扩展包另行准备。上述设置不清除终端已导出的凭据，也不禁用应用目录的 `.env`。开发 API 需要注册时，改用独立的私有配置文件。配置脚本返回失败时应退出该终端，修正后重新载入，避免沿用失败前已导出的部分变量。

任务的 `experiments/` 用来保留[复核依据](../../runtime/README.md#开发任务的留存)。可再生的安装副本、临时库、构建包和中间结果放在 `$scratch`。脚本退出、失败或中断后目录仍在，先保留实际回执和失败线索，再核对临时内容。下文命令均在应用目录执行。

需要空研究库时运行 `python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"`。运行 pytest 时保持 `GRAMMOSAIC_DATABASE_URL_OVERRIDE` 未设置，让每个临时运行目录使用自己的研究库。显式指定同一个数据库会让不同用例重复注册同名测试账户。未安装文献时可改用 `export GRAMMOSAIC_LITERATURE_ROOT="$scratch/library"`，同步设置 `export RESEARCH_LITERATURE_LIBRARY="$GRAMMOSAIC_LITERATURE_ROOT"`，再运行 `python -m research_literature.commands.empty_library "$GRAMMOSAIC_LITERATURE_ROOT"`。

工作台与数据包应读取同一份公开资料。地理关联需要 v2，升级见[独立重建地理关联](../../../research-data/docs/geographic-areas.md#独立重建地理关联)。核对资料身份、等距候选及配套检索索引后，发布时显式选择新安装。已有研究保留原绑定。

变量检索目录须有与当前资料相符的关键词索引。预热和发布检查不创建或替换它。需要独立建库时，先执行 `export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$scratch/data/foundation-search"`，再运行 `python -m scripts.ops.install_data_assets`。加 `--help` 可只查看用途。

变量卡的原始字段、类别或观测列的默认缺失标记和类型会参与目录指纹。变更[卡片生成规则](../../grammosaic/data/variables/catalog.py)后，即使公共资料没有更新，也要用候选程序在目标检索目录执行上述安装命令。命令先核对六个来源及关联资料，再按指纹选择或新建索引。发布前确认输出的 `keyword_index` 与候选程序的读取位置相符。索引只用于检索，不能据此判断研究中的既有结果是否可复用，见[资料换版后的判断](../implementation/research-object-boundaries.md#资料换版后能否继续使用原结果)。

### 保存实验和独立复核

需要保留对照结果时，在上述任务中用[实验入口](../../scripts/dev/experiment.py)运行命令。下例用合成计数示范。正式实验把所需输入或授权出处、程序版本与本地改动、核查脚本和实际回执写入 `$GRAMMOSAIC_EVIDENCE_DIR`，再记录结论和局限。普通测试仍走下节的测试入口。

```bash
python -m scripts.dev.experiment run "$task_dir" counts bash -ec '
    printf "%s\n" 1 0 1 > sample
    cp sample "$GRAMMOSAIC_EVIDENCE_DIR/"
    grep -cx 1 sample > "$GRAMMOSAIC_EVIDENCE_DIR/observed"
'
python -m scripts.dev.experiment check "$task_dir" counts bash -ec '
    cd "$GRAMMOSAIC_EVIDENCE_DIR"
    sum=0
    while read -r value; do sum=$((sum + value)); done < sample
    test "$sum" = "$(cat observed)"
'
```

`run` 在 `$task_dir/experiments/counts/` 留依据，同名实验拒绝覆盖。`check` 只复制该项依据到全新的工作目录，拒绝链接、特殊文件和嵌套的 `scratch`。核查时 `$GRAMMOSAIC_EVIDENCE_DIR` 指向副本。每次命令都在 `$task_dir/scratch/experiments/counts/` 下独立运行，当前目录、临时文件、测试研究库和 CLI 主目录都与上一次分开。指定外部程序或资料时须用绝对路径。入口不收集命令参数、凭据或日志，退出状态沿用原命令。

这是对受信任脚本的复核，仍能访问本机其他路径。检查脚本也须核实没有从绝对路径或环境变量读回旧临时库。复核副本按原件的权限与撤回要求处理。

### 回归测试与临时资料

在应用目录使用[测试入口](../../scripts/dev/test.py)。每条命令单独创建临时目录、研究库和 CLI 主目录。pytest 默认以所选项目为根，嵌套副本中的失败位置也相对于该项目记录。可显式传入 `--rootdir`。共享资料与检索索引沿用上面的配置。

```bash
python -m scripts.dev.test app tests/development/test_dev_entries.py
python -m scripts.dev.test frontend src/shared/study.test.ts
python -m scripts.dev.test data -ra
python -m scripts.dev.test methods -ra
python -m scripts.dev.test literature -ra
```

测试成功、失败或收到停止信号后，入口终止本次测试进程组内的残余进程，再删除本次创建的目录，包括会话级测试数据库和冻结的只读副本。删除目录时保留链接指向的原件及其权限。测试框架打印的 XML 路径仅在运行期间有效。强制杀死入口进程或主机掉电时无法保证执行收尾，核实目录归属及占用后再单独处理。

失败详情显示在终端。`runtime/development/test-failures/` 下的私有清单记录项目、退出码和复查位置。pytest 保留模块、类和去掉参数值的用例名。Vitest 的标题可能插入实例内容，清单只保留测试文件名。未生成完整测试报告时，清单中的位置可能为空。

单独开发科研包时也可直接运行 `python -m pytest`。四个项目都启用 `tmp_path_retention_policy = "failed"`，让 pytest 尝试移除成功用例的临时目录。会话共享夹具、只读目录和自行指定的临时根可能保留，成组验收使用上面的入口。

### 从干净源码复核

在独立的干净副本中完成上面的隔离设置（若需另建临时源码副本，将四项目放在任务的 `scratch/` 下，进入副本的应用目录，沿用原任务的环境变量），准备好[公开资料](../../../research-data/README.md)和共享或空文献库。用应用的锁文件安装四个项目，另行准备 R、Node 和系统库。以下步骤用副本自带的接口契约和前端类型作为对照，因此也适用于尚未提交的候选版本或不带 Git 元数据的源码目录。

```bash
(
set -e
unset PYTHONPATH
uv lock --check
export UV_PROJECT_ENVIRONMENT="$scratch/venv"
uv sync --frozen --extra dev --python 3.12
export PATH="$UV_PROJECT_ENVIRONMENT/bin:$PATH"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$scratch/data/foundation-search"
uv pip check --python "$UV_PROJECT_ENVIRONMENT/bin/python"
python -m scripts.check.structure
python -m scripts.ops.install_data_assets
npm ci --prefix frontend
contract=$(mktemp -d "$scratch/contract-XXXXXXXX")
cp frontend/openapi.json frontend/src/shared/api/generated.ts "$contract/"
python -m scripts.dev.export_openapi
npm --prefix frontend run generate:api
cmp "$contract/openapi.json" frontend/openapi.json
cmp "$contract/generated.ts" frontend/src/shared/api/generated.ts
npm --prefix frontend run build
python -m scripts.dev.test frontend
for project in app data literature methods; do
    python -m scripts.dev.test "$project" -ra
done
)
```

留存源码版本、数据清单、索引指纹、环境版本与各组测试结果。核对跳过原因。空馆藏、缺少本机实验原件和未准备完整快照会影响覆盖范围，需另列实测范围。复核研究用量和耗时时使用只读的[用量检查](../../scripts/check/README.md)。重建已有调用的输入与结果不需要重新请求模型。

### 核对分发内容

四个项目分别声明构建输入。修改包内资源时，先由源码包构建 wheel，确认其中有运行所需文件，再复核[工作台发布包](operations.md#隔离构建)。工作台发布还包含服务入口和浏览器资源。两种构建都应在没有本机私有文件的副本中复验。

```bash
for project in . ../research-data ../research-literature ../research-methods; do
    uv build "$project" --out-dir "$scratch/packages" || exit 1
done
python -m scripts.check.skill_wheel "$scratch"/packages/grammosaic-*.whl
```

新增运行资源时同步核对所属项目的 `pyproject.toml` 与[发布入口](../../scripts/ops/publish_internal.py)。不要将原件、模型或安装密钥放进包目录。前端 `public/` 中的文件可以按原名被浏览器访问，需逐项确认可以公开。

## 按改动选择检查

| 用途 | 命令 |
|---|---|
| 四项目当前文档链接与锚点 | `python -m scripts.check.docs` |
| 本机历史验收记录的链接 | `python -m scripts.check.docs --records` |
| 代码依赖与文档检查 | `python -m scripts.check.structure` |
| 定向后端测试 | `python -m scripts.dev.test app tests/development/test_dev_entries.py`，替换为受影响文件 |
| 定向 Python lint | `ruff check path/to/changed.py` |
| Python 锁声明一致性 | `uv lock --check --offline` |
| 前端类型检查 | `npm run typecheck --prefix frontend` |
| 根据源码选择相关测试 | `npm run test:focused --prefix frontend -- src/shared/study.ts` |
| 指定前端测试文件 | `python -m scripts.dev.test frontend src/shared/study.test.ts` |
| 构建当前前端 | `npm run build --prefix frontend` |
| 导出 HTTP 契约 | `python -m scripts.dev.export_openapi` |
| 生成前端类型（HTTP 契约导出后） | `npm run generate:api --prefix frontend` |
| 按需导出工具契约 | `python -m scripts.dev.export_tools "$GRAMMOSAIC_RUNTIME_ROOT/tool-contracts.json"` |

四项目同级放置时，文档检查同时核对仓库首页、三个科研基础项目的维护文档、系统设计说明和接口说明。分发前在只含入库文件的干净副本中再运行同一命令，可发现依赖本机研究记录或资产的失效链接。

相关测试命令接收源码路径，指定测试文件使用下一行命令。契约导出应在上述隔离环境执行，生成的科学资源清单放在任务 runtime，不提交到 docs。

## 助手行为验收

网页验收使用工作台的 CLI 登录与独立研究库。分别核对首问、普通追问、中途追问、重启恢复和禁用搜索时的行为。用 CLI 完成事件检查真实检索次数，按线程用量差核对每次 CLI 执行。原生工具回调与整次执行的计数范围见[用量检查](../../scripts/check/README.md)。手工查证、独立对照接口与工作台各自记录，不能把测试者的查证当作工作台读到的证据。[服务配置及研究许可](operations.md#模型连接)

涉及上下文、证据读取或接续的改动，选一段能触发该行为的真实研究流程，优先在隔离环境复用保存材料和结果。验证跨阶段记忆时，沿用同一研究的 CLI 线程，核对追问、压缩或重启后能否找到原件并沿用最新判断。需要单独检验当前输入是否充分时，另开独立会话盲读，只提供系统实际装配的上下文和工具反馈。两组均由助手自行选工具，测试者不额外补材料或提示读取路径。

- 检查任务是否交付，接续后能否凭已有信息推进。
- 从实际请求、工具参数和反馈核对每次回读的用途，区分必要的明细核查、依据变化后的复核、概览或目录缺口造成的回读，以及重复获取同一信息。用途无法确定时标明。

分别记录持续线程和独立会话的交付、实际读取和剩余缺口。固定轨迹回放可核对请求装配和原证据。模型在当前版本会选择哪些工具，需要通过实际调用验证。

## 启动与安装

初始化隔离研究库并在[开发目录登录 CLI](operations.md#模型连接)后，在原终端运行 `bash scripts/dev/run_api.sh`。第二个终端从仓库根目录载入同一开发环境，进入应用目录运行 `npm --prefix frontend run dev`。开发 API 默认监听 **127.0.0.1:9022**，Vite 在 **127.0.0.1:5187** 提供热更新并转发同源 API 请求。修改 API 端口时，在两个终端设置相同的 `GRAMMOSAIC_API_PORT`。只调试前端时可用 `GRAMMOSAIC_API_TARGET` 显式指定现有 API。开发脚本只接受任务目录内的 SQLite 研究库。

开发 API 使用当前运行根目录的 `cli-state/development`。集成测试通常注入受控模型响应；通过开发工作台提交真实助手任务会使用服务账户的模型额度。盲读试验可在隔离研究库显式运行 `GRAMMOSAIC_CODEX_MODE=blind bash scripts/dev/run_api.sh`，每个模型步骤使用独立会话。[模型连接](operations.md#模型连接)

正式发布需明确授权，另开终端核对目标安装和数据库。见[内部发布](operations.md#内部发布)。

`bash scripts/dev/setup.sh` 只在需要安装 Python 开发依赖时运行。它对现有环境可编辑安装相邻的三个科研项目和本项目，不安装 Node 依赖、R 包、数据或模型；前端安装在明确安装任务中使用 `npm ci --prefix frontend`。`uv.lock` 记录 Python 解析版本，`setup.sh` 按声明安装，不保证已安装环境逐包等同锁文件。依赖调整应同时更新声明与锁文件。

语义检索额外需要与本机 CUDA 匹配的 Torch 和 Transformers，依赖声明在 `research-literature[encoding]`。需要安装时可显式执行 `uv pip install --python "$(command -v python)" -e '../research-literature[encoding]'`；该命令安装软件，不生成向量或下载模型权重。现有 GPU 环境不随普通开发安装重新配置。MinerU 解析环境与文献核心读取依赖分开，安装说明见子项目。

`python -m scripts.ops.install_data_assets` 核查 research-data 的六源及三类关联，并准备应用关键词索引，仅在明确安装任务中执行；它不生产公共数据库、配对、Area 或树。变量语义向量单独构建并通过检索目录的 `current.json` 选择。数据工具见 [scripts/data](../../scripts/data/README.md)，文献维护及独立 MinerU 环境见 [独立文献维护](../../../research-literature/docs/commands.md)。

关系模型预测评分需要 R 包 `loo`（当前维护版本 2.10.1）。按需检查：`Rscript -e 'stopifnot(requireNamespace("loo", quietly=TRUE)); print(packageVersion("loo"))'`。应用运行时不安装包或替换方法。
