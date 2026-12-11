# 运行与恢复

内部部署使用两个独立进程。Caddy 在 **9019** 提供工作台，并将同源的 API 和接口文档请求转发到 **127.0.0.1:9020**。新机器的首次安装见[部署指南](install.md)。
只在用户明确要求后启动或发布，文档更新不启动服务。研究数据库和实际产物保持原位。

本地端口转发可使用任意端口：浏览器访问 localhost、127.0.0.1 或 ::1 时，写请求的 Origin 必须与请求 Host 同源；其他站点仍使用显式允许地址。若代理改写 Host，则在 `extra_browser_origins` 配置浏览器的确切地址，不信任任意转发头。更换主机名后需在该地址重新登录，原账户与研究不变。

变量／文献语义检索使用已安装的 CUDA 模型。启动应用前设置 `CUDA_VISIBLE_DEVICES` 为选定的一张 GPU（如 `CUDA_VISIBLE_DEVICES=1`），不能让服务同时看见全部 GPU；选卡前查看实际占用。部署服务启动后，在后台加载现有变量索引、嵌入模型和重排模型，页面与登录不等待模型加载。助手栏通过 `/api/retrieval/status` 显示实际初始化阶段、已用时间和失败状态；未就绪的语义请求与预热共用资源锁，加载完成后复用同一实例。它不更换模型或重建索引，未配置单张 GPU 时初始化会明确失败，词汇检索仍可独立使用。

## 初始化与开发

