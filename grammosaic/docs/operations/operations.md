# 运行与恢复

内部部署使用 **9019** 同时提供前端和 API。新机器的首次安装见[部署指南](install.md)。
只在用户明确要求后启动或发布，文档更新不启动服务。研究数据库和实际产物保持原位。

本地端口转发可使用任意端口：浏览器访问 localhost、127.0.0.1 或 ::1 时，写请求的 Origin 必须与请求 Host 同源；其他站点仍使用显式允许地址。若代理改写 Host，则在 `extra_browser_origins` 配置浏览器的确切地址，不信任任意转发头。更换主机名后需在该地址重新登录，原账户与研究不变。

变量／文献语义检索使用已安装的 CUDA 模型。启动应用前设置 `CUDA_VISIBLE_DEVICES` 为选定的一张 GPU（如 `CUDA_VISIBLE_DEVICES=1`），不能让服务同时看见全部 GPU；选卡前查看实际占用。部署服务启动后，在后台加载现有变量索引、嵌入模型和重排模型，页面与登录不等待模型加载。助手栏通过 `/api/retrieval/status` 显示实际初始化阶段、已用时间和失败状态；未就绪的语义请求与预热共用资源锁，加载完成后复用同一实例。它不更换模型或重建索引，未配置单张 GPU 时初始化会明确失败，词汇检索仍可独立使用。

## 初始化与开发

先按[隔离开发环境](commands.md#隔离开发环境)设置 runtime、数据库和只读资产指针：

```bash
python -m scripts.ops.initialize_workspace --runtime-root "$GRAMMOSAIC_RUNTIME_ROOT"
```

初始化为已有 SQLite 留下恢复点，再创建缺少的表；不种账户、不替换研究。运行已有安装不必重复初始化。
命令入口见[常用命令](commands.md)，当前代码职责见[实现地图](../implementation/architecture.md)。

## 内部发布

在明确发布任务中使用：

```bash
python -m scripts.ops.publish_internal
```

要求系统空闲时才发布，可追加 `--if-idle`。脚本在构建和校验完成后、停止现有服务前，只读核对助手任务、样本准备、建模与单独发起的诊断、代码运行，以及正在处理的上传文献。发现排队、执行中或正在停止的工作时退出，现有服务继续运行。

停服期间可用 `--build-only --if-idle` 构建完整恢复候选。该命令保存冻结软件、校验清单与一致的 SQLite 备份；PM2 定义及当前指针由独立的切换操作管理。

首次部署或换卡时用 `CUDA_VISIBLE_DEVICES` 指定选定的 GPU。后续发布若未显式选卡，沿用当前 PM2 服务定义中保存的设备。校园网或其他直连地址使用 `GRAMMOSAIC_EXTRA_BROWSER_ORIGINS` 显式配置，localhost 同源端口转发不需逐个登记。

发布使用锁文件在空目录执行 `npm ci --offline`。迁移环境或更新锁文件后，应使用发布账户和相同的 npm 缓存复验离线安装。

清单中的 `release` 与最终版本目录同名。构建在临时目录完成。依赖安装、前端构建失败或因研究活动延期时，临时目录自动清理。软件校验通过、数据库备份与清单写入完成后，脚本将完整版本移入 `runtime/releases/<版本>/`，再切换 `runtime/current-release` 并启动 PM2 的 `grammosaic-internal`。

旧标签页通过原来的指纹文件名读取报告、来源阅读器和图表模块。发布时将当前版本和候选版本的 Vite 指纹资源硬链接到 `runtime/web-assets/`，相同内容只需一份；同名异内容会在停服前终止发布。该目录仅保存公开前端静态文件，与账户、上传和 API 分离。每次打开工作台都重新读取入口 HTML。报告、来源和图表模块遇到临时网络故障时可在原位置重试，使用当前标签页所属版本的资源地址，保留讨论草稿。备份与完整性核查在旧服务仍可读写时完成，备份是当时的一致快照。空闲发布在切换前再次核对任务。PM2 单进程交接仍有短暂连接间隔，原标签页及草稿可继续使用。

版本目录包含应用和三个科研子项目的运行包、启动脚本、前端静态文件、部署配置、校验清单与数据库恢复点。浏览器和报告导出共用同一份地图底图。前端构建依赖、源码及测试夹具留在开发和构建环境。
固定数据、模型及研究存储共用维护中的安装，凭据由外部环境文件加载。应用使用一个 worker；只转发 9019。
发布仅更新软件，不安装或重建科学资产，也不重绑定已保存研究。需要更新资料时单独使用资产安装命令。
发布代码失败时可以回退代码指针，不能据此自动回退数据库或丢弃后来写入。

切换或启动失败时，脚本恢复原软件指针和 PM2 配置，重新启动原服务，并保留当前研究数据库。带内容哈希的前端静态资源允许浏览器缓存，入口 HTML、API 和错误响应继续使用 `no-store`。

构建候选发布后逐项核对随包技能的内容摘要并读取注册分节，检查通过后才进入停服切换。修改技能时同步更新其版本和注册清单。

## 模型连接

默认接入 PARATERA，使用 `GRAMMOSAIC_MODEL_PROVIDER=paratera`、`PARATERA_API_KEY`、`DeepSeek-V4.1-Flash` 和 `https://llmapi.paratera.com/v1`。显式选择 `GRAMMOSAIC_MODEL_PROVIDER=deepseek` 时，使用 `DEEPSEEK_API_KEY`、`deepseek-flash` 和 `https://api.deepseek.com`。两家服务的凭据分别选择，缺少所选服务密钥时不回退到另一家。

明确要求临时替身的内部发布可使用 `python -m scripts.ops.publish_internal --codex-sol`。该发布用服务器上已登录的 Codex CLI 运行 GPT-6.2 Sol，每个步骤使用临时会话。工具由 Grammosaic 原有执行层处理，Codex 子进程仅返回回复或工具请求。此模式提供回复与应用内工具反馈，不提供原供应商的用量统计或原生联网。默认发布命令仍使用配置的供应商。

两种接入均使用原生 Responses、strict schema、工具反馈与思考项接续，默认思考设置为 `high`。网页搜索与读取默认关闭。DeepSeek 官方接入可通过 `GRAMMOSAIC_DEEPSEEK_NATIVE_WEB=true` 显式开启。连接配置在进程初始化时读取，已发布9019使用冻结的 `deployment.json`。双方密钥均从配置序列化与发布文件中排除。

模型连接失败应报告实际错误，不自动切换供应商、模型或付费接入。修改服务连接配置或重启、发布均按当前任务授权执行；应用首页和检索正常不代表研究模型可调用。

独立网页检索与主模型分开配置。9019 使用 PARATERA 推理时，在部署环境设置 `GRAMMOSAIC_STANDALONE_WEB_ENABLED=true` 并在私密环境中提供 `DEEPSEEK_API_KEY`，即可注册 `web.search`、`web.fetch`。发布会冻结开关值，启动时读取凭据。普通开发环境默认关闭。检验 Fetch 时同时核对阅读范围，只有标题的成功响应只支持页面身份核查。搜索返回的索引项与实际取得的网页段落分别保存，来源按研究归属读取。

## 恢复数据库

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
