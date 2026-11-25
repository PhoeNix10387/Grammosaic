# 第七篇：环境配置与应用装配

[全书目录](README.md) · 环境、存储与应用装配 · 2026-11-02

研究内Python／R、直接文件输入、后台代码、原生图形与报告已接通。源码默认模型与实际部署配置分开；维护中的应用通过外部凭据连接模型服务，当前连接与发布情况见[状态](../status.md)。

本篇说明当前安装与应用组织，不将其作为最终架构或商业部署要求。研究空间帮助少量受邀研究者区分自己的内容；
后续若完整研究需要改变研究对象、任务或交互，应一起调整相应实现。保留正常运行、事实准确和必要访问边界，
工程投入按科研用途衡量。整体目标与待讨论需求见[项目指南](../README.md)和[研究流程稿](../design/requirements.md)。

本篇说明如何把源码、固定资料、账户数据库、助手与前端组合成可运行的 Grammosaic。复现分为安装依赖、连接已有资产、初始化独立研究存储和装配应用；统计方法与资料加工分别见第二篇，助手与界面分别见第三、四篇。研究检查使用独立数据库，复用安装资产；浏览器可通过文件转发到实际 TestClient，无需开放监听端口。这样的检查不等于已经发布到 9019。

## 第 15 章：运行环境与配置

本章列出运行时版本、配置的实际名称与默认值，以及不同目录所保存的对象。正确复现需要同时具备程序依赖和科研资产；仅安装 Python 包不能得到变量目录、文献索引或数值计算环境。

### 15.1 Python、Node 与前端依赖

开发安装同时安装相邻的research-data、research-literature和research-methods及应用。research-methods 0.1.0使用NumPy、SciPy、Pydantic，数值执行复用已有R／INLA环境，隔离代码执行只读暴露其实际包目录，使用当前应用所选包。发布脚本冻结三个基础包的代码及方法包所含 R 资源（含共享空间组件和通用 PSIS-LOO 入口），数据与文献资产通过部署配置中的明确路径只读提供。临时快照验证实际导入来自快照内代码，独立方法wheel也可脱离Grammosaic源码导入。当前独立化收尾完成源码与隔离验证，尚未发布服务。

后端以 Python 3.12 为运行环境，前端使用 Node 24。Python 依赖声明版本区间，前端主要依赖声明具体版本；这些声明与机器上最终安装的完整环境是不同层次的信息。

| 层次 | 版本或约束 | 源码中的职责 |
|---|---|---|
| Python | `>=3.12,<3.13` | 应用、数据、助手与数值任务编排 |
| FastAPI / Uvicorn | `>=0.135,<1` / `>=0.41,<1` | HTTP 契约与 ASGI 服务 |
| Pydantic / pydantic-settings | `>=2.13,<3` / `>=2.15,<3` | 请求、结果与配置验证 |
| SQLAlchemy | `>=2.0,<2.1` | SQLite 对象持久化和事务 |
| NumPy / SciPy | `>=2.3,<3` / `>=1.18.1,<2` | 数值数组、稀疏矩阵与计算支持 |
| Starlette / markdown-it-py | `>=1.6,<2` / `>=3,<5` | 应用直接使用的 HTTP 支持与正式报告 Markdown 解析 |
| OpenAI Python SDK | `>=3.6,<4` | 模型服务适配器使用的客户端依赖 |
| pycldf / PyYAML | `>=1.43,<2` / `>=6,<7` | 来源数据与结构化描述读取 |
| PyMuPDF | `>=1.24,<2` | PDF 相关能力 |
| React / React DOM | `19.1.1` | 工作台组件和浏览器渲染 |
| TypeScript / Vite | `5.9.2` / `7.3.6` | 类型检查、开发与静态构建 |
| PDF.js | `6.3.289` | 浏览器 PDF 阅读 |

Python 声明见 [pyproject.toml](../../pyproject.toml)，前端声明见 [package.json](../../frontend/package.json)。开发依赖还包括 pytest、httpx、Ruff、Vitest、Testing Library 和 OpenAPI 类型生成器。R/INLA、GPU 推理依赖和固定模型资产另有安装要求，不由上述 Python 表完整覆盖。

关系模型的 PSIS-LOO 依赖 R 包 `loo`；当前维护环境安装版本为 2.10.1，随结果记录实际版本。它安装在现用 Grammosaic Conda 环境的 R library，运行时不自动下载包。

自由代码使用维护环境中的 Python 和 R。2026-11-25 在实际隔离执行器中检查：Python 可导入 NumPy、SciPy、pandas、scikit-learn 和 research_methods，现已验证 statsmodels 公式回归、PyMC 采样和 ArviZ 后验诊断。R 可加载 stats、MASS、Matrix、survival、INLA、loo 和 posterior，未能加载 nlme、mgcv、lme4、ordinal、mice、ape、brms 或 ggplot2。小型合成样本上的 R 基础回归、MASS 稳健回归及 INLA Gaussian 拟合均成功。该清单描述此安装的能力；其他部署及后续版本应以执行器实测为准。

Python 维护环境采用 statsmodels 0.15.0、PyMC 6.4.0、ArviZ 1.3.0 和 Numba 0.68.0。使用全新隔离临时目录中的 48 条合成观测核对公式回归、双链 NUTS、R-hat、有效样本量和逐观测后验预测。新安装须使用与 NumPy 兼容的 Numba，单纯验证 import 无法覆盖采样路径。原生交互图仍从工作台数表生成。

### 15.2 使用维护中的开发环境

`scripts/dev/env.sh` 负责选择项目已有的 Python 和 Node 环境，并读取仓库外的私有凭据文件。它不下载依赖、不创建 Conda 环境，也不安装 Node。