先按[隔离开发环境](commands.md#隔离开发环境)设置 runtime、数据库和只读资产指针：

```bash
python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"
```

初始化先备份已有 SQLite，再创建缺少的表和索引。需要在停服期间提前升级正式库时，可以单独执行这条命令。先核对实际数据库路径，设置了 `GRAMMOSAIC_DATABASE_URL_OVERRIDE` 时使用该配置指向的数据库。
命令入口见[常用命令](commands.md)，当前代码职责见[实现地图](../implementation/architecture.md)。

## 内部发布

发布账户需要可执行的 PM2 和 Caddy 2，首次发布从 PATH 查找二者。后续发布可沿用已登记的 Caddy 路径。

```bash
python -m scripts.ops.publish_internal
```

正式发布会保存恢复快照，停止正在运行的服务，补齐正式库的表和索引，再启动新版。直接运行已构建的服务则要求数据库已经具备该版本的结构。隔离发布验收使用独立数据库，升级现有库的结果须在该库上单独核对。

要求系统空闲时才发布，可追加 `--if-idle`。脚本在构建和校验完成后、停止现有服务前，只读核对助手任务、样本准备、建模与单独发起的诊断、代码运行，以及正在处理的上传文献。发现排队、执行中或正在停止的工作时退出，现有服务继续运行。

停服期间可用 `--build-only --if-idle` 构建完整恢复候选。该命令保存冻结软件、校验清单与一致的 SQLite 备份；PM2 定义及当前指针由独立的切换操作管理。

正式发布前的浏览器验收使用两个独立回环端口和新的运行目录。在应用目录载入开发环境后执行：

```bash
python -m scripts.ops.publish_internal --build-only \
  --verification-root "$PWD/runtime/development/cli-release-check" \
  --frontend-port 19289 --backend-port 19290
```

该目录应尚未存在。脚本在其中创建空研究库，构建并校验与正式入口相同的软件。进入其 `releases/<版本>/`，在不同终端用 `bash launch.sh` 和 `bash launch-frontend.sh` 启动 API 与 Caddy。浏览器通过前端端口注册、登录并提问。重启时沿用该版本的启动脚本、研究库及 CLI 账户目录，便可对照任务事件中的线程标识。隔离构建不会切换正式服务指针。

若前一轮已经交付，重启后在原讨论中追问，助手可以接回该研究分支保存的 CLI 线程。若停服时助手仍在工作，启动恢复会将该任务标为“已中断”。用户可在原讨论中点一次“继续”。工作台使用原问题和已保存的研究记录，在新 CLI 线程继续处理同一任务。服务中断期间若未收到模型回执，工作台无法判定上游是否完成该次调用。重启本身不会重发；重试成功后可在任务事件中核对当前代次的 `result`。

首次部署或换卡时用 `CUDA_VISIBLE_DEVICES` 指定选定的 GPU。后续发布若未显式选卡，沿用当前 PM2 服务定义中保存的设备。校园网或其他直连地址使用 `GRAMMOSAIC_EXTRA_BROWSER_ORIGINS` 显式配置，localhost 同源端口转发不需逐个登记。

发布使用锁文件在空目录执行 `npm ci --offline`。迁移环境或更新锁文件后，应使用发布账户和相同的 npm 缓存复验离线安装。

清单中的 `release` 与最终版本目录同名。构建在临时目录完成。依赖安装、前端构建失败或因研究活动延期时，临时目录自动清理。软件校验通过、数据库备份与清单写入完成后，脚本将完整版本移入 `runtime/releases/<版本>/`，再切换 `runtime/current-release` 并启动 PM2 管理的前端 `grammosaic-frontend` 和 API `grammosaic-internal`。脚本分别检查首页、直连 API 和经前端代理的 API，全部就绪后执行 `pm2 save`。账户的开机任务应以同一用户、同一 `PM2_HOME` 和 Node 环境执行 `pm2 resurrect`，迁移时需同步更新该任务。

旧标签页通过原来的指纹文件名读取报告、来源阅读器和图表模块。发布时将当前版本和候选版本的 Vite 指纹资源硬链接到 `runtime/web-assets/`，相同内容只需一份；同名异内容会在停服前终止发布。该目录仅保存公开前端静态文件，与账户、上传和 API 分离。每次打开工作台都重新读取入口 HTML。报告、来源和图表模块遇到临时网络故障时可在原位置重试，使用当前标签页所属版本的资源地址，保留讨论草稿。备份与完整性核查在旧服务仍可读写时完成，备份是当时的一致快照。空闲发布在切换前再次核对任务。进程切换时有短暂连接间隔，原标签页及草稿可继续使用。

版本目录包含应用和三个科研子项目的运行包、启动脚本、前端静态文件、部署配置、校验清单与数据库恢复点。浏览器和报告导出共用同一份地图底图。前端构建依赖、源码及测试夹具留在开发和构建环境。
固定数据、模型及研究存储共用维护中的安装，凭据由外部环境文件加载。API 使用一个 worker。浏览器只需转发 9019。
发布仅更新软件，不安装或重建科学资产，也不重绑定已保存研究。需要更新资料时单独使用资产安装命令。
发布代码失败时可以回退代码指针，不能据此自动回退数据库或丢弃后来写入。

切换或启动失败时，脚本恢复原软件指针和 PM2 配置，重新启动原服务，并保留当前研究数据库。带内容哈希的前端静态资源允许浏览器缓存，入口 HTML、API 和错误响应继续使用 `no-store`。

构建候选发布后逐项核对随包技能的内容摘要并读取注册分节，检查通过后才进入停服切换。修改技能时同步更新其版本和注册清单。

## 模型连接

内部发布入口和开发 API 默认使用服务端 Codex CLI 的 GPT-6.2 Sol 持续会话。新讨论创建线程，符合条件的追问按工作台保存的线程 ID 接续。每个活动任务使用独立的 CLI app-server 进程，在隔离工作目录内以只读权限运行。一轮内多次工具接续共用该进程，结束后释放。沿用原模型线程需要工作台数据库和配套的 CLI 状态目录。工作台执行研究工具并记录每一步的请求和回执。开发入口可显式选择 `GRAMMOSAIC_CODEX_SOL=blind` 做独立会话盲读。[开发命令](commands.md)

浏览器用户通过工作台账户登录。启动服务的操作系统账户需要能执行支持该模型的 CLI，并具备有效登录、模型授权、网络访问和线程状态的持久存储。使用下列目录核对 CLI 登录和 PM2 进程的运行环境，并按实际账户核实使用范围、额度和多人并发容量。CLI 访问真实模型服务；认证或容量错误由任务报告，服务保持配置的模型连接。CLI 登录状态与密钥由服务账户在发布文件之外管理。

CLI 状态保存在当前工作台运行根目录的 `cli-state/` 下。开发 API 使用 `development/`，隔离验收包、测试环境和独立 CLI 试验使用 `test/`，正式发布使用 `production/`。每个目录仅对服务账户开放。子进程使用工作台选定的目录，桌面会话和旧 PM2 定义中的 `CODEX_HOME` 不参与选择。发布清单的 `assistant_runtime.codex_home` 记录发布所选路径。

首次运行时，在相应目录配置登录。以下命令在应用目录执行，示例为正式服务。开发 API 使用其独立的 `GRAMMOSAIC_RUNTIME_ROOT`，并将末级改为 `development`。隔离验收包使用其验证根目录下的 `cli-state/test`。

```bash
cli_dir="${GRAMMOSAIC_RUNTIME_ROOT:-$PWD/runtime}/cli-state/production"
install -d -m 700 "$cli_dir"
CODEX_HOME="$cli_dir" codex login
CODEX_HOME="$cli_dir" codex login status
```

同机已有获准使用的文件登录时，也可单独配置 `auth.json`。会话目录、配置和 SQLite 状态库均由各环境独立创建。重启或更新软件时保持同一工作台数据库和 CLI 状态目录，研究追问即可按原线程接续。

`codex_thread_usage` 是 CLI 报告的线程累计用量。同一线程的多步用量取相邻读数之差，跨轮延续基数。研究准入按未缓存输入加四倍输出核算，一千万为上限。已发送且用量无法核验时暂停后续调用。旧 Responses 接口的回执可独立审计。检查实际模型可用性时，以隔离研究任务收到的模型响应为准。

网页搜索和读取默认关闭。独立的 `web.search`、`web.fetch` 仅在显式设置 `GRAMMOSAIC_STANDALONE_WEB_ENABLED=true` 并提供私密的 `DEEPSEEK_API_KEY` 时注册，调用独立的 DeepSeek 网页接口。发布冻结开关值，启动时读取凭据。搜索索引项与实际取得的网页段落分别保存。

## 恢复研究与模型线程

完整恢复点取自同一停写时刻。停止 API 和后台任务后保存以下两组私有资料。

- 工作台运行目录中的 `state/accounts.sqlite3`（含尚未并入主库的 WAL）、`uploads/`、`code-runs/`、`relationships/` 和 `preparations/`。数据库保存账户、讨论、线程绑定、脚本修订和研究记录，目录保存相应原件、输入和产物。自定义数据库位置的安装应把实际数据库的 SQLite 备份放在恢复点的 `state/accounts.sqlite3`。
- 服务账户的 `CODEX_HOME` 线程状态，包括会话文件与 CLI 自己的数据库。按私有数据管理此目录，登录凭据单独配置。沿用原线程时，应将同一恢复点的 CLI 状态还原到原绝对路径。发布包和公共 Git 仓库均不承载这些资料。

在恢复点以外创建一个新的运行目录。

```bash
python -m scripts.ops.restore_workspace --runtime /private/stopped-snapshot/runtime /private/recovered/runtime
```

使用匹配的软件版本和科学资产，配置应用读取新目录和其中的数据库。恢复后从同一研究打开上传原件、指定版本的脚本和一个已保存的分析表，再从已有讨论追问。原线程缺失时，工作台依据已保存的研究、分支对话和操作回执重建上下文。CLI 未持久化到工作台的内部状态无法据此恢复。

### 单独核查数据库

普通 SQLite 文件连接在首次初始化时创建所需父目录。使用 SQLite 文件 URI 检查已有库时，可指定 `sqlite+pysqlite:///file:/absolute/path.sqlite?mode=ro&uri=true`。此连接按 URI 打开目标，沿用原库的日志模式；目标缺失时返回打开失败。

```bash
python -m scripts.ops.restore_workspace runtime/backups/CHOSEN.sqlite3 runtime/recovery/inspected.sqlite3
```

目标必须是新文件。确认所需内容后停止对应应用，再通过 `GRAMMOSAIC_DATABASE_URL_OVERRIDE` 选择恢复库；不覆盖活动 WAL。
代码版本与数据库结构需要匹配。恢复旧研究状态是单独决定，不是维护命令的默认动作。
`python -m scripts.ops.inspect_state` 可查看表名与计数。

### 回滚基线与数据来源

下次发布以切换前的 `runtime/current-release` 及其 PM2 定义作为自动回滚基线。停服期间更新该基线时，先核对候选清单、恢复库和部署配置，在临时回环端口使用隔离研究库验证冻结包的启动入口、前端静态资源和 API，再原子替换指针。保持 PM2 停止即可继续离线维护。

当前基线通过 `research-data` 读取六源及三类关联，变量检索与任务版本记录共用当前检索根。复核历史部署时，通过 `GRAMMOSAIC_DEPLOYMENT_FILE` 显式选择独立配置及与该版本对应的数据快照。
