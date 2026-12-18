# 运行维护入口

在项目根目录执行 `source scripts/dev/env.sh`，再通过 `python -m scripts.ops.inspect_state` 只读查看所选数据库的表名、账户与会话数量。该命令不返回任务状态，不创建应用或加载检索模型，也不应输出私有记录与环境变量值。

初始化研究存储使用 `python -m scripts.ops.initialize_workspace`，开发时先按[开发命令](../../docs/operations/commands.md#隔离开发环境)设置独立数据库与只读资料指针。

`restore_workspace` 通过 `--current` 指定当前停写的运行目录或最新的独立删除记录。单独恢复 SQLite 与 `--runtime` 完整恢复都会先应用当前删除决定。检查通过才创建目标。见[恢复研究与模型线程](../../docs/operations/operations.md#恢复研究与模型线程)。

`maintain_privacy --runtime-root <目录>` 默认列出待清理数量和到期备份。`--retry` 重试文件清理，`--expire` 清除核实归属的到期数据库备份。见[保留范围与删除](../../docs/operations/operations.md#保留范围与删除)。

`reset_researches` 是全库破坏性维护入口。它先备份当前数据库，再按表间依赖清空研究记录，保留账户。脚本修订与其父版本在同一条删除语句中处理。此操作不清除运行目录中的私有文件或 CLI 状态。

`python -m scripts.ops.publish_internal` 构建并发布内部前端（9019）和 API（127.0.0.1:9020），仅在明确发布请求中执行。脚本核对启动配置后暂停接收写入，为已确认的工作保存 SQLite 恢复点，再切换进程并核对两个端口。使用 `--if-idle` 时遇到在途写入直接延期。详见[切换期间的研究工作](../../docs/operations/operations.md#切换期间的研究工作)。

研究助手通过服务账户已登录的 Codex CLI 使用 GPT-6.3 Astra（高推理强度）持续会话。登录、代理和进程恢复方式见[发布配置与回退](../../docs/operations/operations.md#发布配置与回退)。
