# 运行维护入口

在四项目仓库根目录执行 `source grammosaic/scripts/dev/env.sh || exit 1`，再执行 `cd grammosaic`。使用 `python -m scripts.ops.inspect_state` 只读查看所选数据库的表名、账户与会话数量。该命令不返回任务状态，不创建应用或加载检索模型，也不输出私有记录与环境变量值。核对资料来源与检索索引使用 [inventory_resources](../../docs/operations/operations.md#核对资料和检索)，可指定已发布版本的配置。

初始化研究存储使用 `python -m scripts.ops.initialize_workspace`，开发时先按[开发命令](../../docs/operations/commands.md#隔离开发环境)设置独立数据库与只读资料指针。初始化、重置、制作私有快照和从当前安装恢复前，先停止对应的服务和后台进程。命令按运行目录和实际数据库路径核对占用情况。

`restore_workspace --snapshot` 从停写的运行目录建立私有研究快照，包含一致的数据库副本、公开导入的 ZIP 整包、登记的原件和成员、脚本、输入与成果。单独恢复 SQLite 或使用 `--runtime` 恢复整个工作区时，须用 `--current` 指向停写的当前安装或经核实的最新独立删除记录。命令在副本上落实删除研究和撤回笔记的决定，清除旧会话，检查通过后才创建目标。见[恢复研究与模型线程](../../docs/operations/operations.md#恢复研究与模型线程)。

`maintain_privacy --runtime-root <目录>` 默认只读，列出研究清理、笔记撤回、借阅线程清理三类待办及到期备份。`pending_total` 非零时返回退出码 1。`--retry` 重试同步和清理，`--expire` 仅清除核实归属的到期数据库备份。有附属文件的候选项列入 `blocked_backups`。见[保留范围与删除](../../docs/operations/operations.md#保留范围与删除)。

`reset_researches` 是全库破坏性维护入口。命令在同一次数据库写锁内核对安装身份、活动任务和借阅线程清理状态，建立并验证恢复点，再按表间依赖清空研究记录。若仍有借阅线程待清理，请先执行维护重试。此操作保留账户，不清除运行目录中的私有文件或 CLI 状态。

`python -m scripts.ops.publish_internal` 构建并发布内部前端（默认 9019）和 API（默认 127.0.0.1:9020），仅在明确发布请求中执行。脚本核对启动配置，排空已接收的写入，建立 SQLite 恢复点。可选 `--recovery-target` 在新服务启动前建立包括文件的研究快照。核验两个端口和代理转发后开放写入。详见[切换期间的研究工作](../../docs/operations/operations.md#切换期间的研究工作)。

研究助手通过服务账户已登录的 Codex CLI 使用 GPT-6.3 Astra（高推理强度）持续会话。登录、代理和进程恢复方式见[发布配置与回退](../../docs/operations/operations.md#发布配置与回退)。
