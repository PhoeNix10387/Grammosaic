# 运行维护入口

在项目根目录执行 `source scripts/dev/env.sh`，再通过 `python -m scripts.ops.inspect_state` 只读查看所选数据库的表名、账户与会话数量。该命令不返回任务状态，不创建应用或加载检索模型，也不应输出私有记录与环境变量值。

初始化研究存储使用 `python -m scripts.ops.initialize_workspace`，开发时先按[开发命令](../../docs/operations/commands.md#隔离开发环境)设置独立数据库与只读资料指针。

`restore_workspace --runtime` 在独立目录核对登记的文件和目录，成功后再移到新位置。单独恢复 SQLite 仅处理数据库。两种操作的范围见[恢复研究与模型线程](../../docs/operations/operations.md#恢复研究与模型线程)。

`reset_researches` 是全库破坏性维护入口。它先备份当前数据库，再按表间依赖清空研究记录，保留账户。脚本修订与其父版本在同一条删除语句中处理。此操作不清除运行目录中的私有文件或 CLI 状态。

`python -m scripts.ops.publish_internal` 构建并发布内部前端（9019）和 API（127.0.0.1:9020），保存 SQLite 恢复点并重启应用，仅在明确发布请求中执行。发布的研究助手通过服务账户已登录的 Codex CLI 使用 GPT-6.3 Astra（高推理强度） 持续会话。配置、资源与恢复方式见[运行说明](../../docs/operations/operations.md)。