在仓库根目录执行：

```bash
source scripts/dev/env.sh
```

脚本核对当前 Python 的实际环境路径，使用 `${GRAMMOSAIC_CONDA_ROOT:-$HOME/.local/miniforge3}/envs/grammosaic`；其他 Python 3.12 环境不会被误当成项目安装。随后检查 Node，不是24时通过 NVM 选择24，激活失败明确报错。R 使用维护环境的现有安装。MinerU环境由文献子项目维护，解析时显式使用 `../research-literature/.venvs/mineru/bin/` 下的解释器或命令，权重位于 `../model-assets/mineru/`，通过原生`MINERU_MODEL_BASE_DIR`指定。

依赖声明、锁文件和已安装环境分别表示支持范围、解析结果与本机实际版本。新增依赖同步维护声明和锁文件；开发入口不自动安装。报告用的 Markdown 解析器及数值代码直接使用的 SciPy 属于运行依赖。定向检查与安装命令集中在[常用命令](../operations/commands.md)。

凭据文件优先取 `GRAMMOSAIC_SECRETS_FILE`，否则取 `${XDG_CONFIG_HOME:-$HOME/.config}/grammosaic/secrets.env`。文件存在时加载其中的环境变量；密钥不写入手册、源码或版本库。开发检查通过 `GRAMMOSAIC_RUNTIME_ROOT` 选择任务存储，不写主账户库。保存研究位置见[资源说明](../operations/resources.md#保存研究)。

### 15.3 配置字段与环境变量

`ResourceConfig` 是应用配置入口。字段通常对应 `GRAMMOSAIC_` 前缀的环境变量，也读取当前工作目录的 `.env`；模型密钥分别使用 `DEEPSEEK_API_KEY` 和 `PARATERA_API_KEY`，由 `model_provider` 选择当前服务。配置对象创建后冻结，修改环境变量不会自动改写已经运行的服务对象。

| 字段 | 环境变量 | 默认值与含义 |
|---|---|---|
| `environment` | `GRAMMOSAIC_ENVIRONMENT` | `development`；可选 `test`、`production` |
| `runtime_root` | `GRAMMOSAIC_RUNTIME_ROOT` | 项目根目录下 `runtime`；账户状态与运行产物的默认根 |
| `data_root` | `GRAMMOSAIC_DATA_ROOT` | 项目根目录下 `data`；固定资料与索引根 |
| `models_root` | `GRAMMOSAIC_MODELS_ROOT` | 相邻`model-assets/huggingface/hub`，不随`data_root`改变 |
| `session_lifetime_hours` | `GRAMMOSAIC_SESSION_LIFETIME_HOURS` | `72`；允许 1—720 小时 |
| `registration_invite_code` | `GRAMMOSAIC_REGISTRATION_INVITE_CODE` | 私密配置中的注册邀请码；未配置时关闭注册，不写入部署快照 |
| `extra_browser_origins` | `GRAMMOSAIC_EXTRA_BROWSER_ORIGINS` | 空元组；附加允许发起写请求的浏览器来源 |
| `research_data_root` | `GRAMMOSAIC_RESEARCH_DATA_ROOT` | 相邻`research-data`；当前来源准备库、发现资料及固定关联 |
| `literature_root` | `GRAMMOSAIC_LITERATURE_ROOT` | 相邻`research-literature/library`；文献目录及所选发布资产 |
| `variable_search_root` | `GRAMMOSAIC_VARIABLE_SEARCH_ROOT` | 空时使用`runtime_root/data/foundation-search`；应用变量检索资产 |
| `database_url_override` | `GRAMMOSAIC_DATABASE_URL_OVERRIDE` | 空；显式指定账户与研究数据库连接 |
| `model_provider` | `GRAMMOSAIC_MODEL_PROVIDER` | `paratera`；可显式选 `deepseek` |
| `deepseek_api_key` | `DEEPSEEK_API_KEY` | 官方密钥；从私有环境提供 |
| `paratera_api_key` | `PARATERA_API_KEY` | PARATERA 密钥；从私有环境提供 |
| `deepseek_model` | `GRAMMOSAIC_DEEPSEEK_MODEL` | `deepseek-flash` |
| `deepseek_base_url` | `GRAMMOSAIC_DEEPSEEK_BASE_URL` | `https://api.deepseek.com` |
| `deepseek_native_web` | `GRAMMOSAIC_DEEPSEEK_NATIVE_WEB` | `false`；显式开启仅对 DeepSeek 官方接入生效 |
| `paratera_model` | `GRAMMOSAIC_PARATERA_MODEL` | `DeepSeek-V4.1-Flash` |
| `paratera_base_url` | `GRAMMOSAIC_PARATERA_BASE_URL` | `https://llmapi.paratera.com/v1` |
| `assistant_reasoning_effort` | `GRAMMOSAIC_ASSISTANT_REASONING_EFFORT` | `high`；可显式选择`none`，不按任务自动切换 |

路径配置的派生规则见 [config.py](../../grammosaic/config.py)。例如，未设置数据库覆盖时：

```text
database_url = sqlite+pysqlite:///<runtime_root 的绝对路径>/state/accounts.sqlite3
```

因此，更改 `runtime_root` 可以隔离默认账户库，但已经设置的 `database_url_override` 优先。安排独立开发运行时应同时检查这两项；不能仅凭输出目录不同就认为账户库已隔离。

### 15.4 固定资料、安装指针与运行产物

科研资料按原始来源、可读取加工资产与某次研究产物分开保存。复现时应先明确缺的是哪一层；读取已有结果通常不需要重新下载数据或重建索引。

| 路径或配置属性 | 保存内容 | 复现时的用途 |
|---|---|---|
| `<research_data_root>/databases/<database>/prepared/` | 六源准备库及结构化发现资料 | 当前变量、原观察、定义和来源内容读取 |
| `<research_data_root>/associations/` | 对象对应、Area和语言—社会配对 | 复用固定关联，研究内选择实际范围 |
| `<variable_search_root>/current.json` | 选定的变量语义检索资产 | 默认在`runtime/data/foundation-search/`，同目录另存来源绑定的关键词索引 |
| `<literature_root>/current.json` | 当前文献发布指针 | 选择目录、正文、分块与检索资产 |
| `../model-assets/huggingface/hub` | 共用的固定模型权重 | Qwen嵌入与重排，应用和文献生产共同读取 |
| `../model-assets/mineru` | 文献解析模型权重 | Torch小模型与Q8_0 VLM |
| `runtime/data/retained-foundation/`及旧研究保存的来源路径 | 已有产物所绑定的旧资料 | 只读保留，不作为新研究的来源入口 |
| `runtime/state/accounts.sqlite3` | 账户及研究状态 | 研究归属、当前方案、任务和结果句柄 |
| `runtime/preparations/<job>` | 准备任务对应产物 | 研究拥有的准备与可读表绑定 |
| `runtime/modeling-foundation` | 保存的科学计算资产 | 原模型输入、运行与结果读取 |
| `../research-literature/.venvs/mineru` | 独立安装的 MinerU 4.0.7 | 文献解析与后处理，不按缓存删除 |

文献专属编码计划、WALS入库工作目录及解析／检索评测统一放在`research-literature/runtime/production`与`evaluations`，具体清单见[资产边界](../../../research-literature/docs/assets.md)。应用的HTTP／Agent接合检查、研究阅读和知识采用留在Grammosaic。维护从文献子项目入口执行，`batch_mineru`默认使用包内解析执行器，`watch_refinement`默认读取包内解析健康状态，不再需要缺失的外部配套脚本。真实新解析需另行核查模型资源，当前资产整理只验证读取与模拟生产接续。

运行资料按[用途分类](../../runtime/README.md)维护。任务检查使用隔离的 `runtime/development/<task>/`，结束后清除重复 HTTP 响应、浏览器配置、测试缓存和构建副本。实际研究库、模型输入、结果、原始模型请求及有持续用途的报告保留。旧发布目录可只保留数据库恢复材料和来源说明，软件从当前源码重新构建；这种清理不改变科学输入或结果身份。

独立对照研究集中在 `runtime/research/comparisons/`，原始未登记资料集中在 `data/research-inputs/`。资料收拢只改变存放位置，不自动注册测量、重建文献索引或恢复旧账户。旧软件和运行包装删除，实际计算产物及来源记录继续保留。原账户级整包备份只保留最近一份完整文件，旧定时任务已停止；当前恢复操作仍需明确选择数据库与软件版本。

`ResourceConfig.edge_tree`与`prepared_root`仍供旧冻结来源读者定位原资料；当前准备使用research-data的EDGE及关联产物。普通装配使用FoundationCatalog与FoundationData，不注入固定研究案例。资源盘点命令沿当前科研基础及应用检索目录读取统计，不加载向量或重建资料。

完整资产说明见 [安装资源](../operations/resources.md)。安装指针可能含本机路径；迁移到另一台机器时，应按安装工具调整指针与资产位置，保留原来源和结果身份。

### 15.5 独立数据库初始化

初始化脚本创建缺失的账户表和工作台表，不预置用户，也不替换已有研究。日常应用启动只检查表是否存在，建表是明确的安装步骤。

为独立开发存储初始化的示例：

```bash
source scripts/dev/env.sh
export GRAMMOSAIC_RUNTIME_ROOT="$PWD/runtime/development/my-task"
export GRAMMOSAIC_DATABASE_URL_OVERRIDE="sqlite+pysqlite:///$GRAMMOSAIC_RUNTIME_ROOT/state/accounts.sqlite3"
python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"
```

示例显式覆盖数据库路径，防止继承其他 shell 或 `.env` 中的数据库设置。应用开发还需按[开发命令](../operations/commands.md#隔离开发环境)配置当前科学资产的只读指针。脚本仅接受文件型 SQLite；若目标文件已经存在，先使用 SQLite backup API 在该配置的 `runtime_root/backups` 下保存副本，再执行缺失表创建。它不实现任意旧表的字段迁移，`create_all(checkfirst=True)` 也不会自动修改已存在表的结构。

数据库连接使用 `foreign_keys=ON`、`busy_timeout=15000` 和 WAL。会话上下文负责关闭连接，事务提交由业务服务决定；不能把退出 `Database.session()` 当作自动提交。实现见 [初始化脚本](../../scripts/ops/initialize_workspace.py)和 [Database](../../grammosaic/platform/database.py)。

开发服务通过 `scripts/dev/run_api.sh` 使用当前源码与前端构建，在9019提供完整工作台。入口检查隔离 runtime 和数据库，不依赖旧发布配置，也不在启动时触发检索预热。正式发布工厂仍按部署配置启动并预热已安装的检索模型。两种入口共用 `create_app`。启动或发布均需明确授权。

## 第 16 章：应用组合与 HTTP 边界

本章沿 `create_app` 解释各领域如何成为同一个研究系统。共享应用负责身份、持久化和动作装配，领域服务提供科学事实；前端和助手通过这层读取同一研究的同一结果。

### 16.1 服务构造顺序

应用工厂先构造账户与研究服务，再把准备、建模、助手、来源导航和研究动作接入同一个对象图。数值执行器使用独立线程池，避免把拟合本身放到普通 HTTP 请求处理逻辑中。

```text
ResourceConfig
  ├─ Database → AuthService
  ├─ FoundationCatalog（当前变量目录）
  └─ ResearchService
       ├─ AssistantRuntime
       ├─ PreparationService ← DataAssets
       ├─ RelationshipService ← PreparationService + numerical_pool
       ├─ FrozenReviewService ← 准备与关系服务
       ├─ NavigationService ← 助手保存产物 + 关系服务
       ├─ ContinuityService ← 关系服务 + 导航
       └─ ResearchActionService ← 关系服务 + 助手运行时
```

`numerical_pool` 在工厂中设为 `ThreadPoolExecutor(max_workers=1)`，线程名前缀为 `numerical`。这是应用数值任务的执行并发，不是 INLA 内部计算线程数，也不是 DeepSeek 并发。三种配置影响不同资源，复现时应分别理解。`research/code.py`的后台代码任务复用此数值池，默认同步30秒、同步最多120秒、后台最多3600秒；没有独立的CodeService或另一套执行队列。

部分服务同时挂到 `researches` 对象上，使助手工具能够使用与 HTTP 相同的共享动作。源码入口是 [http.py](../../grammosaic/app/http.py)；详细研究与任务字段定义见 [应用文档](../implementation/app/README.md)。

当前选择没有另建状态引擎：`ResearchRecord.payload` 保存当前目标及来源、带对象指向和修订的专业指导、背包排除理由与方案选择理由，现有 `ProposalRecord` 保存待采用内容。共同操作位于 [choices.py](../../grammosaic/research/choices.py) 与 [workspace.py](../../grammosaic/research/workspace.py)。HTTP 和助手都通过这些操作保存、读取、采用；类型沿 OpenAPI 生成到前端。目标仍只有 `question` 一处当前文本；指导撤回不删除原记录，但助手与新报告默认只取当前有效内容。采用方案建议只更新明确字段，再交给唯一方案保存逻辑处理准备／输入关联。试验保存使用 save_trial_materials，仅建立材料引用，不改变方案；方案选择已保存材料后再执行。

具体分析归属存于同一研究的 `payload.analyses`，实现见 [analyses.py](../../grammosaic/research/analyses.py)。`ResearchAnalysis` 保存标题、问题和 `workspace_plan_ids/relationship_plan_ids/code_run_ids/visualization_ids`；原对象继续保存材料、输入、方法、来源和结果，不复制进目录。首次保存方法或开始代码工作可自动登记；明确传入 `analysis_id` 则追加同分析对照。独立领域图不必归入分析。实际编译、准备后的后台接续及同样本对照都在保存执行规格时登记原方法归属；清除当前方法的执行句柄不删除旧运行关联。

HTTP 的研究读取与助手研究概览共同返回该目录，分析列表／单项读回和显式归入沿 `/analyses`。`CodeRun.analysis_id` 在读取边界从目录投影，原请求和幂等身份仍按实际保存值。前端打开、收起与选择方法／执行／结果只更新 `ViewState`；不会创建科学执行或改变归属。少量旧浏览字段仍在契约中，但现行界面不再提供固定方案／结果入口。

未完成委托也保存在同一 `ResearchRecord.payload.delegations`，实现见 [delegations.py](../../grammosaic/research/delegations.py)。普通`research`委托不要求材料或方案，创建初始发现任务时在同一事务保存原始输入及委托关联。`PreparationRow`／`RelationshipJobRow` 的 binding 和接续 `TaskRow` 携带同一委托 ID；后台完成后沿原队列继续。普通研究不被标成仅能解释结果的只读交付，一轮答复完成后仍保留委托，等待后台或专业回答分别保留实际状态。

原请求、可空的当时方案、对象指向、等待内容及实际结果随研究落盘，没有新增表或调度器。前端依据委托和任务一起判断正在执行还是可继续；无方案也可停止并明确恢复，旧任务不能越过停止或接管后的状态写回。普通研究沿同一委托保存最终报告并完成交付，科学上何时足以收束由实际研究判断，不由固定模型数量决定。

专家回答已保存问题时，原任务与接续任务沿同一委托交接。在同一写事务内，活动旧任务标为停止并提升执行代次，新任务保存实际原话、原问题与原委托；提交后才取消旧模型请求并调度新任务。旧模型取消或迟到不能再写入当前状态，真正的服务失败仍报错。这里的“停止旧轮次”不取消整项研究，也不删除原产物。

从兴趣或所选材料启动均使用普通 `research` 委托，无须预建方案。`initial_materials` 保存原选择，实际方法沿 targets 记录，最终报告在 `ReportRow.payload.final_for_delegation_id` 保存委托关联。持续研究任务的 `background_delivery` 为 false，可在原请求内继续工作；局部只读说明仍为 true。后台来源保持 `host_continuation`，保存后才排队，最终报告关联和委托完成状态在同一短事务提交。

research技能入口在持续研究任务加载，详细设计、评估和报告组织按需读取；每次原生调用前从已经取得的共同状态刷新本次方案与进展。最终报告工具接收 `ReportDraft`，包含回答、带图发现、过程和限制。文字复用 Claim，图只指定原结果、变量和估计层次；主机解析已读的证据片段，从报告本次已加载的原结果绘图，不接受模型提供数值数组。

各段引用与原对象身份检查后，报告、独特 Claim 对应的 MemoryRow 和完成状态一并提交。报告内容组织在 [report_narrative.py](../../grammosaic/app/report_narrative.py)，图形组织在 [report_figures.py](../../grammosaic/app/report_figures.py)，共同读取及保存仍在 [reports.py](../../grammosaic/app/reports.py)。这三个部分分别承担叙述结构、原读数绘图和持久化；没有新增渲染服务、数据库或数值抽样路径。身份核对使用保存证据与关系记录，普通手动报告仍按已有进度生成。

开放代码产物由 [code_reports.py](../../grammosaic/app/code_reports.py) 读取成功运行的原文件并保存字节及执行依据。原生 `.view.json` 从同一保存 CSV 生成静态 SVG，并保存图形配置、源表身份及执行关系；领域图从原 `Visualization` 生成地图、分类森林、样本或缺失静态图，选择仅用于高亮。图像内嵌，CSV、JSON、文字及其他原文件以自包含下载附件呈现，避免逐行样本与抽样数据挤占正文。预览仅开放下载，不开放脚本或同源权限；下载不依赖运行目录仍然存在。它与原模型图形共用报告，而不是另一份研究结果存储。

实际分析的 `PlanOut.workspace_plan` 保存采用时的方案内容，与可修改的当前方案分开；原输入／结果仍保存真实计算条件。研究记录由原 `TaskRow`、`ArtifactRow` 和 `MemoryRow` 投影，不另建解释存储。报告使用同一记录，并在现有数据库的 `workspace_reports` 表保存生成材料及固定 HTML。即使清除页面内存或重新装配应用，读取原报告也不需要再次解释或计算；该表由前述初始化脚本创建，维护检查使用隔离数据库。

要求的更新针对该条目，建议采用检查相关选择及明确试验内容，不使用全研究总版本阻止无关编辑。来源与成功读取引用在入口核对；停止任务不能迟到写入。重试使用已有操作回执，不增加新队列、审批对象或迁移层。最初接合检查只验证状态关系；其后已按授权用隔离研究和全新模型代劳完成真实拟合、图形纠正与报告，具体范围见[当前状态](../status.md)。

资料／纳入／预测讨论使用当前领域读者。耗时科学读取放在 SQLite 写事务之外，随后短事务核对研究归属、原对象身份和停止状态再保存阅读位置。相同请求在一次操作内复用，避免重复读取；不在事务中重复读取整份科学资料。

### 16.2 启动与关闭时发生什么

应用生命周期先检查存储与恢复中断状态，再开放请求处理。正常启动不调用初始化脚本，也不默认重新拟合研究。

进入生命周期的顺序是：

1. 执行数据库 `SELECT 1`，确认连接可用。
2. 对工作台表执行零行查询，确认预期表可访问。
3. 依次调用开放代码、助手任务存储、准备服务和关系服务的`recover()`。
4. 调用准备资产的`warmup()`。
5. `prewarm_retrieval`开启时启动检索后台预热；模型权重就绪不阻塞页面服务。
6. 进入请求服务阶段。

退出时先处理开放代码恢复，再关闭助手运行时、处理关系任务恢复、等待数值线程池退出并取消尚未开始的future，最后关闭准备服务和数据库。恢复逻辑属于各自服务；调用 `recover()` 本身不等于自动续算所有中断任务。

这些行为位于 FastAPI lifespan 中。仅导入模块或生成 OpenAPI 不会进入 lifespan；因此生成接口描述与真实启动应用的效果不同。

### 16.3 账户、Cookie 与请求来源

浏览器通过会话 Cookie 识别账户，共享路由再按当前用户检查研究归属。写请求还要求允许的 `Origin`；脚本调用时也需理解这一边界。

| 路由 | 动作 |
|---|---|
| `POST /api/auth/register` | 提交账户、密码和必填邀请码，校验通过后注册并建立会话 |
| `POST /api/auth/login` | 登录并建立会话 |
| `GET /api/auth/me` | 读取当前账户 |
| `POST /api/auth/logout` | 失效当前会话并删除 Cookie |

会话 Cookie 名称为 `grammosaic_session`，设置 `HttpOnly`、`SameSite=lax`、路径 `/` 和到期时间；`environment=production` 时启用 `Secure`。没有有效会话时，需认证路由返回 401。

注册邀请码由后端强制核对，页面不携带配置值。缺少邀请码返回422，错误返回403，服务未配置邀请码返回503；这些请求不会创建账户或会话。已有账户登录仍只需账户和密码。邀请码保存在私密环境文件，修改后需重启服务。

默认来源集合含`http://127.0.0.1:9019`、`http://localhost:9019`和`extra_browser_origins`；工厂参数`allowed_origins`可替代此集合。此外，同源localhost／127.0.0.1／[::1]转发允许不同本地端口，但Origin必须与请求Host一致。代理改写Host时需明确配置原浏览器来源。除GET、HEAD、OPTIONS外，缺少有效Origin的请求返回403。这里是写请求来源检查，不能把它当作任意跨域浏览器访问已自动配置好的声明。

冻结读取资产校验失败或句柄撤销使用专用资产变更异常，研究读取边界将其映射为领域资产错误；助手收到 `invalid_reference` 与 `data_asset_changed`，可以说明实际资料已变化。其他宿主 `ValueError` 保持内部错误，不作为用户输入问题或资产变化处理。

普通响应设置 `Cache-Control: no-store`。领域错误通过 `GrammosaicError` 映射为状态码以及 `detail`、`code`，方便界面显示具体失败原因。账户实现见 [accounts/http.py](../../grammosaic/app/accounts/http.py)。

### 16.4 前端构建与同源服务

内部使用由 9019 同时提供构建后的前端和 API，不启动独立 Vite 桥接。前端构建使用：

```bash
source scripts/dev/env.sh
npm run build --prefix frontend
```

该命令先执行 TypeScript 检查，再运行 Vite 构建。发布工厂读取 `GRAMMOSAIC_DEPLOYMENT_FILE` 指定的配置，未指定时读取发布目录的 `deployment.json`，创建 API 后挂载 `frontend/dist`。开发工厂直接读取当前环境配置和本地前端构建，不依赖发布目录。实现见 [serve_workspace.py](../../scripts/ops/serve_workspace.py)。构建不等于发布，启动服务需要明确请求；操作入口见[运行说明](../operations/operations.md)。

### 16.5 HTTP 类型与工具契约的生成

先按[开发命令](../operations/commands.md#隔离开发环境)设置任务runtime与数据库。共享接口以后端模型为来源生成 OpenAPI，前端再从 OpenAPI 生成 TypeScript 类型。更改 API 时应沿此方向更新，避免手工修改生成文件后与后端分离。

```bash
source scripts/dev/env.sh
python -m scripts.dev.export_openapi
npm run generate:api --prefix frontend
```

第一步写入 `frontend/openapi.json`，第二步写入 `frontend/src/shared/api/generated.ts`。工具与技能契约另由 `python -m scripts.dev.export_tools "$GRAMMOSAIC_RUNTIME_ROOT/tool-contracts.json"` 导出；助手工具 schema 与浏览器 HTTP schema 各有消费方，不能因为两者都读取结果就认为请求包装完全相同。

工作台报告由 `app/reports.py` 的 `POST /report` 生成并持久保存，`GET /reports` 返回列表，`GET /reports/{report_id}`读取ReportPreview中的原HTML与元信息；这些路由均位于 `/api/researches/{research_id}` 下。列表使用ReportSummary；助手使用ReportReading读取叙述、结果身份和相关记录，完整材料仅由需要它的内部读者取得。请求和返回类型进入同一OpenAPI。生成复用关系结果与预测检查的原绑定读者，重读只取已保存报告；不增加计算线程、单独数据库或模型客户端。前端生成前保存当前编辑，后续编辑不会修改原报告。

结果读取在同一数据库会话核对研究归属、原输入、已发布结果及执行代次，不再为内部绑定另开嵌套会话。模型比较每侧复用已读输入与结果构建视图，同时保留共同样本、来源和概率／预测检查附属产物的核对。

关键一致性是结果事实：`analysis.result` 的 `data.value` 与 HTTP 的 `OwnedResult.value` 相同。`facts.pointer` 保持领域返回的相对路径；助手引用适配层再组合结果引用和 `#/data/value`，不修改原结果来迎合展示。

### 16.6 从配置追踪一次研究读取

变量候选通过背包接口保存；`plans/{id}` 保存各方案自己的统一采用内容，HTTP 与助手 `workspace.plan.save` 共用 `SaveWorkspacePlan`。
问题／目标、原变量引用、`definition` 与 `outputs` 分别表达五组内容；完整字段说明见[工作台对象](../implementation/app/workspace.md)。采用到方案的社会 X 直接成为解释项，候选仍留背包。共同保存入口复用方法的 `design_defaults`，补齐缺少的起始先验与依赖设置，并按原始／已保存派生定义建立 X 表示；这些值写入方案供用户和助手读取与调整，不是执行时的隐含默认。原二元 0/1 Y 沿原编码设定事件；多类别事件等尚需研究判断的内容仍保留未定。前端文本与助手设计不持久化为两份权威值。
`plans/{id}/prepare` 按明确方案创建资料任务，在提交方案关联后派发；原变量、方案版本、请求集合和实际集合随任务保存。
准备以方案中实际 Y 和启用 X 的保存测量身份核验来源一次，未启用的材料不参与本次准备；活动材料过期仍明确拒绝。助手的 `workspace.plan.prepare` 调用同一服务。原资料准备不要求模型已完整，自动集合的实际解析结果写回方案，供界面和之后设计共用；它不启动拟合。
不同方案可以排队，新的准备不自动停止整项研究的旧任务。修改方案后旧任务仍属于原条件，不会换挂为新方案结果。
`plans/{id}/compile` 只接收操作身份和方案版本，从已保存 `definition` 取得完整选择并绑定原准备。`ResearchDesign` 是内部执行边界的完整类型，不是另一份可编辑状态。当前界面使用 `plans/{id}/start`：一次明确开始，依次检查可复用的就绪模型输入、已保存资料和首次准备；模型定义、原材料与准备绑定未变时直接从原输入接续运行，无准备时自动接续准备、输入和运行；浏览器不再依次编排三次科学操作，不接受临时覆盖规格。
任务原始请求及多对象附件与工作台共用同一份研究内容；阅读位置单独保存。

自然语言开始也沿这条数值链路接续。若方案已有 ready 准备，应用在写事务外读取实际资料并绑定设计，再把同一个准备和原规格交给模型队列；不因用户把探索与执行分成两轮而重新准备。提交时仍核对原方案和准备是否改变或停止。没有准备的首次开始则先创建准备，完成后自动接续。

直接按钮的开始意图使用现有准备绑定和委托保存，来源为 `user_action`，不制造助手任务或用户消息。后台复用 `initial_analysis.resume` 和原数值队列，因此窗口关闭或切页不丢失开始请求。重复原请求返回原回执；停止后新一次明确开始可创建新准备，原停止记录保持。准备、输入、结果和后续解释继续属于实际采用的方案与输入，界面完成提示不自动切换用户正在阅读的对象。

拟合入队前在写事务外读取原冻结输入，提交时核对输入状态、代次、位置与原规格；刚完成输入准备的工作者直接复用已经读出的同份内容。重新开始不会重建仍匹配的输入，已经保存拟合结果时返回原运行；若只是后处理失败，沿原运行的补跑入口处理。停止后的继续须是新的明确请求，迟到回调不自行恢复。

普通任务、用户答复及后台接续先读取当前安装资源身份，再开启短写事务保存任务；不缓存安装清单或在持有 SQLite 写锁时读取这些文件。提交前重查任务／委托状态，原回执重试仍返回原身份。这里解决的是明确可复现的持锁读取；历史超时的具体持锁来源未能从旧日志确定，不能把它写成已经证明的唯一根因。

委托在开始事务中与实际任务共同保存。独立准备 ready 后安排资料概述；完整分析则随准备、输入、运行推进，直到结果保存才安排解释。后台回调核对正在等待的任务与代次，重复回调不重复交付。说明任务、委托关联和准备概述关联先在同一事务保存，提交后才调度助手；创建说明任务失败会回滚这一局部写入，仍保留原产物及未交付原因。自动集合请求和实际集合分别保留，不由模型重新决定。

停止使用现有任务／计算停止入口并同步委托，不接受已停止工作的迟到完成。方法草稿变化后，普通研究委托仍接收原产物和当前内容，并明确原结果的适用输入；限定于原方案的局部交付则等待选择是否继续。标题修改不取消原委托。说明失败不把已成功准备或拟合改为失败，恢复说明也不重算；待答问题沿原交付任务回复。数值完成与向用户交付是分别保存的状态。
对象、请求和停止检查使用隔离存储；连续接口测试可以用合成来源与替身计算检查绑定，真实模型对话和科学计算则单独进行，实际完成程度见[状态](../status.md)。接口见[工作台对象](../implementation/app/workspace.md)。

试验也保存在同一研究中，包含材料草稿、focus和加工草稿。保存试验不计算；执行加工生成产物，保存材料后由方法取用。没有试验整体采用到方案的路径，角色与建模表示仍由具体方法保存。

### 16.7 编辑方案与保存结果的对应

用户可以继续修改同一方案。标题、问题和输出阅读偏好不解除数值绑定；表示／参数变化解除当前执行关联。材料身份、测量来源、材料范围、Y 或集合变化也解除当前准备关联。原准备、数值输入和结果仍可按原对象直接读取，不能换挂到修改后的设置。前端的活动方案只是找到编辑内容的入口，不是重定向结果的依据；保存后准备复用仍有已记录的前端判定缺陷，见[状态](../status.md)。
助手可同时讨论 A 的结果和 B 的设计，工具原产物各自保存实际绑定。解释、记忆和来源导航沿每条引用回查，不通过同一项全局焦点选择数值。

## 第 17 章　复现、运行与实际验证

### 17.1 安装程序与连接科研资源

程序安装解决 Python 和前端依赖，科研资源安装解决源数据、R/INLA、模型权重与索引。两者分别完成，才能运行完整研究能力。

项目已有 Python 3.12、Node 24 和 uv 环境时，Python 可使用维护脚本安装：

```bash
bash scripts/dev/setup.sh
```

它加载`env.sh`后，向当前Python环境可编辑安装相邻的`research-data`、`research-literature`、`research-methods`及本项目的`.[dev]`，不创建账户、不导入科学资源。前端依赖由 `frontend/package.json` 和锁文件管理，安装在该目录；安装操作可能需要软件源访问，文档维护本身不执行这些操作。

科研环境还需要第二篇对应的 R 包、源资料，以及第三篇固定 Qwen 模型。Qwen 权重分别以文献配置 `research_literature.search.profile` 或变量配置 `grammosaic.assistant.variables.retrieval_profile` 的 revision 定位，位于相邻`model-assets/huggingface/hub`；文献由`literature_root/current.json`选择，默认相邻`research-literature/library`。语义检索的软件依赖通过文献包的`[encoding]`额外安装，主开发安装不自动改变Torch／CUDA环境；MinerU使用其独立解释器及`[parsing]`监督依赖。整机科学安装尚未在一台全新机器上独立重演；当前复现说明以源码与维护中的安装为基础，外部资料按[资源说明](../operations/resources.md)取得。

### 17.2 从已有保存研究开始读取

保存读取可以先验证对象链和解释路径，而不重做准备与拟合。领域读取直接使用原目录和内容 ID；应用读取还需要研究归属及其句柄。

数值领域的命令入口为 `scripts.modeling.relationship_path`。示例中的路径与 ID 需取自同一次保存记录：

```bash
source scripts/dev/env.sh
python -m scripts.modeling.relationship_path input /path/to/saved-input --expected-input-id INPUT_ID
python -m scripts.modeling.relationship_path result /path/to/saved-result --input /path/to/saved-input --expected-input-id INPUT_ID --expected-result-id RESULT_ID
python -m scripts.modeling.relationship_path contributions /path/to/saved-input --expected-input-id INPUT_ID --offset 0 --limit 20
```

这些命令分别读取 InputView、ResultView 和贡献页，输出 JSON。`measurement` 子命令另接受 `--variable-id`，用于读取原测量。分页筛选不会改变原模型共同样本。

需要从 HTTP 或助手读同一结果时，再使用已登记的隔离开发研究配置装配 `create_app`。当前安装对象与非秘密配置位置见[当前开发研究](../operations/resources.md)。领域内容 ID 与应用结果句柄不同，API 请求使用相应契约规定的身份。

### 17.3 从新规格到新计算

新计算以完整规格为输入，先生成实际数值对象，再拟合。应用的一次开始会编排这些步骤；命令行则分别提供 prepare 与 fit，便于理解领域边界。

```text
原始固定来源
  → 源内表与变量卡片
  → 完整目录及固定配对
  → 所选变量普通准备与可读表
  → Specification：Y 映射、X 表示、范围、先验
  → prepare_saved：共同样本、矩阵、BM、SPDE、prepared.rds
  → fit_saved：语言级似然、INLA、fit.rds、结果摘要
  → 保存读者：参数、对比、贡献及来源
  → 应用：登记研究拥有的输入、运行和结果
```

CLI `prepare` 接受 `--source`、`--catalog`、`--specification` 和 `--output`；`fit` 接受 `--input`、`--output`、`--expected-input-id`，可选 `--authorization-note`。输出限定在当前工作区 runtime 内，停止回调读取输出目录的 `STOP` 文件。日常用户使用应用的停止动作；手写 STOP 是该命令行路径的实现方式。

本节解释入口，不为手册复现发起新计算。实际重新准备或拟合应对应一个明确的新研究需求；已有原结果继续从 17.2 读取。

### 17.4 接通助手与工作台

助手和前端接在同一共享应用上：前者通过注册工具，后者通过 HTTP。复现时应保持双方读取相同的科学事实与研究状态，再分别实现语言解释和视觉呈现。

按以下顺序阅读实现：

1. 第一篇 3.2—3.4：确定研究、准备、输入、任务、结果的对象联系。
2. 第二篇 5.10、7.14—7.17：实现资料加工、参数映射、数值文件与结果读取。
3. 第三篇 8.7—8.12：装配原用户请求、共同状态、技能、证据和原生工具循环。
4. 第三篇 9.7—9.9：接入正文分块、固定向量和词汇检索。
5. 第四篇 11.13—11.14：实现研究保存、阅读位置和来源返回。
6. 第四篇 12.14—12.15：将成员页、OR 和预测摘要绘制成图，并保留原引用。

内部使用由9019统一提供前端和API，使用已初始化的研究存储和明确的部署配置。独立开发脚本及端口参数见运行说明，不从历史调试端口推断当前服务状态；手册维护不启动服务。

内部发布只更新软件，复用已安装的科学资源，不重建资料或重新绑定已保存的研究。路径配置、数据读者及模型复用由同一应用直接装配，不需要独立开发会话的资源中转层。

### 17.5 怎样判断复现到了哪一层

复现程度由实际完成的能力说明：能读取原结果、能执行新模型、能接通真实助手和能在浏览器完成研究是不同层次。记录具体可用行为，比用单一“复现成功”更便于继续开发。

若仅复现数值读者，可以核对原事件、样本、对比和来源；若复现新的数值执行，需要记录实际输入、模型、参数与输出；若复现助手，还需观察它是否从用户请求取得必要事实并正确接续动作；若复现工作台，需要确认来源返回、图形对象和讨论焦点相符。

当前手册覆盖这些层次的结构、参数、公式和入口。完整预测抽样、真实研究及报告已有具体案例；[第五篇](05-research-practice.md)说明实际过程、人工修复与验证边界。正式专家体验及研究收益评价尚未完成。

## 本篇源码与后续复现入口

本篇覆盖环境选择、配置、资产位置、数据库初始化和应用装配。继续复现时，按第二篇追踪源资料到数值输入，按第三篇追踪模型上下文与工具调用，按第四篇追踪页面状态和图形呈现；完整安装资源仍以对应资产文档为准。

- [配置](../../grammosaic/config.py)、[环境脚本](../../scripts/dev/env.sh)：环境名称、默认值与派生路径。
- [应用工厂](../../grammosaic/app/http.py)、[数据库](../../grammosaic/platform/database.py)：服务装配、生命周期与存储。
- [运行维护](../operations/operations.md)、[安装资源](../operations/resources.md)：独立初始化、恢复及科研资产。
- [命令索引](../operations/commands.md)：按具体功能选择执行入口。

研究选择列表使用独立摘要，不加载完整研究作为列表协议。保存内容不符合当前定义时，列表显式标明不可打开，详情返回明确冲突；不自动转换旧科学状态，也不让一条旧记录阻断其他研究或新建。账户与原内容保持原位，是否删除由用户决定。部署后需区分首页可达与登录态研究读取正常，两者不是同一检查。 浏览器检查应沿已保存方案打开其原准备资料，核对结果的原输入，检查范围预览与讨论对象接续。查看范围和编辑未保存草稿不会改写已保存材料；验证这些读路径无需重新准备或拟合。共享磁盘拥塞可能延迟冷启动和首次结果读取，健康等待超时应与应用启动失败分别判断。

## 材料与原生产物的保存边界

共同研究的 materials 是可编辑材料目录，bag 是有序 ID 列表；名称不是科学身份。服务在方案采用时核对目录中的测量和范围，实际输入、消息与报告保存当时内容。单纯移出不删除目录或研究依据，明确排除以 kind/id 区分范围材料与测量。前端、助手、共享读取和报告收集使用同一表示；旧排除字段、试验角色字段及重复架上材料格式已删除，不增加旧存储兼容读取。具体方法保留采用时快照，通用分析目录关联该方法、代码与图形，两者含义不同，不互相替代。

原生开放图由 `research/code_views.py` 在产物边界核对 CSV 列、有限数值、区间及真实源行；读取 API `/code-runs/{run_id}/views/{name}` 返回同份数据与对象声明。`research/visualization_figures.py` 只渲染保存的领域资料，不重新查询、分配样本或估计参数。前端的选择与报告冻结均不改变原计算输入。旧中间 HTML 脚本桥及 `/view-feedback` 已删除，最终报告文档预览保留。

### 隔离启动与上线验收

上线体检将真实供应商调用与应用正确性分开验证。应用lifespan检查进入实际恢复路径：保存中的助手、准备与代码任务在启动时标记中断或停止，不自动重复原工作；退出关闭执行器。发布测试在隔离路径验证切换、失败回滚和三个科研基础包冻结，不操作实际9019。当前完整覆盖与运行资源限制见[上线前综合体检](../health-check/prelaunch-20261116.md)。

选择助手提出的变量建议时，来源读法在写事务外读取，保存事务内核对并完成材料采用。同operation重复提交保持幂等，不再次读取来源。任务列表返回摘要，后台执行与单任务原快照继续使用完整持久数据。
