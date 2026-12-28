# 从干净副本部署工作台

本机安装需要 Bash、Python 3.12、uv、Node.js 24 和 npm。以下步骤使用独立虚拟环境和本机回环端口。已有开发环境见[常用命令](commands.md)，PM2 和 Caddy 部署见[内部发布](operations.md#内部发布)。

## 安装依赖与构建前端

从包含四个项目的仓库根目录开始。使用新终端，避免继承其他部署的数据库、代理、凭据或 `PYTHONPATH`。已有维护环境的机器先执行 `export GRAMMOSAIC_SECRETS_FILE=/dev/null` 和 `source grammosaic/scripts/dev/env.sh`，避免载入默认凭据文件。新机器可直接通过 uv 和 npm 使用仓库的两份锁文件，无需预先安装维护用的 Conda 环境。

```bash
cd grammosaic
uv lock --check
uv sync --frozen --python 3.12
uv pip check --python .venv/bin/python
npm --prefix frontend ci
npm --prefix frontend run build
```

下列命令均在这个应用目录的同一个 Bash 终端中执行。使用本副本的 `.venv`，三个科研包以可编辑方式从相邻目录加载。可在安装后核对四个包的实际路径和版本。

```bash
.venv/bin/python -I - <<'PYTHON'
from importlib import import_module, metadata
for name in ("grammosaic", "research_data", "research_literature", "research_methods"):
    print(name, metadata.version(name), import_module(name).__file__)
PYTHON
```

## 固定本机开发目录

首次使用时选择一个未使用过的目录，后续重启时重新执行下列设置，保持目录名一致。开发 API 只接受 `runtime/development/` 下的任务目录，并检查数据库文件位于该目录内。以下配置只启用关键词检索。将公共数据放在运行目录外，便于不同开发任务只读复用。

```bash
export GRAMMOSAIC_RUNTIME_ROOT="$PWD/runtime/development/local"
export GRAMMOSAIC_DATABASE_URL_OVERRIDE="sqlite+pysqlite:///$GRAMMOSAIC_RUNTIME_ROOT/state/accounts.sqlite3"
export GRAMMOSAIC_RESEARCH_DATA_ROOT="${GRAMMOSAIC_RESEARCH_DATA_ROOT:-$HOME/grammosaic-assets/public}"
export RESEARCH_DATA_ROOT="$GRAMMOSAIC_RESEARCH_DATA_ROOT"
export GRAMMOSAIC_VARIABLE_SEARCH_ROOT="$GRAMMOSAIC_RUNTIME_ROOT/data/foundation-search"
export GRAMMOSAIC_LITERATURE_ROOT="$GRAMMOSAIC_RUNTIME_ROOT/library"
export CUDA_VISIBLE_DEVICES=-1
mkdir -p -m 700 "$GRAMMOSAIC_RUNTIME_ROOT"
```

## 准备研究资料

首次安装按顺序执行。若已安装完整的公开数据（含地理关联 v2），将上面的数据路径指向该目录，跳过第一条。已有共享文献库时设置相应的 `GRAMMOSAIC_LITERATURE_ROOT`，跳过第三条。

```bash
.venv/bin/python -m research_data.preprocessing.prepare_public_data "$GRAMMOSAIC_RESEARCH_DATA_ROOT"
.venv/bin/python -m scripts.ops.install_data_assets
.venv/bin/python -m research_literature.commands.empty_library "$GRAMMOSAIC_LITERATURE_ROOT"
```

第一次准备公开数据库需要网络和本地空间。准备程序下载固定版本、核对 SHA-256，并生成六个数据库、变量发现资料与三类跨库关联。已有原始压缩包时可传入 `--archive-cache /path/to/databases`。[数据准备说明](../../../research-data/README.md)

`install_data_assets` 先检查六库及关联，再按资料指纹生成变量关键词索引。安装时分别查询测量定义和已关联的来源原文。再次安装会核验已有文件。若发现文件损坏，请在独立的新目录重建，验收后再将服务的 `GRAMMOSAIC_VARIABLE_SEARCH_ROOT` 切换到新目录。启用语义检索的安装还需在新目录准备对应的向量版本。

空文献库支持目录与检索请求。语义检索另外需要编码依赖、模型权重和向量索引。浏览工作台不需要代码沙箱。实际执行研究代码需要 Linux、允许创建沙箱所需的命名空间，以及可执行的 `/usr/bin/bwrap` 和 `/usr/bin/prlimit`。使用 R 的方法还需安装 R 及相应扩展包。[检索环境](commands.md#启动与安装) · [统计方法与依赖](../../../research-methods/README.md)

## 配置、初始化与启动

先在 API 终端设置私有邀请码。未设置时注册关闭。可使用下列命令交互输入，避免把值写入仓库或 shell 历史。

```bash
read -rs -p '本机注册邀请码 ' GRAMMOSAIC_REGISTRATION_INVITE_CODE
echo
declare -x GRAMMOSAIC_REGISTRATION_INVITE_CODE
```

研究助手通过持续会话调用 GPT-6.3 Astra（高推理强度）。运行 API 的操作系统账户需要安装支持该模型的 Codex CLI，并完成登录。本机入口固定使用当前任务下的 `cli-state/development`。正式发布使用部署运行根目录下的 `cli-state/production`，需单独登录。检查登录后还需确认模型授权、网络访问和线程状态的持久存储。浏览器用户通过工作台账号登录。邀请码和 CLI 登录状态存放于各自的私密位置。[配置示例](../../.env.example) · [模型连接](operations.md#模型连接)

```bash
.venv/bin/python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"
mkdir -p -m 700 "$GRAMMOSAIC_RUNTIME_ROOT/cli-state/development"
CODEX_HOME="$GRAMMOSAIC_RUNTIME_ROOT/cli-state/development" codex login
CODEX_HOME="$GRAMMOSAIC_RUNTIME_ROOT/cli-state/development" codex login status
.venv/bin/python -m uvicorn scripts.ops.serve_workspace:create_development_app --factory --host 127.0.0.1 --port 9022 --no-access-log
```

在第二个终端进入同一应用目录，运行 `npm --prefix frontend run preview`。打开[本机工作台](http://127.0.0.1:5187/)，用邀请码注册并登录。Vite 将同源 API 请求转发到 `127.0.0.1:9022`。

重启时恢复上面的目录和环境设置，检查 CLI 登录，分别运行 Uvicorn 和前端预览命令。无需再次初始化数据库、准备公开资料或创建空文献库。
